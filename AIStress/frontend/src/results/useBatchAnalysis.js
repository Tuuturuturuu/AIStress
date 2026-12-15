// Loads the analysis of one batch and keeps it up to date.
//
//   phase      what the page shows
//   ---------  ------------------------------------------------------------
//   loading    a spinner (first request)
//   pending    "Analyzing…" — the worker is computing it; we poll every 3 s
//   missing    "Analyze now" — the batch is older than the analysis feature
//   error      the analysis failed (ERROR); "Recompute" retries it
//   failed     the request itself failed (network, 500…); "Retry"
//   ready      the batch analysis + one AnalysisDocument per model
//
// Flow: GET …/analysis → if TERMINADO, GET …/analysis/{eval_id} for every model in
// parallel → `documents` (same order as `analysis.evaluations`).

import { useCallback, useEffect, useRef, useState } from 'react'
import { usePolling } from '../evaluations/usePolling.js'
import {
  ANALYSIS_STATE,
  fetchBatchAnalysis,
  fetchEvaluationAnalysis,
  recomputeAnalysis,
} from './analysisApi.js'

const POLL_MS = 3000
// The API answers 404 both while the worker is still computing a fresh analysis and for
// batches that were never analyzed. A batch that finished less than this long ago is
// assumed to be in progress (poll); an older one gets "Analyze now".
const RECENT_MS = 2 * 60 * 1000

// Is a missing analysis on its way (pending) or will it never come (missing)?
function missingOrPending(batch) {
  const statuses = (batch?.models ?? []).map((model) => model.analysis_status).filter(Boolean)
  if (statuses.some((status) => status === 'PENDIENTE' || status === 'EN_CALCULO')) return 'pending'
  // "none" (no analysis row) fits both a fresh batch and an old one: decide by age.
  const finished = Date.parse(batch?.finished_at ?? '')
  return Number.isFinite(finished) && Date.now() - finished < RECENT_MS ? 'pending' : 'missing'
}

const EMPTY = { phase: 'loading', analysis: null, documents: [], error: '' }

export function useBatchAnalysis(batch) {
  const batchId = batch?.batch_id ?? null
  const [state, setState] = useState(EMPTY)
  const [recomputing, setRecomputing] = useState(false)
  const [actionError, setActionError] = useState('')
  // Each load gets a number; answers from an older load (another batch) are ignored.
  const loadId = useRef(0)
  const batchRef = useRef(batch)

  useEffect(() => {
    batchRef.current = batch
  })

  const load = useCallback(async () => {
    if (!batchId) return
    const id = ++loadId.current
    const current = () => id === loadId.current
    try {
      const result = await fetchBatchAnalysis(batchId)
      if (!current()) return
      if (result.state === ANALYSIS_STATE.missing) {
        setState({ ...EMPTY, phase: missingOrPending(batchRef.current) })
        return
      }
      if (result.state === ANALYSIS_STATE.pending) {
        setState({ ...EMPTY, phase: 'pending', analysis: result.data })
        return
      }
      if (result.state === ANALYSIS_STATE.error) {
        // The message is per model (evaluations[].error_message); older shapes had one.
        const messages = (result.data?.evaluations ?? []).map((evaluation) => evaluation.error_message).filter(Boolean)
        const error = result.data?.error_message ?? [...new Set(messages)].join(' ')
        setState({ ...EMPTY, phase: 'error', analysis: result.data, error })
        return
      }
      // Ready: fetch the full document of every model whose analysis finished.
      const evaluations = (result.data.evaluations ?? []).filter((evaluation) => evaluation.status === 'TERMINADO')
      const documents = await Promise.all(
        evaluations.map((evaluation) => fetchEvaluationAnalysis(batchId, evaluation.eval_id)),
      )
      if (!current()) return
      setState({ phase: 'ready', analysis: result.data, documents, error: '' })
    } catch (cause) {
      if (!current()) return
      setState({ ...EMPTY, phase: 'failed', error: cause.message || 'The analysis could not be loaded.' })
    }
  }, [batchId])

  // First load whenever the selected batch changes.
  useEffect(() => {
    // Deferred so the state reset is not a synchronous setState inside the effect.
    const timeoutId = window.setTimeout(() => {
      setState(EMPTY)
      setActionError('')
      load()
    }, 0)
    return () => window.clearTimeout(timeoutId)
  }, [load])

  // While the worker computes it, ask again every few seconds.
  usePolling(load, { enabled: state.phase === 'pending', intervalMs: POLL_MS })

  // "Analyze now" / "Recompute": POST …/recompute, then reload.
  const recompute = useCallback(async () => {
    if (!batchId) return
    setRecomputing(true)
    setActionError('')
    try {
      await recomputeAnalysis(batchId)
    } catch (cause) {
      setActionError(cause.message || 'The analysis could not be recomputed.')
    } finally {
      setRecomputing(false)
    }
    await load()
  }, [batchId, load])

  return { ...state, recomputing, actionError, clearActionError: () => setActionError(''), recompute, reload: load }
}
