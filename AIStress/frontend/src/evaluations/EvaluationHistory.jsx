import { useCallback, useEffect, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  LinearProgress,
  Link,
  Paper,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Tooltip,
  Typography,
} from '@mui/material'
import HistoryRounded from '@mui/icons-material/HistoryRounded'
import { Link as RouterLink } from 'react-router-dom'
import { request } from '../api.js'
import ConfirmDialog from './ConfirmDialog.jsx'
import ExportMenu from './ExportMenu.jsx'
import { notifyEvaluationsChanged } from './evaluationEvents.js'
import StatusChip from './StatusChip.jsx'
import WorkerOfflineAlert from './WorkerOfflineAlert.jsx'
import {
  formatDateTime,
  formatElapsed,
  hasViewableResults,
  isActiveStatus,
  liveDuration,
  modeLabels,
  progressClass,
  progressPercent,
  progressText,
  statusInfo,
  useNow,
} from './statusLabels.js'
import { usePolling } from './usePolling.js'
import { useWorkerHealth } from './useWorkerHealth.js'
import { MODE_TONES } from '../tones.js'
import './evaluations.css'

const HISTORY_POLL_MS = 5000

function EvaluationHistory({ onStartEvaluation }) {
  const [batches, setBatches] = useState([])
  const [receivedAt, setReceivedAt] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [pendingAction, setPendingAction] = useState(null)
  const [actionBusy, setActionBusy] = useState(false)
  const [actionError, setActionError] = useState('')

  const loadBatches = useCallback(async () => {
    try {
      const result = await request('/api/evaluations')
      setBatches(Array.isArray(result) ? result : [])
      setReceivedAt(Date.now())
      setError('')
    } catch (cause) {
      setError(cause.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    const timeoutId = window.setTimeout(loadBatches, 0)
    return () => window.clearTimeout(timeoutId)
  }, [loadBatches])

  const anyActive = batches.some((batch) => isActiveStatus(batch.status))
  usePolling(loadBatches, { enabled: anyActive, intervalMs: HISTORY_POLL_MS })
  const workerAlive = useWorkerHealth({ enabled: anyActive, intervalMs: HISTORY_POLL_MS })
  const anyRunning = batches.some((batch) => (batch.models ?? []).some(
    (model) => model.status === 'EN_EJECUCION',
  ))
  // Running durations tick every second between polls.
  const now = useNow(anyRunning)

  const runAction = async () => {
    if (!pendingAction) return
    const { type, batch } = pendingAction
    setActionBusy(true)
    setActionError('')
    try {
      if (type === 'cancel') {
        await request(`/api/evaluations/${batch.batch_id}/cancel`, { method: 'POST' })
        notifyEvaluationsChanged()
        setMessage('The evaluation is being stopped.')
      } else {
        await request(`/api/evaluations/${batch.batch_id}`, { method: 'DELETE' })
        setMessage('Evaluation deleted.')
      }
      setPendingAction(null)
      await loadBatches()
    } catch (cause) {
      setActionError(cause.message)
    } finally {
      setActionBusy(false)
    }
  }

  if (loading) {
    return (
      <Box sx={{ py: 4 }}>
        <CircularProgress size={28} aria-label="Loading evaluation history" />
      </Box>
    )
  }

  return (
    <Stack spacing={2}>
      {error && <Alert severity="error">{error}</Alert>}
      {message && <Alert severity="success" onClose={() => setMessage('')}>{message}</Alert>}
      {anyActive && workerAlive === false && (
        <WorkerOfflineAlert message="The evaluation worker is offline. Queued and running evaluations will continue when it starts." />
      )}

      {batches.length === 0 && !error ? (
        <Paper variant="outlined" className="eval-empty">
          <Stack spacing={2} alignItems="center">
            <HistoryRounded sx={{ fontSize: 40, color: 'text.secondary' }} aria-hidden="true" />
            <Typography variant="h5" component="h2">No evaluations yet</Typography>
            <Typography variant="body2" color="text.secondary">
              Evaluations you start will appear here with their progress and results.
            </Typography>
            {onStartEvaluation && (
              <Button variant="contained" onClick={onStartEvaluation}>New evaluation</Button>
            )}
          </Stack>
        </Paper>
      ) : batches.length > 0 && (
        <TableContainer component={Paper} variant="outlined">
          <Table aria-label="Evaluation history">
            <TableHead>
              <TableRow>
                <TableCell>Evaluation</TableCell>
                <TableCell>Models</TableCell>
                <TableCell align="right">Tests</TableCell>
                <TableCell>Mode</TableCell>
                <TableCell>Status</TableCell>
                <TableCell sx={{ minWidth: 160 }}>Progress</TableCell>
                <TableCell align="right">Duration</TableCell>
                <TableCell align="right">Actions</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {batches.map((batch) => {
                const active = isActiveStatus(batch.status)
                const tests = batch.tests ?? []
                const batchSeconds = liveDuration(batch.duration_seconds, active, receivedAt, now)
                return (
                  <TableRow key={batch.batch_id} hover>
                    <TableCell>
                      <Link
                        component={RouterLink}
                        to={`/evaluations/${batch.batch_id}`}
                        fontWeight={600}
                        underline="hover"
                        color="inherit"
                      >
                        {batch.name || 'Untitled evaluation'}
                      </Link>
                      <Typography variant="caption" component="p" className="eval-nowrap">
                        {formatDateTime(batch.created_at)}
                      </Typography>
                    </TableCell>
                    <TableCell>
                      <Stack spacing={0.5} alignItems="flex-start">
                        {(batch.models ?? []).map((model) => {
                          const running = model.status === 'EN_EJECUCION'
                          const seconds = liveDuration(model.duration_seconds, running, receivedAt, now)
                          return (
                            <div key={model.eval_id} className="eval-model-duration">
                              <Chip size="small" label={model.model_name} />
                              <Typography
                                variant="caption"
                                className="eval-nowrap eval-numeric"
                                title={`${statusInfo('evaluation', model.status).label} · time spent on this model`}
                              >
                                {formatElapsed(seconds)}
                                {running && seconds !== null ? ' (running)' : ''}
                              </Typography>
                            </div>
                          )
                        })}
                      </Stack>
                    </TableCell>
                    <TableCell align="right">
                      <Tooltip title={tests.map((test) => test.key).join(', ') || 'No tests'}>
                        <span className="eval-numeric">{tests.length}</span>
                      </Tooltip>
                    </TableCell>
                    <TableCell>
                      <span className={`tone-badge tone-${MODE_TONES[batch.mode] ?? 'neutral'}`}>
                        {modeLabels[batch.mode] ?? batch.mode}
                      </span>
                    </TableCell>
                    <TableCell><StatusChip kind="evaluation" value={batch.status} /></TableCell>
                    <TableCell>
                      <LinearProgress
                        variant="determinate"
                        value={progressPercent(batch.progress)}
                        aria-label={`Progress of ${batch.name || 'evaluation'}`}
                        className={progressClass(batch.status)}
                        sx={{ height: 6, borderRadius: 3, mb: 0.5 }}
                      />
                      <Typography variant="caption" className="eval-nowrap">
                        {progressText(batch.progress)}
                      </Typography>
                    </TableCell>
                    <TableCell align="right">
                      <Typography
                        variant="body2"
                        className="eval-nowrap eval-numeric"
                        title="Total time from the first model's start to the last model's finish"
                      >
                        {formatElapsed(batchSeconds)}
                      </Typography>
                      {(batch.models ?? []).length > 1 && batchSeconds !== null && (
                        <Typography variant="caption" component="p" className="eval-nowrap">
                          {active ? 'Total so far' : 'Total'}
                        </Typography>
                      )}
                    </TableCell>
                    <TableCell align="right">
                      <Stack direction="row" spacing={1} justifyContent="flex-end" alignItems="center">
                        {hasViewableResults(batch) && (
                          <Button
                            size="small"
                            variant="contained"
                            className="eval-nowrap"
                            component={RouterLink}
                            to={`/results/${batch.batch_id}`}
                          >
                            View results
                          </Button>
                        )}
                        <Button
                          size="small"
                          variant="outlined"
                          color="inherit"
                          component={RouterLink}
                          to={`/evaluations/${batch.batch_id}`}
                        >
                          Open
                        </Button>
                        <ExportMenu batch={batch} compact />
                        {active ? (
                          <Button
                            size="small"
                            variant="outlined"
                            color="warning"
                            onClick={() => {
                              setActionError('')
                              setPendingAction({ type: 'cancel', batch })
                            }}
                          >
                            Cancel
                          </Button>
                        ) : (
                          <Button
                            size="small"
                            variant="outlined"
                            color="error"
                            onClick={() => {
                              setActionError('')
                              setPendingAction({ type: 'delete', batch })
                            }}
                          >
                            Delete
                          </Button>
                        )}
                      </Stack>
                    </TableCell>
                  </TableRow>
                )
              })}
            </TableBody>
          </Table>
        </TableContainer>
      )}

      <ConfirmDialog
        open={Boolean(pendingAction)}
        title={pendingAction?.type === 'cancel' ? 'Stop this evaluation?' : 'Delete this evaluation?'}
        description={pendingAction?.type === 'cancel'
          ? 'Queued items will be skipped. A model that is answering right now finishes its current item first. Results collected so far are kept.'
          : 'The evaluation and its results will be removed from your history.'}
        confirmLabel={pendingAction?.type === 'cancel' ? 'Stop evaluation' : 'Delete'}
        confirmColor={pendingAction?.type === 'cancel' ? 'warning' : 'error'}
        busy={actionBusy}
        error={actionError}
        onConfirm={runAction}
        onClose={() => setPendingAction(null)}
      />
    </Stack>
  )
}

export default EvaluationHistory
