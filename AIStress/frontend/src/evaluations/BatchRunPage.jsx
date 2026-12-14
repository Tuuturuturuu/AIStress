import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  CircularProgress,
  Collapse,
  FormControl,
  IconButton,
  InputLabel,
  LinearProgress,
  MenuItem,
  Paper,
  Select,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TablePagination,
  TableRow,
  Typography,
} from '@mui/material'
import KeyboardArrowDownRounded from '@mui/icons-material/KeyboardArrowDownRounded'
import KeyboardArrowUpRounded from '@mui/icons-material/KeyboardArrowUpRounded'
import { Link as RouterLink, useParams } from 'react-router-dom'
import AppHeader from '../AppHeader.jsx'
import { request } from '../api.js'
import ConfirmDialog from './ConfirmDialog.jsx'
import ExportMenu from './ExportMenu.jsx'
import { notifyEvaluationsChanged } from './evaluationEvents.js'
import StatusChip from './StatusChip.jsx'
import WorkerOfflineAlert from './WorkerOfflineAlert.jsx'
import {
  countColumns,
  executionStatus,
  formatDateTime,
  formatElapsed,
  formatLatency,
  formatTime,
  formatValue,
  hasViewableResults,
  isActiveStatus,
  liveDuration,
  modeLabels,
  outcomes,
  progressClass,
  progressPercent,
  progressText,
  useNow,
} from './statusLabels.js'
import { usePolling } from './usePolling.js'
import './evaluations.css'

const POLL_MS = 2000
const LOG_LIMIT = 100
const emptyFilters = { eval_id: '', test_id: '', status: '', outcome: '' }

