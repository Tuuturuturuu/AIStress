import { useEffect, useMemo, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Checkbox,
  Chip,
  CircularProgress,
  FormControl,
  FormControlLabel,
  FormLabel,
  IconButton,
  Link,
  Paper,
  Radio,
  RadioGroup,
  Stack,
  Step,
  StepButton,
  Stepper,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  Tooltip,
  Typography,
} from '@mui/material'
import InfoOutlined from '@mui/icons-material/InfoOutlined'
import { Link as RouterLink, useNavigate } from 'react-router-dom'
import { DimensionDot, ToneChip } from '../Accents.jsx'
import { request } from '../api.js'
import { MODE_TONES, QUANTIZATION_TONE, REASONING_TONE } from '../tones.js'
import { notifyEvaluationsChanged } from './evaluationEvents.js'
import TestDetailDrawer from './TestDetailDrawer.jsx'
import WorkerOfflineAlert from './WorkerOfflineAlert.jsx'
import {
  FULL_MODE_MAX_ITEMS,
  MAX_MODELS,
  MAX_TESTS,
  formatDuration,
  formatDurationRange,
  modeLabels,
} from './statusLabels.js'
import './evaluations.css'

const steps = ['Models', 'Tests', 'Mode', 'Review']
const NAME_MAX_LENGTH = 120
const NOT_OLLAMA_HINT = 'Only Ollama models can be evaluated for now.'

const isOllama = (model) => model.runtime === 'OLLAMA'
const numberFormat = new Intl.NumberFormat('en-US')

// Comparison rules (enforced by the API too): models evaluated together must share the
// same quantization, and a reasoning ("thinking") model is only evaluated on its own.
const REASONING_CAPABILITIES = ['reasoning', 'thinking']
const REASONING_HINT = 'Reasoning model — evaluated alone, not part of comparisons.'
const COMPARISON_RULES = 'Models evaluated together must share the same quantization, and reasoning '
  + 'models are evaluated on their own.'

const isReasoning = (model) => (model.capabilities ?? [])
  .some((value) => REASONING_CAPABILITIES.includes(String(value).toLowerCase()))
const quantizationOf = (model) => (model.quantization ?? '').trim() || null

// Why `model` cannot join the models already selected ('' when it can).
function comparisonBlockReason(model, selectedModels) {
  const others = selectedModels.filter((other) => other.model_id !== model.model_id)
  if (others.length === 0) return ''
  const reasoningPick = others.find(isReasoning)
  if (reasoningPick) {
    return `${reasoningPick.name} is a reasoning model, so it is evaluated alone. `
      + 'Clear it to compare other models.'
  }
  if (isReasoning(model)) {
    return 'Reasoning models are evaluated alone, not as part of comparisons. '
      + 'Clear the selected models to evaluate this one.'
  }
  const unknownPick = others.find((other) => !quantizationOf(other))
  if (unknownPick) {
    return `The quantization of ${unknownPick.name} is unknown, so it is evaluated alone. `
      + 'Clear it to compare other models.'
  }
  const quantization = quantizationOf(model)
  if (!quantization) {
    return 'This model\'s quantization is unknown, so it can only be evaluated alone.'
  }
  const selectedQuantization = quantizationOf(others[0])
  if (quantization.toUpperCase() !== selectedQuantization.toUpperCase()) {
    return `Models compared together must share the same quantization. The selection uses `
      + `${selectedQuantization}; this model uses ${quantization}.`
  }
  return ''
}

