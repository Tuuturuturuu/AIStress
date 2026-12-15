/*
  Aviso «Results ready» de la cabecera: cómo funciona
  ---------------------------------------------------
  - RunningIndicator pregunta cada pocos segundos qué evaluaciones del usuario están en
    marcha (/api/evaluations?active=true). Cada lote que ve en marcha queda «vigilado» en
    memoria mientras la app está abierta y el usuario tiene la sesión iniciada.
  - Cuando un lote vigilado desaparece de esa lista, ha terminado. Entonces se pide la lista
    completa (/api/evaluations) una sola vez para saber cómo terminó:
      · terminado con resultados y análisis pendiente o calculándose → «Analyzing results…»
        (se sigue preguntando hasta que el análisis acaba);
      · terminado con resultados → «Results ready», con enlace a /results/<batchId>;
      · fallido → «Evaluation stopped», neutro, con enlace a /evaluations/<batchId>;
      · cancelado → nada, porque lo ha parado el propio usuario.
    Si terminan varios, el aviso muestra cuántos y enlaza a /results.
  - Las evaluaciones antiguas nunca generan aviso: solo las que se vieron en marcha.
  - Este archivo guarda los avisos en localStorage (una clave por usuario) para que no se
    pierdan al recargar. Al cerrar el aviso (×) o al abrir esos resultados, el id del lote
    pasa a la lista «cleared» y el aviso ya no vuelve a salir. Un aviso olvidado caduca a las
    24 horas.
  - La cabecera lee los avisos con useSyncExternalStore: cuando este archivo escribe, avisa
    a quien esté escuchando (y a las demás pestañas, mediante el evento «storage»).
*/

import { hasViewableResults, isActiveStatus } from './evaluations/statusLabels.js'

const STORAGE_PREFIX = 'aistress:result-notices:'
const MAX_AGE_MS = 24 * 60 * 60 * 1000
const MAX_CLEARED = 200
const KINDS = ['analyzing', 'ready', 'stopped']
const ANALYSIS_IN_PROGRESS = ['PENDIENTE', 'EN_CALCULO']
const EMPTY = Object.freeze({ notices: [], cleared: [] })

// Used only when localStorage is unavailable (for example, blocked by the browser).
const memoryFallback = new Map()
const listeners = new Set()
let snapshotCache = { key: null, raw: null, value: EMPTY }

const storageKey = (userId) => `${STORAGE_PREFIX}${userId}`

function readRaw(key) {
  try {
    return window.localStorage.getItem(key)
  } catch {
    return memoryFallback.get(key) ?? null
  }
}

function writeRaw(key, raw) {
  try {
    window.localStorage.setItem(key, raw)
  } catch {
    memoryFallback.set(key, raw)
  }
}

function parseStore(raw) {
  let data = null
  try {
    data = JSON.parse(raw ?? 'null')
  } catch {
    data = null
  }
  const cleared = Array.isArray(data?.cleared)
    ? data.cleared.filter((id) => typeof id === 'string')
    : []
  const now = Date.now()
  const notices = (Array.isArray(data?.notices) ? data.notices : []).filter(
    (notice) =>
      notice
      && typeof notice.batchId === 'string'
      && KINDS.includes(notice.kind)
      && now - Number(notice.at) < MAX_AGE_MS
      && !cleared.includes(notice.batchId),
  )
  return { notices, cleared }
}

// Current notices of a user: { notices: [{ batchId, name, kind, at }], cleared: [batchId] }.
// Returns the same object while the stored text is unchanged (useSyncExternalStore needs it).
export function getNoticeSnapshot(userId) {
  if (userId === null || userId === undefined) return EMPTY
  const key = storageKey(userId)
  const raw = readRaw(key)
  if (snapshotCache.key === key && snapshotCache.raw === raw) return snapshotCache.value
  snapshotCache = { key, raw, value: parseStore(raw) }
  return snapshotCache.value
}

export function subscribeNotices(listener) {
  const onStorage = (event) => {
    if (event.key === null || event.key.startsWith(STORAGE_PREFIX)) listener()
  }
  listeners.add(listener)
  window.addEventListener('storage', onStorage)
  return () => {
    listeners.delete(listener)
    window.removeEventListener('storage', onStorage)
  }
}

