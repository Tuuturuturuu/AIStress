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
  Stack,
  Typography,
} from '@mui/material'
import InsightsOutlined from '@mui/icons-material/InsightsOutlined'
import { Link as RouterLink, useNavigate, useParams } from 'react-router-dom'
import { request } from './api.js'
import AppHeader from './AppHeader.jsx'
import { formatDateTime, modeLabels, statusInfo } from './evaluations/statusLabels.js'
import SignInPrompt from './preview/SignInPrompt.jsx'
import {
  DimensionChips,
  KeyFindings,
  ReportFeature,
  ScoreByDimension,
  StrengthsWeaknesses,
} from './results/ResultsCharts.jsx'
import { DEFAULT_DIMENSIONS, buildSampleAnalysis } from './results/sampleAnalysis.js'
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
              Pick a finished evaluation to analyze how your models think: scores per cognitive
              dimension, strengths and weaknesses, key findings, and a downloadable report.
            </p>
          </div>
          {!loading && !user && <SignInPrompt message="Log in to analyze your own results." />}
        </header>

        <div className="preview-banner" role="note">
          <InsightsOutlined className="preview-banner-icon" fontSize="small" aria-hidden="true" />
          <div>
            <p className="preview-banner-title">Preview — results analysis is coming soon</p>
            <p className="preview-banner-text">
              The charts below use illustrative sample data to show what this page will include.
              They are not computed from your evaluations yet.
            </p>
          </div>
        </div>

        {loading ? (
          <CircularProgress size={28} aria-label="Checking session" />
        ) : user ? (
          <SignedInResults />
        ) : (
          <>
            <ReportFeature />
            <Analysis analysis={buildSampleAnalysis()} />
          </>
        )}
      </Box>
    </>
  )
}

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

  const analysis = useMemo(() => {
    if (!selected) return buildSampleAnalysis()
    return buildSampleAnalysis({
      seed: selected.batch_id,
      modelCount: selected.models?.length || 1,
      dimensions: selectedDimensions.length ? selectedDimensions : DEFAULT_DIMENSIONS,
    })
  }, [selected, selectedDimensions])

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

  return (
    <>
      <Box className="results-section">
        {finished.length === 0 ? (
          <Paper variant="outlined" className="results-picker">
            <Stack spacing={1.5} alignItems="flex-start">
              <Typography variant="h6" component="h2">No finished evaluations yet</Typography>
              <Typography variant="body2" color="text.secondary">
                Run an evaluation on your models. When it finishes, you can select it here to
                analyze its results.
              </Typography>
              <Button component={RouterLink} to="/evaluations?tab=new" variant="contained">
                New evaluation
              </Button>
            </Stack>
          </Paper>
        ) : (
          <BatchPicker
            batches={finished}
            selected={selected}
            dimensions={selectedDimensions}
            onSelect={(id) => navigate(`/results/${id}`)}
          />
        )}

        {batchId && !selected && (
          <Alert severity={requested ? 'info' : 'warning'} sx={{ mt: 2 }}>
            {requested
              ? `“${batchLabel(requested)}” is ${statusInfo('evaluation', requested.status).label.toLowerCase()}. Only finished evaluations can be analyzed.`
              : 'This evaluation was not found. It may have been deleted.'}
          </Alert>
        )}
      </Box>

      <ReportFeature subject={selected ? batchLabel(selected) : undefined} />
      <Analysis analysis={analysis} />
    </>
  )
}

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
                  <span>{batchLabel(batch)}</span>
                  <span className="results-picker-option-meta">{batchMeta(batch)}</span>
                </span>
              </MenuItem>
            ))}
          </Select>
        </FormControl>
        {selected && (
          <Button
            component={RouterLink}
            to={`/evaluations/${selected.batch_id}`}
            variant="outlined"
            color="inherit"
            size="small"
          >
            Open run details
          </Button>
        )}
      </div>

      {selected && (
        <dl className="results-facts">
          <div className="results-fact">
            <dt>Created</dt>
            <dd>{formatDateTime(selected.created_at)}</dd>
          </div>
          <div className="results-fact">
            <dt>Mode</dt>
            <dd>{modeLabels[selected.mode] ?? selected.mode}</dd>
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
          <div className="results-fact">
            <dt>Tests</dt>
            <dd>{selected.tests?.length ?? 0}</dd>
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

function Analysis({ analysis }) {
  const { models, dimensions, findings } = analysis
  return (
    <Box component="section" aria-labelledby="results-analysis-title">
      <div className="results-analysis-heading">
        <Typography variant="h5" component="h2" id="results-analysis-title">Cognitive analysis</Typography>
        <Typography variant="body2" color="text.secondary">
          Illustrative values. Your models and their real scores will appear here.
        </Typography>
      </div>

      <div className="results-grid">
        <ScoreByDimension dimensions={dimensions} models={models} />
        <KeyFindings findings={findings} />
        <div className="results-card-wide">
          <StrengthsWeaknesses models={models} />
        </div>
      </div>
    </Box>
  )
}

export default ResultsPage
