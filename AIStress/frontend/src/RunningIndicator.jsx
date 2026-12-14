import { useCallback, useEffect, useState } from 'react'
import { Link as RouterLink } from 'react-router-dom'
import { Tooltip } from '@mui/material'
import { request } from './api.js'
import { onEvaluationsChanged } from './evaluations/evaluationEvents.js'
import { progressPercent, progressText } from './evaluations/statusLabels.js'
import { usePolling } from './evaluations/usePolling.js'
import './RunningIndicator.css'

// Gentle polling: faster while something is running, slow otherwise. usePolling pauses
// while the tab is hidden; launches and cancels refresh at once through evaluationEvents.
const ACTIVE_POLL_MS = 10000
const IDLE_POLL_MS = 30000

// Last answer, kept across header remounts (every page renders its own header) so the
// pill does not blink on navigation.
let lastSeen = { userId: null, batches: [] }

function RunningIndicator({ userId }) {
  const [batches, setBatches] = useState(() => (lastSeen.userId === userId ? lastSeen.batches : []))

  const load = useCallback(async () => {
    try {
      const result = await request('/api/evaluations?active=true')
      const next = Array.isArray(result) ? result : []
      lastSeen = { userId, batches: next }
      setBatches(next)
    } catch (cause) {
      // Signed out elsewhere: hide. Other failures keep the last known state.
      if (cause?.status === 401) {
        lastSeen = { userId: null, batches: [] }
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

  usePolling(load, { enabled: true, intervalMs: batches.length > 0 ? ACTIVE_POLL_MS : IDLE_POLL_MS })

  if (batches.length === 0) return null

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