// Reads the latest stored state, applies `change` and saves the result.
export function updateNotices(userId, change) {
  if (userId === null || userId === undefined) return
  const current = parseStore(readRaw(storageKey(userId)))
  const next = change(current)
  if (!next) return
  const raw = JSON.stringify({ notices: next.notices, cleared: next.cleared.slice(-MAX_CLEARED) })
  if (raw === readRaw(storageKey(userId))) return
  writeRaw(storageKey(userId), raw)
  listeners.forEach((listener) => listener())
}

// Removes these notices and remembers their ids, so they never come back.
export function clearNotices(userId, batchIds) {
  if (!batchIds.length) return
  updateNotices(userId, ({ notices, cleared }) => ({
    notices: notices.filter((notice) => !batchIds.includes(notice.batchId)),
    cleared: [...cleared.filter((id) => !batchIds.includes(id)), ...batchIds],
  }))
}

// Which notice a batch that just left the "in progress" list deserves, or null for none.
export function finishedNoticeKind(batch) {
  if (!batch || isActiveStatus(batch.status)) return null
  // The user stopped it: nothing to announce.
  if (batch.status === 'CANCELADA') return null
  if (batch.status === 'FALLIDA' || !hasViewableResults(batch)) return 'stopped'
  return ANALYSIS_IN_PROGRESS.includes(batch.analysis_status) ? 'analyzing' : 'ready'
}

const isResultsNotice = (notice) => notice.kind === 'ready' || notice.kind === 'analyzing'

// Notices the user has just opened on this page: the results of that batch, or the batch
// page of an evaluation that stopped.
export function noticesOpenedAt(pathname, notices) {
  const match = /^\/(results|evaluations)\/([^/]+)\/?$/.exec(pathname ?? '')
  if (!match) return []
  const section = match[1]
  const batchId = decodeURIComponent(match[2])
  return notices
    .filter((notice) => notice.batchId === batchId)
    .filter((notice) => (section === 'results' ? isResultsNotice(notice) : notice.kind === 'stopped'))
    .map((notice) => notice.batchId)
}

const quoted = (name) => `“${name || 'Untitled evaluation'}”`

// What the header shows for a list of notices, or null when there is nothing to show.
// Results (ready or still analyzing) come first; stopped evaluations only show on their own.
export function describeNotices(notices) {
  const results = notices.filter(isResultsNotice)
  const group = results.length > 0 ? results : notices.filter((notice) => notice.kind === 'stopped')
  if (group.length === 0) return null

  const sorted = [...group].sort((a, b) => b.at - a.at)
  const latest = sorted[0]
  const count = sorted.length
  const ids = sorted.map((notice) => notice.batchId)

  if (results.length === 0) {
    return {
      kind: 'stopped',
      ids,
      count,
      to: count === 1 ? `/evaluations/${encodeURIComponent(latest.batchId)}` : '/evaluations?tab=history',
      label: count === 1 ? 'Evaluation stopped' : `${count} evaluations stopped`,
      shortLabel: count === 1 ? 'Stopped' : `${count} stopped`,
      tooltip: count === 1
        ? `${quoted(latest.name)} stopped before producing results.`
        : `${count} evaluations stopped before producing results. Latest, ${quoted(latest.name)}.`,
      ariaLabel: count === 1
        ? `Evaluation ${quoted(latest.name)} stopped. Open the evaluation.`
        : `${count} evaluations stopped. Open evaluation history.`,
    }
  }

  const analyzing = sorted.some((notice) => notice.kind === 'analyzing')
  const state = analyzing ? 'Analyzing results…' : 'Results ready'
  return {
    kind: analyzing ? 'analyzing' : 'ready',
    ids,
    count,
    to: count === 1 ? `/results/${encodeURIComponent(latest.batchId)}` : '/results',
    label: analyzing || count === 1 ? state : `${count} results ready`,
    shortLabel: analyzing ? 'Analyzing…' : count === 1 ? 'Ready' : `${count} ready`,
    tooltip: count === 1
      ? `${quoted(latest.name)} finished. ${analyzing ? 'Its results are being analyzed.' : 'Its results are ready.'}`
      : `${count} evaluations finished. Latest, ${quoted(latest.name)}.`
        + `${analyzing ? ' Some results are still being analyzed.' : ''}`,
    ariaLabel: count === 1
      ? `${analyzing ? 'Analyzing the results of' : 'Results ready for'} ${quoted(latest.name)}. Open the results.`
      : `${count} evaluations finished${analyzing ? ', some still analyzing' : ''}. Open results.`,
  }
}
