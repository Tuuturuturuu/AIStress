// Downloads of a batch:
//   - Analysis (CU 5.8): JSON, CSV (one table per file) and XML. They contain every
//     metric, including the "additional data" that the page does not show.
//   - Raw data (CU 6.4): prompts and responses, the existing ExportMenu.
//   - Report (PDF/Excel): milestone 6, shown disabled as "Coming soon".

import { useState } from 'react'
import {
  Alert,
  Button,
  CircularProgress,
  ListItemText,
  Menu,
  MenuItem,
  Paper,
  Snackbar,
  Tooltip,
  Typography,
} from '@mui/material'
import FileDownloadOutlined from '@mui/icons-material/FileDownloadOutlined'
import KeyboardArrowDownRounded from '@mui/icons-material/KeyboardArrowDownRounded'
import { downloadFile } from '../api.js'
import ExportMenu from '../evaluations/ExportMenu.jsx'
import { analysisExportPath } from './analysisApi.js'

const CSV_TABLES = [
  { value: 'metrics', label: 'Metrics', hint: 'One row per model, test, metric and breakdown' },
  { value: 'findings', label: 'Findings', hint: 'Every finding with its explanation and sources' },
  { value: 'comparisons', label: 'Comparisons', hint: 'Model vs model differences with CIs', multiOnly: true },
]

export default function ExportPanel({ batch, multiModel }) {
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [csvAnchor, setCsvAnchor] = useState(null)
  const batchId = batch.batch_id

  const download = async (format, table) => {
    setCsvAnchor(null)
    setBusy(format)
    setError('')
    try {
      const ext = format
      const name = `aistress-${batchId.slice(0, 8)}-${format === 'csv' ? table : 'analysis'}.${ext}`
      await downloadFile(analysisExportPath(batchId, format, table), name)
    } catch (cause) {
      setError(cause.message || 'The export could not be downloaded.')
    } finally {
      setBusy('')
    }
  }

  const icon = (format) => (busy === format
    ? <CircularProgress size={16} color="inherit" aria-label="Preparing download" />
    : <FileDownloadOutlined fontSize="small" />)

  return (
    <Paper variant="outlined" component="section" className="results-export" aria-labelledby="results-export-title">
      <Typography variant="h6" component="h2" id="results-export-title" className="results-card-title">
        Download
      </Typography>
      <div className="results-export-grid">
        <div className="results-export-block">
          <p className="results-export-title">Analysis</p>
          <p className="results-export-text">
            All metrics with confidence intervals, findings and comparisons, including additional data not shown on this page.
          </p>
          <div className="results-export-actions">
            <Button variant="outlined" color="inherit" size="small" startIcon={icon('json')} disabled={Boolean(busy)} onClick={() => download('json')}>
              JSON
            </Button>
            <Button
              variant="outlined"
              color="inherit"
              size="small"
              startIcon={icon('csv')}
              endIcon={<KeyboardArrowDownRounded />}
              disabled={Boolean(busy)}
              aria-haspopup="menu"
              aria-expanded={csvAnchor ? 'true' : undefined}
              onClick={(event) => setCsvAnchor(event.currentTarget)}
            >
              CSV
            </Button>
            <Button variant="outlined" color="inherit" size="small" startIcon={icon('xml')} disabled={Boolean(busy)} onClick={() => download('xml')}>
              XML
            </Button>
          </div>
          <Menu anchorEl={csvAnchor} open={Boolean(csvAnchor)} onClose={() => setCsvAnchor(null)}>
            {CSV_TABLES.filter((table) => multiModel || !table.multiOnly).map((table) => (
              <MenuItem key={table.value} onClick={() => download('csv', table.value)}>
                <ListItemText primary={table.label} secondary={table.hint} />
              </MenuItem>
            ))}
          </Menu>
        </div>

        <div className="results-export-block">
          <p className="results-export-title">Raw data</p>
          <p className="results-export-text">Every prompt, response and score of the run, as JSON Lines, CSV or Excel.</p>
          <div className="results-export-actions">
            <ExportMenu batch={batch} />
          </div>
        </div>

        <div className="results-export-block">
          <p className="results-export-title">Report</p>
          <p className="results-export-text">One document with the full analysis, ready to share or archive.</p>
          <div className="results-export-actions">
            <Tooltip title="Coming soon">
              <span>
                <Button variant="contained" size="small" startIcon={<FileDownloadOutlined />} disabled>
                  Download report (PDF)
                </Button>
              </span>
            </Tooltip>
            <span className="results-report-soon">Coming soon</span>
          </div>
        </div>
      </div>
      <Snackbar
        open={Boolean(error)}
        autoHideDuration={8000}
        onClose={() => setError('')}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'center' }}
      >
        <Alert severity="error" onClose={() => setError('')} variant="filled">{error}</Alert>
      </Snackbar>
    </Paper>
  )
}