function NewEvaluationWizard({ initialModelId, testPreselect }) {
  const navigate = useNavigate()
  const [models, setModels] = useState([])
  const [dimensions, setDimensions] = useState([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [reloadToken, setReloadToken] = useState(0)
  const [preselectNotice, setPreselectNotice] = useState('')

  const [step, setStep] = useState(0)
  const [selectedModelIds, setSelectedModelIds] = useState([])
  const [selectedTestIds, setSelectedTestIds] = useState(() => new Set())
  const [mode, setMode] = useState('quick')
  const [name, setName] = useState('')
  const [previewState, setPreviewState] = useState({ key: '', data: null, error: '' })
  const [previewToken, setPreviewToken] = useState(0)
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState('')
  const [detailTestId, setDetailTestId] = useState(null)
  const [appliedPreselectToken, setAppliedPreselectToken] = useState(0)
  const [testPreselectNotice, setTestPreselectNotice] = useState(null)

  useEffect(() => {
    let active = true
    const load = async () => {
      setLoadError('')
      try {
        const [nextModels, nextCatalog] = await Promise.all([
          request('/api/models'),
          request('/api/tests/catalog'),
        ])
        if (!active) return
        const modelList = Array.isArray(nextModels) ? nextModels : []
        // Local models first; everything else stays visible but disabled.
        modelList.sort((a, b) => Number(isOllama(b)) - Number(isOllama(a)))
        setModels(modelList)
        // The catalog also lists active dimensions with no visible test; nothing to pick there.
        setDimensions((Array.isArray(nextCatalog) ? nextCatalog : []).filter((d) => d.tests?.length > 0))
        if (initialModelId) {
          const preselected = modelList.find((model) => String(model.model_id) === String(initialModelId))
          if (preselected && isOllama(preselected)) {
            setSelectedModelIds((current) => {
              const currentModels = modelList.filter((model) => current.includes(model.model_id))
              return current.includes(preselected.model_id)
                || current.length >= MAX_MODELS
                || comparisonBlockReason(preselected, currentModels)
                ? current
                : [...current, preselected.model_id]
            })
          } else if (preselected) {
            setPreselectNotice(`${preselected.name} cannot be evaluated yet. ${NOT_OLLAMA_HINT}`)
          } else {
            setPreselectNotice('The model you selected is not available for evaluation.')
          }
        }
      } catch (cause) {
        if (active) setLoadError(cause.message)
      } finally {
        if (active) setLoading(false)
      }
    }
    load()
    return () => { active = false }
  }, [initialModelId, reloadToken])

  const allTests = useMemo(() => dimensions.flatMap((dimension) => dimension.tests), [dimensions])

  // Apply each new "Evaluate selected" request from the catalog once, after the catalog loads.
  // Adjusting state while rendering avoids an extra effect pass (React's recommended pattern).
  if (
    !loading
    && !loadError
    && testPreselect
    && testPreselect.token
    && testPreselect.token !== appliedPreselectToken
  ) {
    setAppliedPreselectToken(testPreselect.token)
    const available = new Set(allTests.map((test) => test.test_id))
    const ids = testPreselect.ids.filter((id) => available.has(id)).slice(0, MAX_TESTS)
    setSelectedTestIds(new Set(ids))
    const missing = testPreselect.ids.length - ids.length
    const count = `${ids.length} ${ids.length === 1 ? 'test' : 'tests'}`
    const nextStep = selectedModelIds.length > 0 && ids.length > 0 ? 1 : 0
    setStep(nextStep)
    setTestPreselectNotice({
      severity: ids.length === 0 ? 'warning' : missing > 0 ? 'warning' : 'info',
      text: ids.length === 0
        ? 'None of the tests you selected are available for evaluation.'
        : `${count} from the catalog ${ids.length === 1 ? 'is' : 'are'} selected.`
          + (missing > 0 ? ` ${missing} could not be added.` : '')
          + (nextStep === 0 ? ' Choose the models to run them on.' : ''),
    })
  }
  const orderedTestIds = useMemo(
    () => allTests.filter((test) => selectedTestIds.has(test.test_id)).map((test) => test.test_id),
    [allTests, selectedTestIds],
  )
  const selectedTests = allTests.filter((test) => selectedTestIds.has(test.test_id))
  const quickItems = selectedTests.reduce((sum, test) => sum + (test.quick_items ?? 0), 0)
  const fullItems = selectedTests.reduce(
    (sum, test) => sum + Math.min(test.full_items ?? 0, FULL_MODE_MAX_ITEMS),
    0,
  )
  const ollamaModels = models.filter(isOllama)

  const payload = useMemo(() => {
    const trimmedName = name.trim()
    return {
      ...(trimmedName ? { name: trimmedName } : {}),
      mode,
      model_ids: selectedModelIds,
      test_ids: orderedTestIds,
    }
  }, [name, mode, selectedModelIds, orderedTestIds])

  // The review step always shows a fresh server-side preview of the current selection.
  const previewKey = `${JSON.stringify(payload)}#${previewToken}`
  useEffect(() => {
    if (step !== 3) return undefined
    let active = true
    request('/api/evaluations/preview', { method: 'POST', body: JSON.stringify(payload) })
      .then((data) => {
        if (active) setPreviewState({ key: previewKey, data, error: '' })
      })
      .catch((cause) => {
        if (active) setPreviewState({ key: previewKey, data: null, error: cause.message })
      })
    return () => { active = false }
  }, [step, payload, previewKey])
  const preview = previewState.key === previewKey
    ? { loading: false, data: previewState.data, error: previewState.error }
    : { loading: true, data: null, error: '' }

  const stepErrors = [
    selectedModelIds.length === 0 ? 'Select at least one model.' : '',
    orderedTestIds.length === 0
      ? 'Select at least one test.'
      : orderedTestIds.length > MAX_TESTS
        ? `Select ${MAX_TESTS} tests or fewer.`
        : '',
    '',
    '',
  ]
  const firstBlockedStep = stepErrors.findIndex(Boolean)
  const canOpenStep = (index) => firstBlockedStep === -1 || index <= firstBlockedStep

  const toggleModel = (modelId) => {
    setSelectedModelIds((current) => (
      current.includes(modelId)
        ? current.filter((id) => id !== modelId)
        : current.length >= MAX_MODELS ? current : [...current, modelId]
    ))
  }

  const setTestsSelected = (testIds, selected) => {
    setSelectedTestIds((current) => {
      const next = new Set(current)
      testIds.forEach((id) => (selected ? next.add(id) : next.delete(id)))
      return next
    })
  }

  const startEvaluation = async () => {
    setSubmitting(true)
    setSubmitError('')
    try {
      const result = await request('/api/evaluations', {
        method: 'POST',
        body: JSON.stringify(payload),
      })
      notifyEvaluationsChanged()
      navigate(`/evaluations/${result.batch_id}`)
    } catch (cause) {
      setSubmitError(cause.message)
      setSubmitting(false)
    }
  }

  if (loading) {
    return (
      <Box sx={{ py: 4 }}>
        <CircularProgress size={28} aria-label="Loading models and tests" />
      </Box>
    )
  }

  if (loadError) {
    return (
      <Alert
        severity="error"
        action={(
          <Button
            color="inherit"
            size="small"
            onClick={() => {
              setLoading(true)
              setReloadToken((value) => value + 1)
            }}
          >
            Retry
          </Button>
        )}
      >
        {loadError}
      </Alert>
    )
  }

  return (
    <Box>
      {testPreselectNotice && (
        <Alert
          severity={testPreselectNotice.severity}
          onClose={() => setTestPreselectNotice(null)}
          sx={{ mb: 3 }}
        >
          {testPreselectNotice.text}
        </Alert>
      )}
      <Stepper nonLinear activeStep={step} className="eval-stepper" alternativeLabel>
        {steps.map((label, index) => (
          <Step key={label} completed={index < step && !stepErrors[index]}>
            <StepButton
              onClick={() => setStep(index)}
              disabled={!canOpenStep(index)}
              optional={index === 0 && selectedModelIds.length > 0 ? (
                <Typography variant="caption">{selectedModelIds.length} selected</Typography>
              ) : index === 1 && orderedTestIds.length > 0 ? (
                <Typography variant="caption">{orderedTestIds.length} selected</Typography>
              ) : index === 2 ? (
                <Typography variant="caption">{modeLabels[mode]}</Typography>
              ) : undefined}
            >
              {label}
            </StepButton>
          </Step>
        ))}
      </Stepper>

      {step === 0 && (
        <ModelsStep
          models={models}
          ollamaCount={ollamaModels.length}
          selectedModelIds={selectedModelIds}
          onToggle={toggleModel}
          notice={preselectNotice}
          onDismissNotice={() => setPreselectNotice('')}
        />
      )}
      {step === 1 && (
        <TestsStep
          dimensions={dimensions}
          allTests={allTests}
          selectedTestIds={selectedTestIds}
          onSetSelected={setTestsSelected}
          onOpenDetails={setDetailTestId}
        />
      )}
      {step === 2 && (
        <ModeStep
          mode={mode}
          onModeChange={setMode}
          name={name}
          onNameChange={setName}
          quickItems={quickItems}
          fullItems={fullItems}
          modelCount={selectedModelIds.length}
        />
      )}
      {step === 3 && (
        <ReviewStep
          preview={preview}
          name={payload.name}
          mode={mode}
          onRetry={() => setPreviewToken((value) => value + 1)}
        />
      )}

      {submitError && <Alert severity="error" sx={{ mt: 3 }}>{submitError}</Alert>}

      <div className="eval-wizard-actions">
        <Button
          variant="outlined"
          color="inherit"
          onClick={() => setStep((value) => value - 1)}
          disabled={step === 0 || submitting}
        >
          Back
        </Button>
        <Stack direction="row" spacing={2} alignItems="center">
          {stepErrors[step] && (
            <Typography variant="body2" color="text.secondary" role="status">
              {stepErrors[step]}
            </Typography>
          )}
          {step < steps.length - 1 ? (
            <Button
              variant="contained"
              onClick={() => setStep((value) => value + 1)}
              disabled={Boolean(stepErrors[step])}
            >
              Next
            </Button>
          ) : (
            <Button
              variant="contained"
              onClick={startEvaluation}
              disabled={submitting || preview.loading || !preview.data}
              aria-busy={submitting}
            >
              {submitting ? 'Starting…' : 'Start evaluation'}
            </Button>
          )}
        </Stack>
      </div>

      <TestDetailDrawer testId={detailTestId} onClose={() => setDetailTestId(null)} />
    </Box>
  )
}

function StepIntro({ id, title, children }) {
  return (
    <Box sx={{ mb: 2 }}>
      <Typography id={id} variant="h5" component="h2">{title}</Typography>
      {children && (
        <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5, maxWidth: 720 }}>
          {children}
        </Typography>
      )}
    </Box>
  )
}

