// Plain helpers about one evaluation (a "batch": the same tests run on 1–4 models), as
// the API returns it in GET /api/evaluations and GET /api/evaluations/{batch_id}.
// Used by the results list (ResultsList.jsx) and the evaluation header.

import { formatDateTime, isStoppedBatch, modeLabels } from '../evaluations/statusLabels.js'
import { MODEL_COLORS } from './analysisModel.js'

const FINISHED = 'TERMINADA'
const CANCELLED = 'CANCELADA'

const runsOf = (batch) => batch?.evaluations ?? batch?.models ?? []

export function batchLabel(batch) {
  if (batch?.name) return batch.name
  const mode = modeLabels[batch?.mode] ?? batch?.mode ?? ''
  return `${mode} evaluation · ${formatDateTime(batch?.created_at)}`.trim()
}

// A batch is synthetic when the API says so or when all its models are synthetic
// (generator models are named "synthetic:<profile>").
export function isSyntheticBatch(batch) {
  if (typeof batch?.is_synthetic === 'boolean') return batch.is_synthetic
  const runs = runsOf(batch)
  return runs.length > 0 && runs.every((run) => String(run.model_name).startsWith('synthetic:'))
}

// Cancelled before every test finished: only the finished executions are analyzed.
export function isPartialBatch(batch) {
  return batch?.status === CANCELLED
}

// Can the Results page analyze it? Same rule as the backend (analysis/service.py,
// `analyzable`): every model has stopped, and at least one model finished, or a cancelled
// model had finished executions.
export function isAnalyzableBatch(batch) {
  if (!isStoppedBatch(batch)) return false
  const runs = runsOf(batch)
  if (runs.some((run) => run.status === FINISHED)) return true
  return runs.some((run) => run.status === CANCELLED) && (batch.progress?.done ?? 0) > 0
}

// The models of a batch with the color they get in the charts. Charts only draw the
// models that could be analyzed, in batch order, so a failed model gets no color.
export function batchModels(batch) {
  let next = 0
  return runsOf(batch).map((run) => {
    const analyzable = run.status === FINISHED || run.status === CANCELLED
    const color = analyzable ? MODEL_COLORS[next++ % MODEL_COLORS.length] : null
    return { id: run.eval_id, name: run.model_name, status: run.status, color }
  })
}

// Label and badge tone of the `analysis_status` the API sends for each batch.
const ANALYSIS_STATUS = {
  none: { label: 'Not analyzed', tone: 'neutral', hint: 'No analysis yet. Open it to analyze it.' },
  PENDIENTE: { label: 'Queued', tone: 'info', hint: 'The analysis is waiting to start.' },
  EN_CALCULO: { label: 'Computing', tone: 'info', hint: 'The analysis is being computed.' },
  TERMINADO: { label: 'Ready', tone: 'success', hint: 'The analysis is ready.' },
  ERROR: { label: 'Failed', tone: 'danger', hint: 'The analysis failed. Open it to recompute it.' },
  stale: { label: 'Outdated', tone: 'warning', hint: 'Computed with an older version. Open it to recompute it.' },
}

export function analysisStatusInfo(status) {
  return ANALYSIS_STATUS[status] ?? ANALYSIS_STATUS.none
}

// --------------------------------------------------------------------------- search and sort

// Everything the search box looks at: name, models, tests and mode.
function searchText(batch) {
  return [
    batchLabel(batch),
    modeLabels[batch.mode] ?? batch.mode,
    ...runsOf(batch).map((run) => run.model_name),
    ...(batch.tests ?? []).flatMap((test) => [test.key, test.name]),
  ].join(' ').toLowerCase()
}

export function filterBatches(batches, query) {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean)
  if (!words.length) return batches
  return batches.filter((batch) => {
    const text = searchText(batch)
    return words.every((word) => text.includes(word))
  })
}

const time = (batch) => Date.parse(batch.created_at ?? '') || 0

export const SORTS = [
  { value: 'newest', label: 'Newest first', compare: (a, b) => time(b) - time(a) },
  { value: 'oldest', label: 'Oldest first', compare: (a, b) => time(a) - time(b) },
  { value: 'name', label: 'Name (A–Z)', compare: (a, b) => batchLabel(a).localeCompare(batchLabel(b)) },
  { value: 'models', label: 'Most models', compare: (a, b) => runsOf(b).length - runsOf(a).length || time(b) - time(a) },
]

export function sortBatches(batches, sort) {
  const option = SORTS.find((item) => item.value === sort) ?? SORTS[0]
  return [...batches].sort(option.compare)
}
