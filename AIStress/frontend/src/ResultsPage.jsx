// Results page (/results and /results/:batchId).
//
//   Logged-out visitor → guest preview with illustrative sample data (sampleAnalysis.js).
//   Signed-in user     → picker of their finished evaluations + the real analysis of the
//                        selected one (results/useBatchAnalysis.js → analysisModel.js).
//
// Page order (signed in): batch header · Score by dimension + Cognitive profile ·
// Best model by use case (2+ models only) · Key findings · By dimension (filter + 3 core
// metrics per dimension) · Strengths and weaknesses · Download.

import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  FormControl,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Snackbar,
  Stack,
  Tooltip,
  Typography,
} from '@mui/material'
import InsightsOutlined from '@mui/icons-material/InsightsOutlined'
import ScienceOutlined from '@mui/icons-material/ScienceOutlined'
import { Link as RouterLink, useNavigate, useParams } from 'react-router-dom'
import { request } from './api.js'
import AppHeader from './AppHeader.jsx'
import { formatDateTime, isStoppedBatch, modeLabels, statusInfo } from './evaluations/statusLabels.js'
import SignInPrompt from './preview/SignInPrompt.jsx'
import AnalysisStates from './results/AnalysisStates.jsx'
import { buildViewModel } from './results/analysisModel.js'
import BestByUseCase from './results/BestByUseCase.jsx'
import DimensionSections from './results/DimensionSections.jsx'
import ExportPanel from './results/ExportPanel.jsx'
import { formatDate } from './results/format.js'
import ProfileRadar from './results/ProfileRadar.jsx'
import {
  ChartCard,
  DimensionChips,
  KeyFindings,
  ModelLegend,
  ReportFeature,
  ScoreByDimension,
  StrengthsWeaknesses,
} from './results/ResultsCharts.jsx'
import { buildSampleAnalysis } from './results/sampleAnalysis.js'
import { useBatchAnalysis } from './results/useBatchAnalysis.js'
import { useAuth } from './useAuth.js'
import './preview/preview.css'
import './results/results.css'

const FINISHED = 'TERMINADA'

function ResultsPage() {
  const { user, loading } = useAuth()

  return (
    <>
      <AppHeader />
      <Box component="main" className="page-container main-content">
        <header className="page-header">
          <div>
            <h1 className="page-title">Results</h1>
            <p className="page-subtitle">
              Pick a finished evaluation to see how your models behave: a score per cognitive
              dimension, key findings, core metrics with confidence intervals, and downloads.
            </p>
          </div>
          {!loading && !user && <SignInPrompt message="Log in to analyze your own results." />}
        </header>

        {loading ? (
          <CircularProgress size={28} aria-label="Checking session" />
        ) : user ? (
          <SignedInResults />
        ) : (
          <GuestPreview />
        )}
      </Box>
    </>
  )
}

// --------------------------------------------------------------------------- guest preview

function GuestPreview() {
  const sample = useMemo(() => buildSampleAnalysis(), [])
  return (
    <>
      <div className="preview-banner" role="note">
        <InsightsOutlined className="preview-banner-icon" fontSize="small" aria-hidden="true" />
        <div>
          <p className="preview-banner-title">Preview with sample data</p>
          <p className="preview-banner-text">
            The charts below use illustrative values to show what this page includes. Log in to
            see the analysis of your own evaluations.
          </p>
        </div>
      </div>
      <ReportFeature />
      <Box component="section" aria-labelledby="results-analysis-title">
        <div className="results-analysis-heading">
          <Typography variant="h5" component="h2" id="results-analysis-title">Cognitive analysis</Typography>
        </div>
        <div className="results-grid">
          <ScoreByDimension dimensions={sample.dimensions} models={sample.models} sample />
          <ChartCard title="Cognitive profile" subtitle="The shape of each model's profile." sample legend={<ModelLegend models={sample.models} />}>
            <ProfileRadar dimensions={sample.dimensions} models={sample.models} />
          </ChartCard>
          <div className="results-card-wide">
            <BestByUseCase contexts={sample.useContexts} sample />
          </div>
          <div className="results-card-wide">
            <KeyFindings sample findings={sample.findings} />
          </div>
          <div className="results-card-wide">
            <StrengthsWeaknesses models={sample.models} sample />
          </div>
        </div>
      </Box>
    </>
  )
}