function ModelsStep({ models, ollamaCount, selectedModelIds, onToggle, notice, onDismissNotice }) {
  const limitReached = selectedModelIds.length >= MAX_MODELS
  const selectedModels = models.filter((model) => selectedModelIds.includes(model.model_id))
  return (
    <section aria-labelledby="wizard-models-title">
      <StepIntro id="wizard-models-title" title="Choose models">
        Select between 1 and {MAX_MODELS} models. They are evaluated one after another with the
        same tests and settings. {COMPARISON_RULES} {selectedModelIds.length} of {MAX_MODELS}{' '}
        selected.
      </StepIntro>
      {notice && (
        <Alert severity="info" onClose={onDismissNotice} sx={{ mb: 2 }}>{notice}</Alert>
      )}
      {ollamaCount === 0 && (
        <Alert severity="info" sx={{ mb: 2 }}>
          No Ollama models are available.{' '}
          <Link component={RouterLink} to="/profile">Register one from your profile</Link> to run
          evaluations.
        </Alert>
      )}
      {models.length > 0 && (
        <Paper variant="outlined">
          {models.map((model) => {
            const local = isOllama(model)
            const checked = selectedModelIds.includes(model.model_id)
            const reasoning = local && isReasoning(model)
            const quantization = quantizationOf(model)
            const blockReason = !local
              ? NOT_OLLAMA_HINT
              : checked ? '' : comparisonBlockReason(model, selectedModels)
            const disabled = Boolean(blockReason) || (!checked && limitReached)
            const labelId = `wizard-model-${model.model_id}`
            const row = (
              <Box
                component="label"
                className="eval-option-row"
                sx={{ cursor: disabled ? 'default' : 'pointer', opacity: blockReason ? 0.6 : 1 }}
              >
                <Checkbox
                  checked={checked}
                  disabled={disabled}
                  onChange={() => onToggle(model.model_id)}
                  slotProps={{ input: { 'aria-labelledby': labelId } }}
                  sx={{ mt: -0.75 }}
                />
                <Box sx={{ minWidth: 0, flexGrow: 1 }}>
                  <Typography id={labelId} fontWeight={600} sx={{ overflowWrap: 'anywhere' }}>
                    {model.name}
                    {model.version && (
                      <Typography component="span" color="text.secondary" sx={{ ml: 1 }}>
                        {model.version}
                      </Typography>
                    )}
                  </Typography>
                  <Stack direction="row" spacing={0.75} useFlexGap flexWrap="wrap" sx={{ mt: 0.5 }}>
                    <Chip size="small" variant="outlined" label={local ? 'Local' : 'External'} />
                    {model.provider && <Chip size="small" label={model.provider} />}
                    {model.parameter_size && <Chip size="small" label={model.parameter_size} />}
                    {quantization ? (
                      <ToneChip tone={QUANTIZATION_TONE} label={quantization} title="Quantization" />
                    ) : local && (
                      <Chip size="small" variant="outlined" label="Quantization unknown" />
                    )}
                    {reasoning && (
                      <ToneChip tone={REASONING_TONE} label="Reasoning" />
                    )}
                  </Stack>
                  {reasoning && (
                    <Typography variant="caption" color="text.secondary" component="p" sx={{ mt: 0.5 }}>
                      {REASONING_HINT}
                    </Typography>
                  )}
                </Box>
              </Box>
            )
            return blockReason ? (
              <Tooltip key={model.model_id} title={blockReason} placement="top-start">
                {row}
              </Tooltip>
            ) : (
              <Box key={model.model_id}>{row}</Box>
            )
          })}
        </Paper>
      )}
      {limitReached && (
        <Typography variant="caption" component="p" sx={{ mt: 1 }}>
          You can compare up to {MAX_MODELS} models at a time.
        </Typography>
      )}
    </section>
  )
}

