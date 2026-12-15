import { useCallback, useEffect, useState, useSyncExternalStore } from 'react'
import { Link as RouterLink, useLocation } from 'react-router-dom'
import { Tooltip } from '@mui/material'
import CloseIcon from '@mui/icons-material/Close'
import { request } from './api.js'
import { onEvaluationsChanged } from './evaluations/evaluationEvents.js'
import { progressPercent, progressText } from './evaluations/statusLabels.js'
import { usePolling } from './evaluations/usePolling.js'
import {
  clearNotices,
  describeNotices,
  finishedNoticeKind,
  getNoticeSnapshot,
  noticesOpenedAt,
  subscribeNotices,
  updateNotices,
} from './resultNotices.js'
import './RunningIndicator.css'

// Gentle polling: faster while something is running (or its results are being analyzed),
// slow otherwise. usePolling pauses while the tab is hidden; launches and cancels refresh at
// once through evaluationEvents.
const ACTIVE_POLL_MS = 10000
const IDLE_POLL_MS = 30000

// Last answer, kept across header remounts (every page renders its own header) so the
// pill does not blink on navigation. `watched` holds the batches seen in progress since the
// app was opened: only those can raise a "Results ready" notice when they finish (see
// resultNotices.js). It lives in memory on purpose, so old evaluations never do.
let session = { userId: null, batches: [], watched: new Map() }

function sessionFor(userId) {
  if (session.userId !== userId) session = { userId, batches: [], watched: new Map() }
  return session
}

function RunningIndicator({ userId }) {
  const [batches, setBatches] = useState(() => (session.userId === userId ? session.batches : []))
  const { pathname } = useLocation()
  const store = useSyncExternalStore(subscribeNotices, () => getNoticeSnapshot(userId))

  const load = useCallback(async () => {
    try {
      const result = await request('/api/evaluations?active=true')
      const next = Array.isArray(result) ? result : []
      const current = sessionFor(userId)
      current.batches = next
      next.forEach((batch) => current.watched.set(batch.batch_id, batch.name))
      setBatches(next)

      // Watched batches that are no longer in progress have just finished.
      const activeIds = new Set(next.map((batch) => batch.batch_id))
      const finished = [...current.watched.keys()].filter((id) => !activeIds.has(id))
      const analyzing = getNoticeSnapshot(userId).notices.some((notice) => notice.kind === 'analyzing')
      if (finished.length === 0 && !analyzing) return

      // One request tells how each of them ended and how far its analysis is.
      const all = await request('/api/evaluations')
      const byId = new Map((Array.isArray(all) ? all : []).map((batch) => [batch.batch_id, batch]))
      finished.forEach((id) => current.watched.delete(id))
      const openedNow = window.location.pathname
      updateNotices(userId, ({ notices, cleared }) => {
        const added = finished
          .filter((id) => !cleared.includes(id) && !notices.some((notice) => notice.batchId === id))
          .map((id) => ({ id, batch: byId.get(id), kind: finishedNoticeKind(byId.get(id)) }))
          .filter((entry) => entry.kind)
          .map(({ id, batch, kind }) => ({ batchId: id, name: batch.name ?? '', kind, at: Date.now() }))
        const updated = notices
          // A batch deleted in the meantime takes its notice with it.
          .filter((notice) => notice.kind !== 'analyzing' || byId.has(notice.batchId))
          .map((notice) => (notice.kind === 'analyzing'
            ? { ...notice, kind: finishedNoticeKind(byId.get(notice.batchId)) ?? 'ready' }
            : notice))
        const merged = [...added, ...updated]
        // Already looking at those results: nothing to announce.
        const seen = noticesOpenedAt(openedNow, merged)
        return {
          notices: merged.filter((notice) => !seen.includes(notice.batchId)),
          cleared: [...cleared, ...seen],
        }
      })
    } catch (cause) {
      // Signed out elsewhere: hide. Other failures keep the last known state (finished
      // batches stay watched and are checked again on the next poll).
      if (cause?.status === 401) {
        session = { userId: null, batches: [], watched: new Map() }
        setBatches([])
      }
    }
  }, [userId])

  useEffect(() => {
    const timeoutId = window.setTimeout(load, 0)
    const unsubscribe = onEvaluationsChanged(load)
    return () => {
      window.clearTimeout(timeoutId)
      unsubscribe()
    }
  }, [load])

  // Opening those results (or the stopped evaluation) counts as seen.
  const openedHere = noticesOpenedAt(pathname, store.notices)
  const openedKey = openedHere.join(' ')
  useEffect(() => {
    if (openedKey) clearNotices(userId, openedKey.split(' '))
  }, [openedKey, userId])

  const visible = store.notices.filter((notice) => !openedHere.includes(notice.batchId))
  const notice = describeNotices(visible)
  const busy = batches.length > 0 || visible.some((item) => item.kind === 'analyzing')

  usePolling(load, { enabled: true, intervalMs: busy ? ACTIVE_POLL_MS : IDLE_POLL_MS })

  return (
    <>
      {/* Always mounted, so screen readers announce the notice when it appears. */}
      <span className="running-indicator-live" role="status">
        {notice ? notice.label : ''}
      </span>
      {notice && (
        <ResultsNotice
          notice={notice}
          onOpen={() => clearNotices(userId, notice.ids)}
          onDismiss={() => clearNotices(userId, notice.ids)}
        />
      )}
      {batches.length > 0 && <RunningPill batches={batches} />}
    </>
  )
}

