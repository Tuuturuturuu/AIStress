// What the page shows while there is no analysis to draw (see useBatchAnalysis.js):
//   pending  → "Analyzing…" with a spinner (the hook polls every few seconds)
//   missing  → the batch is older than the analysis feature: "Analyze now"
//   error    → the analysis failed: its message and "Recompute"
//   failed   → the request failed (network, server): "Retry"

import { Alert, Button, CircularProgress, Paper, Stack, Typography } from '@mui/material'
import AutoGraphOutlined from '@mui/icons-material/AutoGraphOutlined'

export default function AnalysisStates({ phase, error, recomputing, onRecompute, onRetry }) {
  if (phase === 'loading') {
    return (
      <Paper variant="outlined" className="results-state" role="status">
        <CircularProgress size={22} aria-hidden="true" />
        <Typography variant="body2">Loading the analysis…</Typography>
      </Paper>
    )
  }

  if (phase === 'pending') {
    return (
      <Paper variant="outlined" className="results-state" role="status" aria-live="polite">
        <CircularProgress size={22} aria-hidden="true" />
        <div>
          <Typography variant="subtitle1" component="h2" className="results-state-title">Analyzing this evaluation…</Typography>
          <Typography variant="body2" color="text.secondary">
            Scores, findings and charts are being computed. This usually takes a few seconds; the page updates by itself.
          </Typography>
        </div>
      </Paper>
    )
  }

  if (phase === 'missing') {
    return (
      <Paper variant="outlined" className="results-state">
        <AutoGraphOutlined className="results-state-icon" aria-hidden="true" />
        <Stack spacing={1.5} sx={{ alignItems: 'flex-start' }}>
          <div>
            <Typography variant="subtitle1" component="h2" className="results-state-title">This evaluation has not been analyzed yet</Typography>
            <Typography variant="body2" color="text.secondary">
              It finished before results analysis was available. Analyzing it takes a few seconds and does not change its responses.
            </Typography>
          </div>
          <Button
            variant="contained"
            onClick={onRecompute}
            disabled={recomputing}
            startIcon={recomputing ? <CircularProgress size={16} color="inherit" aria-hidden="true" /> : null}
          >
            {recomputing ? 'Analyzing…' : 'Analyze now'}
          </Button>
        </Stack>
      </Paper>
    )
  }

  if (phase === 'error') {
    return (
      <Alert
        severity="error"
        action={(
          <Button color="inherit" size="small" onClick={onRecompute} disabled={recomputing}>
            {recomputing ? 'Recomputing…' : 'Recompute'}
          </Button>
        )}
      >
        <strong>The analysis of this evaluation failed.</strong>
        {error ? ` ${error}` : ''}
      </Alert>
    )
  }

  if (phase === 'failed') {
    return (
      <Alert severity="error" action={<Button color="inherit" size="small" onClick={onRetry}>Retry</Button>}>
        {error || 'The analysis could not be loaded.'}
      </Alert>
    )
  }

  return null
}