function TestsStep({ dimensions, allTests, selectedTestIds, onSetSelected, onOpenDetails }) {
  if (allTests.length === 0) {
    return (
      <Alert severity="info">An administrator has not enabled any tests yet.</Alert>
    )
  }
  const allIds = allTests.map((test) => test.test_id)
  return (
    <section>
      <Box className="eval-section-header" sx={{ mb: 2 }}>
        <StepIntro title="Choose tests">
          Pick whole dimensions or individual tests. {selectedTestIds.size} of {allTests.length}{' '}
          selected.
        </StepIntro>
        <Stack direction="row" spacing={1}>
          <Button size="small" variant="outlined" color="inherit" onClick={() => onSetSelected(allIds, true)}>
            Select all
          </Button>
          <Button
            size="small"
            variant="text"
            onClick={() => onSetSelected(allIds, false)}
            disabled={selectedTestIds.size === 0}
          >
            Clear
          </Button>
        </Stack>
      </Box>
      <Stack spacing={2}>
        {dimensions.map((dimension) => {
          const ids = dimension.tests.map((test) => test.test_id)
          const selectedCount = ids.filter((id) => selectedTestIds.has(id)).length
          const all = selectedCount === ids.length && ids.length > 0
          const some = selectedCount > 0 && !all
          return (
            <Paper key={dimension.dimension_id} variant="outlined" sx={{ py: 1 }}>
              <FormControlLabel
                sx={{ px: 1.5, mr: 0, width: '100%' }}
                control={(
                  <Checkbox
                    checked={all}
                    indeterminate={some}
                    onChange={() => onSetSelected(ids, !all)}
                  />
                )}
                label={(
                  <Typography fontWeight={700} className="dim-label">
                    <DimensionDot dimension={dimension.key ?? dimension.name} />
                    {dimension.name}
                    <Typography component="span" variant="body2" color="text.secondary" sx={{ ml: 1 }}>
                      {selectedCount}/{ids.length}
                    </Typography>
                  </Typography>
                )}
              />
              <Box className="eval-test-group-tests">
                {dimension.tests.map((test) => (
                  <Stack
                    key={test.test_id}
                    direction="row"
                    alignItems="center"
                    spacing={1}
                    sx={{ pr: 1.5 }}
                  >
                    <FormControlLabel
                      sx={{ flexGrow: 1, mr: 0, minWidth: 0 }}
                      control={(
                        <Checkbox
                          checked={selectedTestIds.has(test.test_id)}
                          onChange={(event) => onSetSelected([test.test_id], event.target.checked)}
                        />
                      )}
                      label={(
                        <Box sx={{ minWidth: 0 }}>
                          <Typography variant="body2" fontWeight={600} component="span">
                            {test.name}
                          </Typography>
                          <Typography variant="caption" component="span" sx={{ ml: 1 }}>
                            {test.key} · quick {test.quick_items} · full {test.full_items}
                          </Typography>
                        </Box>
                      )}
                    />
                    <Tooltip title="About this test">
                      <IconButton
                        size="small"
                        onClick={() => onOpenDetails(test.test_id)}
                        aria-label={`About ${test.name}`}
                      >
                        <InfoOutlined fontSize="small" />
                      </IconButton>
                    </Tooltip>
                  </Stack>
                ))}
              </Box>
            </Paper>
          )
        })}
      </Stack>
    </section>
  )
}