// --------------------------------------------------------------------------- signed in

function SignedInResults() {
  const { batchId } = useParams()
  const navigate = useNavigate()
  const [batches, setBatches] = useState([])
  const [dimensionByTest, setDimensionByTest] = useState(() => new Map())
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const [batchList, catalog] = await Promise.all([
        request('/api/evaluations'),
        // Only used to name the dimensions of the selected evaluation; optional.
        request('/api/tests/catalog').catch(() => []),
      ])
      setBatches(Array.isArray(batchList) ? batchList : [])
      // test_id → { name, order } so dimensions follow the catalog order.
      const map = new Map()
      ;(Array.isArray(catalog) ? catalog : []).forEach((dimension, order) => {
        for (const test of dimension.tests ?? []) map.set(test.test_id, { name: dimension.name, order })
      })
      setDimensionByTest(map)
      setError('')
    } catch (cause) {
      setError(cause.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    const timeoutId = window.setTimeout(load, 0)
    return () => window.clearTimeout(timeoutId)
  }, [load])

  const finished = useMemo(() => batches.filter((batch) => batch.status === FINISHED), [batches])
  const requested = batchId ? batches.find((batch) => batch.batch_id === batchId) : null
  const selected = batchId
    ? finished.find((batch) => batch.batch_id === batchId) ?? null
    : finished[0] ?? null

  // Dimensions covered by the selected evaluation, in catalog order.
  const selectedDimensions = useMemo(() => {
    if (!selected) return []
    const found = new Map()
    for (const test of selected.tests ?? []) {
      const dimension = dimensionByTest.get(test.test_id)
      if (dimension) found.set(dimension.name, dimension.order)
    }
    return [...found.entries()].sort((a, b) => a[1] - b[1]).map(([name]) => name)
  }, [selected, dimensionByTest])

  if (loading) {
    return <CircularProgress size={28} aria-label="Loading evaluations" />
  }

  if (error) {
    return (
      <Alert
        severity="error"
        action={<Button color="inherit" size="small" onClick={load}>Retry</Button>}
      >
        {error}
      </Alert>
    )
  }

  if (finished.length === 0) {
    return (
      <Paper variant="outlined" className="results-picker">
        <Stack spacing={1.5} sx={{ alignItems: 'flex-start' }}>
          <Typography variant="h6" component="h2">No finished evaluations yet</Typography>
          <Typography variant="body2" color="text.secondary">
            Run an evaluation on your models. When it finishes, you can select it here to
            see its analysis.
          </Typography>
          <Button component={RouterLink} to="/evaluations?tab=new" variant="contained">
            New evaluation
          </Button>
        </Stack>
      </Paper>
    )
  }

  return (
    <>
      <Box className="results-section">
        <BatchPicker
          batches={finished}
          selected={selected}
          dimensions={selectedDimensions}
          onSelect={(id) => navigate(`/results/${id}`)}
        />
        {batchId && !selected && (
          <Alert severity={requested ? 'info' : 'warning'} sx={{ mt: 2 }}>
            {requested
              ? `“${batchLabel(requested)}” is ${statusInfo('evaluation', requested.status).label.toLowerCase()}. Only finished evaluations can be analyzed.`
              : 'This evaluation was not found. It may have been deleted.'}
          </Alert>
        )}
      </Box>
      {/* `key` resets the analysis state when another batch is picked. */}
      {selected && <BatchAnalysis key={selected.batch_id} batch={selected} />}
    </>
  )
}

// --------------------------------------------------------------------------- batch header

function batchLabel(batch) {
  if (batch.name) return batch.name
  const mode = modeLabels[batch.mode] ?? batch.mode
  return `${mode} evaluation · ${formatDateTime(batch.created_at)}`
}