function BatchRunPage() {
  const { batchId } = useParams()
  const [batch, setBatch] = useState(null)
  const [receivedAt, setReceivedAt] = useState(0)
  const [loading, setLoading] = useState(true)
  const [batchError, setBatchError] = useState({ message: '', status: null })
  const [logs, setLogs] = useState([])
  const [logsError, setLogsError] = useState('')
  const [filters, setFilters] = useState(emptyFilters)
  const [page, setPage] = useState(0)
  const [rowsPerPage, setRowsPerPage] = useState(25)
  const [executions, setExecutions] = useState({ total: 0, items: [] })
  const [executionsLoading, setExecutionsLoading] = useState(true)
  const [executionsError, setExecutionsError] = useState('')
  const [cancelOpen, setCancelOpen] = useState(false)
  const [cancelBusy, setCancelBusy] = useState(false)
  const [cancelError, setCancelError] = useState('')
  const [message, setMessage] = useState('')
  const executionsSeq = useRef(0)

  const loadBatch = useCallback(async () => {
    try {
      setBatch(await request(`/api/evaluations/${batchId}`))
      setReceivedAt(Date.now())
      setBatchError({ message: '', status: null })
    } catch (cause) {
      setBatchError({ message: cause.message, status: cause.status ?? null })
    } finally {
      setLoading(false)
    }
  }, [batchId])

  const loadLogs = useCallback(async () => {
    try {
      const result = await request(`/api/evaluations/${batchId}/logs?limit=${LOG_LIMIT}`)
      setLogs(Array.isArray(result) ? result : [])
      setLogsError('')
    } catch (cause) {
      setLogsError(cause.message)
    }
  }, [batchId])

  const executionsQuery = useMemo(() => {
    const params = new URLSearchParams()
    Object.entries(filters).forEach(([key, value]) => {
      if (value !== '') params.set(key, value)
    })
    params.set('offset', String(page * rowsPerPage))
    params.set('limit', String(rowsPerPage))
    return params.toString()
  }, [filters, page, rowsPerPage])

  const loadExecutions = useCallback(async () => {
    const seq = executionsSeq.current + 1
    executionsSeq.current = seq
    setExecutionsLoading(true)
    try {
      const result = await request(`/api/evaluations/${batchId}/executions?${executionsQuery}`)
      if (seq !== executionsSeq.current) return
      setExecutions({ total: result.total ?? 0, items: result.items ?? [] })
      setExecutionsError('')
    } catch (cause) {
      if (seq === executionsSeq.current) setExecutionsError(cause.message)
    } finally {
      if (seq === executionsSeq.current) setExecutionsLoading(false)
    }
  }, [batchId, executionsQuery])

  useEffect(() => {
    const timeoutId = window.setTimeout(() => {
      loadBatch()
      loadLogs()
    }, 0)
    return () => window.clearTimeout(timeoutId)
  }, [loadBatch, loadLogs])

  useEffect(() => {
    const timeoutId = window.setTimeout(loadExecutions, 0)
    return () => window.clearTimeout(timeoutId)
  }, [loadExecutions])

  const active = Boolean(batch) && (
    isActiveStatus(batch.status)
    || (batch.evaluations ?? []).some((evaluation) => isActiveStatus(evaluation.status))
  )

  usePolling(
    () => Promise.all([loadBatch(), loadExecutions(), loadLogs()]),
    { enabled: active, intervalMs: POLL_MS },
  )

  // One last refresh of the tables when the run finishes, so they match the final summary.
  const wasActive = useRef(false)
  useEffect(() => {
    if (wasActive.current && !active) {
      loadExecutions()
      loadLogs()
      notifyEvaluationsChanged()
    }
    wasActive.current = active
  }, [active, loadExecutions, loadLogs])

  const updateFilter = (key, value) => {
    setFilters((current) => ({ ...current, [key]: value }))
    setPage(0)
  }

  const cancelBatch = async () => {
    setCancelBusy(true)
    setCancelError('')
    try {
      await request(`/api/evaluations/${batchId}/cancel`, { method: 'POST' })
      notifyEvaluationsChanged()
      setCancelOpen(false)
      setMessage('Stop requested. A model that is answering right now finishes its current item first.')
      await loadBatch()
    } catch (cause) {
      setCancelError(cause.message)
    } finally {
      setCancelBusy(false)
    }
  }

  const evaluations = batch?.evaluations ?? []
  const anyRunning = evaluations.some((evaluation) => evaluation.status === 'EN_EJECUCION')
  // Running durations tick every second between polls.
  const now = useNow(anyRunning)
  const batchSeconds = liveDuration(batch?.duration_seconds ?? null, active, receivedAt, now)
  const modelNameByEval = Object.fromEntries(
    evaluations.map((evaluation) => [evaluation.eval_id, evaluation.model_name]),
  )
  const tests = batch?.tests ?? []
  const testNameById = Object.fromEntries(tests.map((test) => [test.test_id, test.name]))

  return (
    <>
      <AppHeader />
      <Box component="main" className="page-container main-content">
        {loading ? (
          <CircularProgress aria-label="Loading evaluation" />
        ) : !batch ? (
          <Stack spacing={2} alignItems="flex-start">
            <Alert severity="error">
              {batchError.status === 404
                ? 'This evaluation was not found. It may have been deleted.'
                : batchError.message || 'The evaluation could not be loaded.'}
            </Alert>
            <Button component={RouterLink} to="/evaluations?tab=history" variant="outlined" color="inherit">
              Back to history
            </Button>
          </Stack>
        ) : (
          <>
            <header className="page-header">
              <div>
                <p className="page-eyebrow">Evaluation run</p>
                <h1 className="page-title">{batch.name || 'Untitled evaluation'}</h1>
                <p className="page-subtitle">
                  {modeLabels[batch.mode] ?? batch.mode} mode · {evaluations.length}{' '}
                  {evaluations.length === 1 ? 'model' : 'models'} · {tests.length}{' '}
                  {tests.length === 1 ? 'test' : 'tests'} · Created {formatDateTime(batch.created_at)}
                </p>
              </div>
              <Stack direction="row" spacing={1}>
                <Button component={RouterLink} to="/evaluations?tab=history" variant="outlined" color="inherit">
                  All evaluations
                </Button>
                {hasViewableResults(batch) && (
                  <Button component={RouterLink} to={`/results/${batch.batch_id}`} variant="contained">
                    View results
                  </Button>
                )}
                <ExportMenu batch={batch} />
                {active && (
                  <Button
                    variant="outlined"
                    color="warning"
                    onClick={() => {
                      setCancelError('')
                      setCancelOpen(true)
                    }}
                  >
                    Cancel evaluation
                  </Button>
                )}
              </Stack>
            </header>

            <Stack spacing={4}>
              {batchError.message && <Alert severity="error">{batchError.message}</Alert>}
              {message && <Alert severity="info" onClose={() => setMessage('')}>{message}</Alert>}
              {active && batch.worker_alive === false && <WorkerOfflineAlert />}

              <Paper variant="outlined" sx={{ p: 3 }}>
                <Stack
                  direction="row"
                  spacing={1.5}
                  alignItems="center"
                  justifyContent="space-between"
                  sx={{ mb: 1.5 }}
                >
                  <Typography variant="h6" component="h2">Overall progress</Typography>
                  <StatusChip kind="evaluation" value={batch.status} size="medium" />
                </Stack>
                <LinearProgress
                  variant={active && !batch.progress?.total ? 'indeterminate' : 'determinate'}
                  value={progressPercent(batch.progress)}
                  aria-label="Overall progress"
                  className={progressClass(batch.status)}
                  sx={{ height: 8, borderRadius: 4 }}
                />
                <Stack
                  direction={{ xs: 'column', sm: 'row' }}
                  spacing={{ xs: 0.5, sm: 2 }}
                  justifyContent="space-between"
                  sx={{ mt: 1 }}
                >
                  <Typography variant="body2" color="text.secondary" role="status">
                    {progressText(batch.progress)}
                    {active ? ' · Updating every 2 seconds' : ''}
                  </Typography>
                  <Typography
                    variant="body2"
                    className="eval-nowrap"
                    title="From the first model's start to the last model's finish"
                  >
                    {active ? 'Elapsed so far' : 'Total time'}:{' '}
                    <strong className="eval-numeric">{formatElapsed(batchSeconds)}</strong>
                  </Typography>
                </Stack>
              </Paper>

              <section aria-labelledby="batch-models-title">
                <Typography id="batch-models-title" component="h2" className="section-title">
                  Models
                </Typography>
                <Box className="eval-model-grid">
                  {evaluations.map((evaluation) => (
                    <ModelRunCard
                      key={evaluation.eval_id}
                      evaluation={evaluation}
                      seconds={liveDuration(
                        evaluation.duration_seconds,
                        evaluation.status === 'EN_EJECUCION',
                        receivedAt,
                        now,
                      )}
                    />
                  ))}
                </Box>
              </section>

              <section aria-labelledby="batch-results-title">
                <Typography id="batch-results-title" component="h2" className="section-title">
                  Results by test
                </Typography>
                <ResultsTable
                  counts={batch.counts ?? []}
                  modelNameByEval={modelNameByEval}
                  testNameById={testNameById}
                />
              </section>

              <section aria-labelledby="batch-executions-title">
                <Typography id="batch-executions-title" component="h2" className="section-title">
                  Executions
                </Typography>
                <ExecutionFilters
                  filters={filters}
                  evaluations={evaluations}
                  tests={tests}
                  onChange={updateFilter}
                  onClear={() => {
                    setFilters(emptyFilters)
                    setPage(0)
                  }}
                />
                {executionsError && <Alert severity="error" sx={{ mb: 2 }}>{executionsError}</Alert>}
                <ExecutionsTable
                  executions={executions}
                  loading={executionsLoading}
                  page={page}
                  rowsPerPage={rowsPerPage}
                  onPageChange={setPage}
                  onRowsPerPageChange={(value) => {
                    setRowsPerPage(value)
                    setPage(0)
                  }}
                />
              </section>

              <section aria-labelledby="batch-logs-title">
                <Typography id="batch-logs-title" component="h2" className="section-title">
                  Activity log
                </Typography>
                {logsError && <Alert severity="error" sx={{ mb: 2 }}>{logsError}</Alert>}
                <LogList logs={logs} modelNameByEval={modelNameByEval} />
              </section>
            </Stack>
          </>
        )}
      </Box>

      <ConfirmDialog
        open={cancelOpen}
        title="Stop this evaluation?"
        description="Queued items will be skipped. A model that is answering right now finishes its current item first. Results collected so far are kept."
        confirmLabel="Stop evaluation"
        cancelLabel="Keep running"
        confirmColor="warning"
        busy={cancelBusy}
        error={cancelError}
        onConfirm={cancelBatch}
        onClose={() => setCancelOpen(false)}
      />
    </>
  )
}

