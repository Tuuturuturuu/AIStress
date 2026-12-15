// Calls to the analysis API (contract §11). Kept apart from the components so that a
// change in the backend URLs or shapes only touches this file and analysisModel.js.

import { API_URL, ApiError, request } from '../api.js'

const base = (batchId) => `/api/evaluations/${encodeURIComponent(batchId)}/analysis`

// Analysis states the page understands. The API uses the Spanish enum of the
// `analyses` table (PENDIENTE, EN_CALCULO, TERMINADO, ERROR).
export const ANALYSIS_STATE = {
  ready: 'ready', // TERMINADO: documents can be shown
  pending: 'pending', // PENDIENTE / EN_CALCULO: the worker is computing it, poll
  missing: 'missing', // never computed (batch from before the analysis existed)
  error: 'error', // ERROR: show the message and a "Recompute" action
}

function stateOf(status) {
  if (status === 'TERMINADO') return ANALYSIS_STATE.ready
  if (status === 'ERROR') return ANALYSIS_STATE.error
  return ANALYSIS_STATE.pending
}

// GET /api/evaluations/{batch}/analysis → { state, data }.
// A 404 means "no analysis yet" (§10: GET never computes). Whether it is on its way or
// will never come is decided by the caller from the batch summary (see useBatchAnalysis).
export async function fetchBatchAnalysis(batchId) {
  const response = await fetch(`${API_URL}${base(batchId)}`, { credentials: 'include' })
  const data = await response.json().catch(() => ({}))
  if (response.status === 404) {
    // The body may be { detail, status } or { detail: { message, status } }.
    const status = data?.status ?? data?.detail?.status ?? null
    return { state: ANALYSIS_STATE.missing, status, data: null }
  }
  if (!response.ok) {
    const detail = typeof data?.detail === 'string' ? data.detail : 'The analysis could not be loaded.'
    throw new ApiError(detail, response.status)
  }
  return { state: stateOf(data.status), status: data.status, data }
}

// GET /api/evaluations/{batch}/analysis/{eval_id} → the full AnalysisDocument of one model.
export function fetchEvaluationAnalysis(batchId, evalId) {
  return request(`${base(batchId)}/${encodeURIComponent(evalId)}`)
}

// POST /api/evaluations/{batch}/analysis/recompute. Synchronous in the backend (a few
// seconds); returns the new batch analysis. 409 = an evaluation is still running.
export function recomputeAnalysis(batchId, evalIds) {
  return request(`${base(batchId)}/recompute`, {
    method: 'POST',
    body: JSON.stringify(evalIds?.length ? { eval_ids: evalIds } : {}),
  })
}

// Download path of an analysis export (CU 5.8). `table` only applies to CSV.
export function analysisExportPath(batchId, format, table) {
  const params = new URLSearchParams({ format })
  if (format === 'csv' && table) params.set('table', table)
  return `${base(batchId)}/export?${params}`
}

// Download path of the analysis report (CU 6.3): format is 'pdf' or 'xlsx'.
// 404 = no finished analysis yet; 409 = an evaluation or its analysis is still running.
export function analysisReportPath(batchId, format) {
  return `${base(batchId)}/report?${new URLSearchParams({ format })}`
}