function batchMeta(batch) {
  const models = batch.models?.length ?? 0
  const tests = batch.tests?.length ?? 0
  return [
    formatDateTime(batch.created_at),
    `${models} ${models === 1 ? 'model' : 'models'}`,
    `${tests} ${tests === 1 ? 'test' : 'tests'}`,
  ].join(' · ')
}

// A batch is synthetic when the API says so or when all its models are synthetic
// (generator models are named "synthetic:<profile>").
function isSyntheticBatch(batch) {
  if (typeof batch?.is_synthetic === 'boolean') return batch.is_synthetic
  const models = batch?.models ?? []
  return models.length > 0 && models.every((model) => String(model.model_name).startsWith('synthetic:'))
}

function SyntheticBadge() {
  return (
    <Tooltip title="Generated by the synthetic data tool for development and demos. No real model was run.">
      <span className="results-synthetic-badge" tabIndex={0}>
        <ScienceOutlined fontSize="inherit" aria-hidden="true" />
        Synthetic data
      </span>
    </Tooltip>
  )
}

function BatchPicker({ batches, selected, dimensions, onSelect }) {
  const progress = selected?.progress ?? {}
  return (
    <Paper variant="outlined" className="results-picker" component="section" aria-label="Evaluation">
      <div className="results-picker-row">
        <FormControl size="small" className="results-picker-select">
          <InputLabel id="results-batch-label" shrink>Finished evaluation</InputLabel>
          <Select
            labelId="results-batch-label"
            label="Finished evaluation"
            notched
            value={selected?.batch_id ?? ''}
            onChange={(event) => onSelect(event.target.value)}
            renderValue={(value) => {
              const batch = batches.find((item) => item.batch_id === value)
              return batch ? batchLabel(batch) : 'Select an evaluation'
            }}
            displayEmpty
          >
            {batches.map((batch) => (
              <MenuItem key={batch.batch_id} value={batch.batch_id}>
                <span className="results-picker-option">
                  <span>
                    {batchLabel(batch)}
                    {isSyntheticBatch(batch) && <span className="results-picker-synthetic"> · Synthetic</span>}
                  </span>
                  <span className="results-picker-option-meta">{batchMeta(batch)}</span>
                </span>
              </MenuItem>
            ))}
          </Select>
        </FormControl>
        {selected && isSyntheticBatch(selected) && <SyntheticBadge />}
        {selected && (
          <Button
            component={RouterLink}
            to={`/evaluations/${selected.batch_id}`}
            variant="outlined"
            color="inherit"
            size="small"
            className="results-picker-link"
          >
            Open run details
          </Button>
        )}
      </div>

      {selected && (
        <dl className="results-facts">
          <div className="results-fact">
            <dt>Mode</dt>
            <dd>{modeLabels[selected.mode] ?? selected.mode}</dd>
          </div>
          <div className="results-fact">
            <dt>Started</dt>
            <dd>{formatDateTime(selected.started_at ?? selected.created_at)}</dd>
          </div>
          <div className="results-fact">
            <dt>Finished</dt>
            <dd>{formatDateTime(selected.finished_at)}</dd>
          </div>
          <div className="results-fact">
            <dt>Tests</dt>
            <dd>{selected.tests?.length ?? 0}</dd>
          </div>
          <div className="results-fact">
            <dt>Executions</dt>
            <dd>
              {progress.total ?? 0}
              {progress.errors ? (
                <Typography component="span" variant="body2" color="text.secondary">
                  ({progress.errors} failed or skipped)
                </Typography>
              ) : null}
            </dd>
          </div>
          <div className="results-fact" style={{ gridColumn: '1 / -1' }}>
            <dt>Models</dt>
            <dd>
              {(selected.models ?? []).map((model) => (
                <Chip key={model.eval_id} size="small" variant="outlined" label={model.model_name} />
              ))}
            </dd>
          </div>
          {dimensions.length > 0 && (
            <div className="results-fact" style={{ gridColumn: '1 / -1' }}>
              <dt>Dimensions</dt>
              <dd>
                <DimensionChips names={dimensions} />
              </dd>
            </div>
          )}
        </dl>
      )}
    </Paper>
  )
}