function ModelRunCard({ evaluation, seconds }) {
  const running = evaluation.status === 'EN_EJECUCION'
  const snapshot = evaluation.model_snapshot ?? {}
  const hasSnapshot = Object.keys(snapshot).length > 0
  const digest = snapshot.digest ? String(snapshot.digest).replace(/^sha256:/, '').slice(0, 12) : null
  const thinking = snapshot.supports_thinking === true
    ? 'Supported'
    : snapshot.supports_thinking === false ? 'Not supported' : null

  return (
    <Card className="status-card">
      <CardContent>
        <Stack spacing={1.5}>
          <Stack direction="row" justifyContent="space-between" alignItems="flex-start" spacing={1}>
            <Typography variant="h6" component="h3" sx={{ overflowWrap: 'anywhere' }}>
              {evaluation.model_name}
            </Typography>
            <StatusChip kind="evaluation" value={evaluation.status} />
          </Stack>
          <Box>
            <LinearProgress
              variant="determinate"
              value={progressPercent(evaluation.progress)}
              aria-label={`Progress of ${evaluation.model_name}`}
              className={progressClass(evaluation.status)}
              sx={{ height: 6, borderRadius: 3 }}
            />
            <Typography variant="caption">{progressText(evaluation.progress)}</Typography>
          </Box>
          {evaluation.error_message && (
            <Alert severity="error" sx={{ overflowWrap: 'anywhere' }}>{evaluation.error_message}</Alert>
          )}
          <dl className="eval-detail-list">
            <DetailRow label="Started" value={evaluation.started_at ? formatDateTime(evaluation.started_at) : null} />
            <DetailRow label="Finished" value={evaluation.finished_at ? formatDateTime(evaluation.finished_at) : null} />
            <DetailRow
              label={running ? 'Elapsed' : 'Duration'}
              value={(
                <span className="eval-numeric">
                  {formatElapsed(seconds)}{running && seconds !== null ? ' (running)' : ''}
                </span>
              )}
            />
            {hasSnapshot && (
              <>
                <DetailRow label="Ollama model" value={snapshot.runtime_model_name} />
                <DetailRow label="Parameter size" value={snapshot.parameter_size} />
                <DetailRow label="Quantization" value={snapshot.quantization} />
                <DetailRow
                  label="Digest"
                  value={digest ? <span title={snapshot.digest}>{digest}</span> : null}
                />
                <DetailRow label="Ollama version" value={snapshot.ollama_version} />
                <DetailRow label="Thinking" value={thinking} />
              </>
            )}
          </dl>
          {!hasSnapshot && (
            <Typography variant="caption">
              Model details are recorded when this model starts running.
            </Typography>
          )}
        </Stack>
      </CardContent>
    </Card>
  )
}