// "Results ready" (or "Analyzing results…", "Evaluation stopped"): a link to the results
// plus a small button to dismiss it.
function ResultsNotice({ notice, onOpen, onDismiss }) {
  const tone = { ready: 'success', analyzing: 'info', stopped: 'neutral' }[notice.kind]
  return (
    <span className={`results-notice tone-${tone}${notice.kind === 'analyzing' ? ' is-running' : ''}`}>
      <Tooltip title={notice.tooltip}>
        <RouterLink
          to={notice.to}
          className="results-notice-link"
          aria-label={notice.ariaLabel}
          onClick={onOpen}
        >
          <span className="running-pill-dot" aria-hidden="true" />
          <span className="results-notice-text" aria-hidden="true">{notice.label}</span>
          <span className="results-notice-short" aria-hidden="true">{notice.shortLabel}</span>
        </RouterLink>
      </Tooltip>
      <Tooltip title="Dismiss">
        <button
          type="button"
          className="results-notice-dismiss"
          aria-label={`Dismiss notice: ${notice.label}`}
          onClick={onDismiss}
        >
          <CloseIcon fontSize="inherit" />
        </button>
      </Tooltip>
    </span>
  )
}

function RunningPill({ batches }) {
  // The API lists batches newest first.
  const latest = batches[0]
  const count = batches.length
  const running = batches.some((batch) => batch.status === 'EN_EJECUCION')
  const state = running ? 'running' : 'queued'
  const percent = Math.round(progressPercent(latest.progress))
  const label = count === 1 ? (running ? 'Running' : 'Queued') : `${count} ${state}`
  const showPercent = latest.status === 'EN_EJECUCION' || percent > 0
  const latestName = latest.name || 'Untitled evaluation'
  const to = count === 1 ? `/evaluations/${latest.batch_id}` : '/evaluations?tab=history'
  const details = `${latestName}: ${progressText(latest.progress)}`
  const tooltip = count === 1 ? details : `${count} evaluations in progress. Latest, ${details}`
  const ariaLabel = `${count === 1 ? `Evaluation ${state}` : `${count} evaluations ${state}`}`
    + `${showPercent ? `, ${count === 1 ? '' : 'latest '}${percent}% done` : ''}. `
    + `${count === 1 ? 'Open the evaluation.' : 'Open evaluation history.'}`

  return (
    <Tooltip title={tooltip}>
      <RouterLink
        to={to}
        className={`running-pill tone-${running ? 'info' : 'neutral'}${running ? ' is-running' : ''}`}
        aria-label={ariaLabel}
      >
        <span className="running-pill-dot" aria-hidden="true" />
        <span className="running-pill-text" aria-hidden="true">
          {label}
          {showPercent && <span className="running-pill-percent"> · {percent}%</span>}
        </span>
        <span className="running-pill-count" aria-hidden="true">{count}</span>
      </RouterLink>
    </Tooltip>
  )
}

export default RunningIndicator