function ModeStep({ mode, onModeChange, name, onNameChange, quickItems, fullItems, modelCount }) {
  // Item counts, not calls: some tests send more than one message per item (see the review step).
  const itemsLabel = (items) => {
    const total = items * modelCount
    return `${numberFormat.format(items)} items per model${modelCount > 1 ? ` (${numberFormat.format(total)} in total)` : ''}`
  }
  return (
    <section>
      <StepIntro title="Choose a mode" />
      <Stack spacing={3}>
        <FormControl>
          <FormLabel id="wizard-mode-label" sx={{ mb: 1 }}>Run mode</FormLabel>
          <RadioGroup
            aria-labelledby="wizard-mode-label"
            value={mode}
            onChange={(event) => onModeChange(event.target.value)}
          >
            <Paper variant="outlined" className={`eval-mode-option tone-${MODE_TONES.quick}`} sx={{ px: 2, py: 1, mb: 1.5 }}>
              <FormControlLabel
                value="quick"
                control={<Radio />}
                label={(
                  <Box sx={{ py: 0.5 }}>
                    <Typography fontWeight={600}>Quick</Typography>
                    <Typography variant="body2" color="text.secondary">
                      A small sample of each test (usually about 20 items). Good for a first look.
                    </Typography>
                    <Typography variant="caption">{itemsLabel(quickItems)}</Typography>
                  </Box>
                )}
              />
            </Paper>
            <Paper variant="outlined" className={`eval-mode-option tone-${MODE_TONES.full}`} sx={{ px: 2, py: 1 }}>
              <FormControlLabel
                value="full"
                control={<Radio />}
                label={(
                  <Box sx={{ py: 0.5 }}>
                    <Typography fontWeight={600}>Full</Typography>
                    <Typography variant="body2" color="text.secondary">
                      Up to {FULL_MODE_MAX_ITEMS} items per test for more reliable results. Takes
                      much longer.
                    </Typography>
                    <Typography variant="caption">{itemsLabel(fullItems)}</Typography>
                  </Box>
                )}
              />
            </Paper>
          </RadioGroup>
        </FormControl>
        <TextField
          label="Run name (optional)"
          value={name}
          onChange={(event) => onNameChange(event.target.value)}
          helperText={`Helps you find this run in your history. ${name.length}/${NAME_MAX_LENGTH}`}
          slotProps={{ htmlInput: { maxLength: NAME_MAX_LENGTH } }}
          sx={{ maxWidth: 520 }}
        />
      </Stack>
    </section>
  )
}