function ResultsTable({ counts, modelNameByEval, testNameById }) {
  if (counts.length === 0) {
    return (
      <Box className="surface-muted" sx={{ px: 3, py: 4, textAlign: 'center' }}>
        <Typography color="text.secondary">No results yet.</Typography>
      </Box>
    )
  }
  return (
    <TableContainer component={Paper} variant="outlined">
      <Table size="small" aria-label="Outcome counts by model and test">
        <TableHead>
          <TableRow>
            <TableCell>Model</TableCell>
            <TableCell>Test</TableCell>
            {countColumns.map((column) => (
              <TableCell key={column.key} align="right">{column.label}</TableCell>
            ))}
            <TableCell align="right">Total</TableCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {counts.map((row) => (
            <TableRow key={`${row.eval_id}-${row.test_id}`}>
              <TableCell>{modelNameByEval[row.eval_id] ?? `Evaluation ${row.eval_id}`}</TableCell>
              <TableCell>
                <Typography variant="body2" fontWeight={600}>{row.test_key}</Typography>
                {testNameById[row.test_id] && (
                  <Typography variant="caption">{testNameById[row.test_id]}</Typography>
                )}
              </TableCell>
              {countColumns.map((column) => (
                <TableCell key={column.key} align="right" className="eval-numeric">
                  {row[column.key] ?? 0}
                </TableCell>
              ))}
              <TableCell align="right" className="eval-numeric">
                <strong>{row.total ?? 0}</strong>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  )
}

function ExecutionFilters({ filters, evaluations, tests, onChange, onClear }) {
  const hasFilters = Object.values(filters).some((value) => value !== '')
  return (
    <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5} sx={{ mb: 2 }} alignItems={{ sm: 'center' }}>
      <FilterSelect
        id="filter-model"
        label="Model"
        value={filters.eval_id}
        onChange={(value) => onChange('eval_id', value)}
        options={evaluations.map((evaluation) => ({ value: String(evaluation.eval_id), label: evaluation.model_name }))}
      />
      <FilterSelect
        id="filter-test"
        label="Test"
        value={filters.test_id}
        onChange={(value) => onChange('test_id', value)}
        options={tests.map((test) => ({ value: String(test.test_id), label: `${test.key} · ${test.name}` }))}
      />
      <FilterSelect
        id="filter-status"
        label="Status"
        value={filters.status}
        onChange={(value) => onChange('status', value)}
        options={Object.entries(executionStatus).map(([value, info]) => ({ value, label: info.label }))}
      />
      <FilterSelect
        id="filter-outcome"
        label="Outcome"
        value={filters.outcome}
        onChange={(value) => onChange('outcome', value)}
        options={Object.entries(outcomes).map(([value, info]) => ({ value, label: info.label }))}
      />
      <Button variant="text" onClick={onClear} disabled={!hasFilters} sx={{ flexShrink: 0 }}>
        Clear filters
      </Button>
    </Stack>
  )
}

function FilterSelect({ id, label, value, options, onChange }) {
  return (
    <FormControl size="small" sx={{ minWidth: 160, flex: 1 }}>
      <InputLabel id={`${id}-label`}>{label}</InputLabel>
      <Select
        labelId={`${id}-label`}
        label={label}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      >
        <MenuItem value="">All</MenuItem>
        {options.map((option) => (
          <MenuItem key={option.value} value={option.value}>{option.label}</MenuItem>
        ))}
      </Select>
    </FormControl>
  )
}

function ExecutionsTable({ executions, loading, page, rowsPerPage, onPageChange, onRowsPerPageChange }) {
  const [expanded, setExpanded] = useState(() => new Set())

  const toggle = (execId) => {
    setExpanded((current) => {
      const next = new Set(current)
      if (next.has(execId)) next.delete(execId)
      else next.add(execId)
      return next
    })
  }

  return (
    <Paper variant="outlined">
      <TableContainer>
        <Table size="small" aria-label="Executions">
          <TableHead>
            <TableRow>
              <TableCell padding="checkbox"><span className="visually-hidden">Details</span></TableCell>
              <TableCell>Item</TableCell>
              <TableCell>Model</TableCell>
              <TableCell>Test</TableCell>
              <TableCell>Status</TableCell>
              <TableCell>Outcome</TableCell>
              <TableCell>Answer</TableCell>
              <TableCell align="right">Latency</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {executions.items.length === 0 && (
              <TableRow>
                <TableCell colSpan={8}>
                  <Typography variant="body2" color="text.secondary" sx={{ py: 2, textAlign: 'center' }}>
                    {loading ? 'Loading executions…' : 'No executions match these filters.'}
                  </Typography>
                </TableCell>
              </TableRow>
            )}
            {executions.items.map((execution) => {
              const isOpen = expanded.has(execution.exec_id)
              const detailId = `execution-detail-${execution.exec_id}`
              return (
                <Fragment key={execution.exec_id}>
                  <TableRow hover sx={{ '& > td': { borderBottom: isOpen ? 0 : undefined } }}>
                    <TableCell padding="checkbox">
                      <IconButton
                        size="small"
                        onClick={() => toggle(execution.exec_id)}
                        aria-expanded={isOpen}
                        aria-controls={detailId}
                        aria-label={`${isOpen ? 'Hide' : 'Show'} details for ${execution.item_external_id}`}
                      >
                        {isOpen ? <KeyboardArrowUpRounded /> : <KeyboardArrowDownRounded />}
                      </IconButton>
                    </TableCell>
                    <TableCell sx={{ overflowWrap: 'anywhere', maxWidth: 220 }}>
                      <Typography variant="body2">{execution.item_external_id ?? '—'}</Typography>
                    </TableCell>
                    <TableCell>{execution.model_name}</TableCell>
                    <TableCell className="eval-nowrap">{execution.test_key}</TableCell>
                    <TableCell><StatusChip kind="execution" value={execution.status} /></TableCell>
                    <TableCell>
                      {execution.outcome
                        ? <StatusChip kind="outcome" value={execution.outcome} />
                        : <Typography variant="body2" color="text.secondary">—</Typography>}
                    </TableCell>
                    <TableCell sx={{ maxWidth: 240 }}>
                      <Typography variant="body2" noWrap title={execution.parsed_answer ?? undefined}>
                        {execution.parsed_answer ?? '—'}
                      </Typography>
                    </TableCell>
                    <TableCell align="right" className="eval-nowrap eval-numeric">
                      {formatLatency(execution.latency_ms)}
                    </TableCell>
                  </TableRow>
                  <TableRow>
                    <TableCell colSpan={8} sx={{ py: 0, ...(isOpen ? {} : { borderBottom: 0 }) }}>
                      <Collapse in={isOpen} timeout="auto" unmountOnExit>
                        <ExecutionDetail id={detailId} execution={execution} />
                      </Collapse>
                    </TableCell>
                  </TableRow>
                </Fragment>
              )
            })}
          </TableBody>
        </Table>
      </TableContainer>
      <TablePagination
        component="div"
        count={executions.total}
        page={executions.total === 0 ? 0 : page}
        onPageChange={(_, value) => onPageChange(value)}
        rowsPerPage={rowsPerPage}
        onRowsPerPageChange={(event) => onRowsPerPageChange(Number(event.target.value))}
        rowsPerPageOptions={[25, 50, 100]}
      />
    </Paper>
  )
}

function ExecutionDetail({ id, execution }) {
  const messages = Array.isArray(execution.messages) ? execution.messages : []
  const hasDetails = execution.details && Object.keys(execution.details).length > 0
  return (
    <Stack id={id} spacing={2} sx={{ py: 2 }}>
      <Box>
        <h4 className="eval-label">Prompt</h4>
        {messages.length > 0 ? (
          <Stack spacing={1}>
            {messages.map((messageItem, index) => (
              <Box key={index}>
                <Typography variant="caption" component="p" sx={{ fontWeight: 600 }}>
                  {roleLabel(messageItem.role)}
                </Typography>
                <Box component="pre" className="eval-pre">{messageItem.content}</Box>
              </Box>
            ))}
          </Stack>
        ) : (
          <Box component="pre" className="eval-pre">{execution.prompt || '—'}</Box>
        )}
      </Box>
      <Box>
        <h4 className="eval-label">Raw response</h4>
        <Box component="pre" className="eval-pre">{execution.response_text || '—'}</Box>
      </Box>
      {execution.thinking_text && (
        <Box>
          <h4 className="eval-label">Thinking</h4>
          <Box component="pre" className="eval-pre">{execution.thinking_text}</Box>
        </Box>
      )}
      {execution.error_message && (
        <Alert severity="error" sx={{ overflowWrap: 'anywhere' }}>
          {execution.error_kind ? <strong>{errorKindLabel(execution.error_kind)}: </strong> : null}
          {execution.error_message}
        </Alert>
      )}
      <Box className="surface-muted" sx={{ p: 2, maxWidth: 520 }}>
        <dl className="eval-detail-list">
          <DetailRow label="Parsed answer" value={execution.parsed_answer ?? '—'} />
          <DetailRow label="Score" value={execution.score ?? '—'} />
          <DetailRow label="Latency" value={formatLatency(execution.latency_ms)} />
          <DetailRow label="Attempts" value={execution.attempts ?? 0} />
        </dl>
      </Box>
      {hasDetails && (
        <Box>
          <h4 className="eval-label">Scoring details</h4>
          <Box component="pre" className="eval-pre">{JSON.stringify(execution.details, null, 2)}</Box>
        </Box>
      )}
    </Stack>
  )
}

function roleLabel(role) {
  if (role === 'system') return 'System'
  if (role === 'assistant') return 'Assistant'
  if (role === 'user') return 'User'
  return formatValue(role)
}

function errorKindLabel(kind) {
  return {
    TRANSIENT: 'Temporary error',
    PERMANENT: 'Permanent error',
    TIMEOUT: 'Timeout',
    INTERNAL: 'Internal error',
  }[kind] ?? kind
}

function LogList({ logs, modelNameByEval }) {
  if (logs.length === 0) {
    return (
      <Box className="surface-muted" sx={{ px: 3, py: 4, textAlign: 'center' }}>
        <Typography color="text.secondary">No activity yet.</Typography>
      </Box>
    )
  }
  return (
    <Paper variant="outlined" className="eval-log-list" component="ol" sx={{ listStyle: 'none', m: 0, p: 0 }}>
      {logs.map((log) => (
        <li key={log.log_id} className="eval-log-row">
          <Typography variant="caption" className="eval-nowrap eval-numeric" title={formatDateTime(log.created_at)}>
            {formatTime(log.created_at)}
          </Typography>
          <StatusChip kind="log" value={log.level} />
          <Box sx={{ minWidth: 0, gridColumn: { xs: '1 / -1', sm: 'auto' } }}>
            <Typography variant="body2" sx={{ overflowWrap: 'anywhere' }}>{log.message}</Typography>
            <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap">
              <Typography variant="caption" sx={{ fontFamily: 'ui-monospace, Menlo, monospace' }}>
                {log.event}
              </Typography>
              {log.eval_id && modelNameByEval[log.eval_id] && (
                <Chip size="small" label={modelNameByEval[log.eval_id]} sx={{ height: 20 }} />
              )}
            </Stack>
          </Box>
        </li>
      ))}
    </Paper>
  )
}

function DetailRow({ label, value }) {
  if (value === null || value === undefined || value === '') return null
  return (
    <div className="eval-detail-row">
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  )
}

export default BatchRunPage