// --------------------------------------------------------------------------- analysis

function BatchAnalysis({ batch }) {
  const analysis = useBatchAnalysis(batch)
  const view = useMemo(
    () => (analysis.phase === 'ready' ? buildViewModel(analysis.analysis, analysis.documents, batch) : null),
    [analysis.phase, analysis.analysis, analysis.documents, batch],
  )

  const actionError = (
    <Snackbar
      open={Boolean(analysis.actionError)}
      autoHideDuration={8000}
      onClose={analysis.clearActionError}
      anchorOrigin={{ vertical: 'bottom', horizontal: 'center' }}
    >
      <Alert severity="error" onClose={analysis.clearActionError} variant="filled">{analysis.actionError}</Alert>
    </Snackbar>
  )

  if (!view) {
    return (
      <>
        <AnalysisStates
          phase={analysis.phase}
          error={analysis.error}
          recomputing={analysis.recomputing}
          onRecompute={analysis.recompute}
          onRetry={analysis.reload}
        />
        {actionError}
      </>
    )
  }

  if (!view.models.length) {
    return (
      <Alert severity="warning">
        No model of this evaluation could be analyzed.
        {view.failedModels.length ? ` Failed: ${view.failedModels.join(', ')}.` : ''}
      </Alert>
    )
  }

  const multi = view.models.length > 1
  // The report needs every model stopped and no analysis still on its way (the API
  // answers 409 otherwise).
  const reportReady = isStoppedBatch(batch)
    && analysis.analysis?.status === 'TERMINADO'
    && !(analysis.analysis?.evaluations ?? []).some((run) => ['PENDIENTE', 'EN_CALCULO'].includes(run.status))
  return (
    <Box component="section" aria-labelledby="results-analysis-title">
      <div className="results-analysis-heading">
        <Typography variant="h5" component="h2" id="results-analysis-title">Cognitive analysis</Typography>
        <div className="results-analysis-meta">
          {view.isSynthetic && <SyntheticBadge />}
          {view.isPartial && (
            <Tooltip title="The run was cancelled before every test finished. Only finished executions are analyzed.">
              <span className="tone-badge tone-warning" tabIndex={0}>Partial run</span>
            </Tooltip>
          )}
          {view.computedAt && <span>Computed {formatDate(view.computedAt)}</span>}
        </div>
      </div>

      {view.stale && (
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
      {view.failedModels.length > 0 && (
        <Alert
          severity="warning"
          className="results-inline-alert"
          action={<Button color="inherit" size="small" onClick={analysis.recompute} disabled={analysis.recomputing}>Recompute</Button>}
        >
          The analysis failed for {view.failedModels.join(', ')}. The other models are shown below.
        </Alert>
      )}

      <div className="results-grid">
        <ScoreByDimension dimensions={view.dimensions} models={view.models} />
        <ChartCard
          title="Cognitive profile"
          subtitle={multi ? 'The shape of each model’s profile across dimensions.' : 'The shape of the profile across dimensions.'}
          legend={<ModelLegend models={view.models} />}
        >
          <ProfileRadar dimensions={view.dimensions} models={view.models} />
        </ChartCard>
        {multi && view.useContexts.length > 0 && (
          <div className="results-card-wide">
            <BestByUseCase contexts={view.useContexts} />
          </div>
        )}
        <div className="results-card-wide">
          <KeyFindings groups={view.modelFindings} comparison={view.comparisonFindings} />
        </div>
      </div>

      <DimensionSections sections={view.sections} models={view.models} />

      <div className="results-stack">
        <StrengthsWeaknesses models={view.profiles} />
        <ExportPanel batch={batch} multiModel={multi} reportReady={reportReady} />
      </div>
      {actionError}
    </Box>
  )
}

export default ResultsPage