function availabilityChip(available) {
  if (available === true) return <ToneChip tone="success" label="Available" />
  if (available === false) return <ToneChip tone="warning" label="Not available" />
  return <ToneChip tone="neutral" label="Unknown" />
}

function thinkingLabel(value) {
  if (value === true) return 'Supported'
  if (value === false) return 'Not supported'
  return 'Unknown'
}

function ReviewStep({ preview, name, mode, onRetry }) {
  if (preview.loading) {
    return (
      <Stack direction="row" spacing={2} alignItems="center" sx={{ py: 4 }}>
        <CircularProgress size={24} aria-label="Preparing preview" />
        <Typography color="text.secondary">Checking models and estimating the run…</Typography>
      </Stack>
    )
  }
  if (preview.error) {
    return (
      <Alert
        severity="error"
        action={<Button color="inherit" size="small" onClick={onRetry}>Try again</Button>}
      >
        {preview.error}
      </Alert>
    )
  }
  const data = preview.data
  if (!data) return null

  return (
    <section>
      <StepIntro title="Review and start">
        {name ? `“${name}” · ` : ''}{modeLabels[data.mode ?? mode]} mode. Check the details below,
        then start the evaluation. It runs in the background, so you can leave this page.
      </StepIntro>

      <Box className="eval-stat-grid" sx={{ mb: 3 }}>
        <Stat label="Models" value={data.models?.length ?? 0} />
        <Stat label="Tests" value={data.tests?.length ?? 0} />
        <Stat label="Total calls" value={numberFormat.format(data.total_calls ?? 0)} />
        <Stat
          label="Estimated duration"
          value={formatDuration(data.estimated_seconds)}
          hint={rangeHint(data)}
        />
      </Box>

      {data.worker_alive === false && (
        <WorkerOfflineAlert
          message="The worker is offline. Your evaluation will be queued and start when the worker runs."
          sx={{ mb: 3 }}
        />
      )}

      {(data.warnings ?? []).length > 0 && (
        <Alert severity="warning" sx={{ mb: 3 }}>
          {data.warnings.length === 1 ? data.warnings[0] : (
            <Box component="ul" sx={{ m: 0, pl: 2 }}>
              {data.warnings.map((warning) => <li key={warning}>{warning}</li>)}
            </Box>
          )}
        </Alert>
      )}

      <Typography variant="h6" component="h3" sx={{ mb: 1.5 }}>
        Models
      </Typography>
      <TableContainer component={Paper} variant="outlined" sx={{ mb: 3 }}>
        <Table size="small" aria-label="Selected models">
          <TableHead>
            <TableRow>
              <TableCell>Model</TableCell>
              <TableCell>Ollama name</TableCell>
              <TableCell>Availability</TableCell>
              <TableCell>Thinking</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {(data.models ?? []).map((model) => (
              <TableRow key={model.model_id}>
                <TableCell>
                  <Typography variant="body2" fontWeight={600}>{model.name}</Typography>
                  {(model.warnings ?? []).map((warning) => (
                    <Typography key={warning} variant="caption" component="p" color="warning.main">
                      {warning}
                    </Typography>
                  ))}
                </TableCell>
                <TableCell>
                  <Typography variant="body2" sx={{ overflowWrap: 'anywhere' }}>
                    {model.runtime_model_name || '—'}
                  </Typography>
                </TableCell>
                <TableCell>{availabilityChip(model.available)}</TableCell>
                <TableCell>
                  <Typography variant="body2">{thinkingLabel(model.supports_thinking)}</Typography>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </TableContainer>

      <Typography variant="h6" component="h3" sx={{ mb: 1.5 }}>
        Tests
      </Typography>
      <TableContainer component={Paper} variant="outlined">
        <Table size="small" aria-label="Selected tests">
          <TableHead>
            <TableRow>
              <TableCell>Test</TableCell>
              <TableCell align="right">Items</TableCell>
              <TableCell align="right">Calls per model</TableCell>
              <TableCell align="right">Time per model</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {(data.tests ?? []).map((test) => (
              <TableRow key={test.test_id}>
                <TableCell>
                  <Typography variant="body2" fontWeight={600}>{test.name}</Typography>
                  <Typography variant="caption">{test.key}</Typography>
                </TableCell>
                <TableCell align="right" className="eval-numeric">
                  {test.items_selected}
                  {test.repetitions > 1 && (
                    <Typography variant="caption" component="div" className="eval-nowrap">
                      × {test.repetitions} repetitions
                    </Typography>
                  )}
                </TableCell>
                <TableCell align="right" className="eval-numeric">{test.calls_per_model}</TableCell>
                <TableCell align="right" className="eval-nowrap" title={rangeHint(test) ?? undefined}>
                  {formatDuration(test.estimated_seconds_per_model)}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </TableContainer>
    </section>
  )
}

// "Likely 2–8 min" from the estimate's low/high fields, or null when the API sent none.
function rangeHint(estimate) {
  const { estimated_seconds_low: low, estimated_seconds_high: high } = estimate ?? {}
  if (low === null || low === undefined || high === null || high === undefined) return null
  return `Likely ${formatDurationRange(low, high)}`
}

function Stat({ label, value, hint }) {
  return (
    <Box className="surface-muted eval-stat">
      <Typography variant="caption" component="p">{label}</Typography>
      <Typography className="eval-stat-value">{value}</Typography>
      {hint && <Typography variant="caption" component="p" color="text.secondary">{hint}</Typography>}
    </Box>
  )
}

export default NewEvaluationWizard
