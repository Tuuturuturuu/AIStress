// /results/:batchId for a signed-in user: the results of one evaluation.
//
//   ResultsDetail   loads the evaluation (GET /api/evaluations/{batch_id}) and handles
//                   "loading", "not found", "cannot be analyzed yet" and errors
//   BatchResults    loads its analysis (useBatchAnalysis.js), draws the header with the
//                   Download menu, the alerts (outdated analysis, failed model) and then
//                   either the analysis state (AnalysisStates.jsx) or the tabs
//                   (AnalysisTabs.jsx)

import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link as RouterLink } from 'react-router-dom'
import { Alert, Button, CircularProgress, Snackbar } from '@mui/material'
import { request } from '../api.js'
import { isStoppedBatch, statusInfo } from '../evaluations/statusLabels.js'
import AnalysisStates from './AnalysisStates.jsx'
import AnalysisTabs from './AnalysisTabs.jsx'
import { buildViewModel } from './analysisModel.js'
import { batchLabel, isAnalyzableBatch } from './batchInfo.js'
import DownloadMenu from './DownloadMenu.jsx'
import EvaluationHeader from './EvaluationHeader.jsx'
import { useBatchAnalysis } from './useBatchAnalysis.js'

const BACK = <Button component={RouterLink} to="/results" color="inherit" size="small">All results</Button>

export default function ResultsDetail({ batchId }) {
  const [state, setState] = useState({ loading: true, batch: null, error: '', notFound: false })

  const load = useCallback(async () => {
    setState((current) => ({ ...current, loading: true }))
    try {
      const batch = await request(`/api/evaluations/${encodeURIComponent(batchId)}`)
      setState({ loading: false, batch, error: '', notFound: false })
    } catch (cause) {
      setState({ loading: false, batch: null, error: cause.message, notFound: cause.status === 404 })
    }
  }, [batchId])

  useEffect(() => {
    // Deferred so the state update is not a synchronous setState inside the effect.
    const timeoutId = window.setTimeout(load, 0)
    return () => window.clearTimeout(timeoutId)
  }, [load])

  const { loading, batch, error, notFound } = state

  if (loading && !batch) return <CircularProgress size={28} aria-label="Loading the evaluation" />

  if (notFound) {
    return <Alert severity="warning" action={BACK}>This evaluation was not found. It may have been deleted.</Alert>
  }
  if (error) {
    return (
      <Alert severity="error" action={<Button color="inherit" size="small" onClick={load}>Retry</Button>}>
        {error}
      </Alert>
    )
  }

  if (!isAnalyzableBatch(batch)) {
    const status = statusInfo('evaluation', batch.status).label.toLowerCase()
    return (
      <>
        <EvaluationHeader batch={batch} />
        <Alert severity="info" action={BACK}>
          “{batchLabel(batch)}” is {status}. Only finished evaluations (or cancelled ones with finished tests) can be analyzed.
        </Alert>
      </>
    )
  }

  // `key` resets the analysis state when another evaluation is opened.
  return <BatchResults key={batch.batch_id} batch={batch} />
}

function BatchResults({ batch }) {
  const analysis = useBatchAnalysis(batch)
  const view = useMemo(
    () => (analysis.phase === 'ready' ? buildViewModel(analysis.analysis, analysis.documents, batch) : null),
    [analysis.phase, analysis.analysis, analysis.documents, batch],
  )

  // The report needs every model stopped and no analysis still on its way (the API
  // answers 409 otherwise).
  const reportReady = Boolean(view)
    && isStoppedBatch(batch)
    && analysis.analysis?.status === 'TERMINADO'
    && !(analysis.analysis?.evaluations ?? []).some((run) => ['PENDIENTE', 'EN_CALCULO'].includes(run.status))
  const multiModel = view ? view.models.length > 1 : (batch.models?.length ?? 0) > 1

  return (
    <>
      <EvaluationHeader
        batch={batch}
        computedAt={view?.computedAt}
        actions={(
          <>
            <DownloadMenu batch={batch} multiModel={multiModel} reportReady={reportReady} analysisReady={Boolean(view)} />
            <Button component={RouterLink} to={`/evaluations/${batch.batch_id}`} variant="outlined" color="inherit">
              Open run details
            </Button>
          </>
        )}
      />

      {view?.stale && (
        <Alert
          severity="info"
          className="results-inline-alert"
          action={(
            <Button color="inherit" size="small" onClick={analysis.recompute} disabled={analysis.recomputing}>
              {analysis.recomputing ? 'Recomputing…' : 'Recompute'}
            </Button>
          )}
        >
          This analysis was computed with an older version of the analysis or of the data. Recompute it to update.
        </Alert>
      )}
      {view?.failedModels.length > 0 && (
        <Alert
          severity="warning"
          className="results-inline-alert"
          action={<Button color="inherit" size="small" onClick={analysis.recompute} disabled={analysis.recomputing}>Recompute</Button>}
        >
          The analysis failed for {view.failedModels.join(', ')}. The other models are shown below.
        </Alert>
      )}

      {!view && (
        <AnalysisStates
          phase={analysis.phase}
          error={analysis.error}
          recomputing={analysis.recomputing}
          onRecompute={analysis.recompute}
          onRetry={analysis.reload}
        />
      )}
      {view && !view.models.length && (
        <Alert severity="warning">
          No model of this evaluation could be analyzed.
          {view.failedModels.length ? ` Failed: ${view.failedModels.join(', ')}.` : ''}
        </Alert>
      )}
      {view && view.models.length > 0 && <AnalysisTabs view={{ ...view, sample: false }} batch={batch} />}

      <Snackbar
        open={Boolean(analysis.actionError)}
        autoHideDuration={8000}
        onClose={analysis.clearActionError}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'center' }}
      >
        <Alert severity="error" onClose={analysis.clearActionError} variant="filled">{analysis.actionError}</Alert>
      </Snackbar>
    </>
  )
}
