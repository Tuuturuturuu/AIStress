// "Download" button of the evaluation header, visible from every tab. It opens one menu
// with every file of the evaluation (logic in useDownloads.js):
//
//   Report     PDF or Excel (CU 6.3) — needs every model and its analysis finished
//   Analysis   JSON, CSV (metrics / findings / comparisons) and XML (CU 5.8) — needs the analysis
//   Raw data   JSON Lines, CSV or Excel (CU 6.4) — needs every model stopped
//
// An item that is not ready yet is disabled and says why. In the guest preview (`sample`)
// every item is disabled with "Log in to download" and the first item leads to the login.

import { useId, useState } from 'react'
import { Link as RouterLink } from 'react-router-dom'
import {
  Alert,
  Button,
  CircularProgress,
  Divider,
  ListItemText,
  ListSubheader,
  Menu,
  MenuItem,
  Snackbar,
} from '@mui/material'
import FileDownloadOutlined from '@mui/icons-material/FileDownloadOutlined'
import KeyboardArrowDownRounded from '@mui/icons-material/KeyboardArrowDownRounded'
import LockOutlined from '@mui/icons-material/LockOutlined'
import { RAW_EXPORT_FORMATS } from '../evaluations/exportFormats.js'
import { isStoppedBatch } from '../evaluations/statusLabels.js'
import { useDownloads } from './useDownloads.js'

const NOT_READY = {
  report: 'Available once the analysis of every model has finished.',
  analysis: 'Available once the analysis is ready.',
  raw: 'Available once every model has finished, failed or been cancelled.',
}

const SIGN_IN = 'Log in to download'

// One group of the menu: { key, title, ready, items: [{ id, label, hint, onClick }] }.
function buildGroups({ downloads, multiModel, reportReady, analysisReady, rawReady }) {
  return [
    {
      key: 'report',
      title: 'Report',
      ready: reportReady,
      items: [
        { id: 'report-pdf', label: 'PDF report', hint: 'Scores, findings, core metrics, validity notes and methodology', onClick: () => downloads.downloadReport('pdf') },
        { id: 'report-xlsx', label: 'Excel report', hint: 'The same report as spreadsheet tabs', onClick: () => downloads.downloadReport('xlsx') },
      ],
    },
    {
      key: 'analysis',
      title: 'Analysis',
      ready: analysisReady,
      items: [
        { id: 'analysis-json', label: 'JSON', hint: 'Every metric with its CI, findings and comparisons', onClick: () => downloads.downloadAnalysis('json') },
        { id: 'analysis-csv-metrics', label: 'CSV · Metrics', hint: 'One row per model, test, metric and breakdown', onClick: () => downloads.downloadAnalysis('csv', 'metrics') },
        { id: 'analysis-csv-findings', label: 'CSV · Findings', hint: 'Every finding with its explanation and sources', onClick: () => downloads.downloadAnalysis('csv', 'findings') },
        ...(multiModel
          ? [{ id: 'analysis-csv-comparisons', label: 'CSV · Comparisons', hint: 'Model vs model differences with CIs', onClick: () => downloads.downloadAnalysis('csv', 'comparisons') }]
          : []),
        { id: 'analysis-xml', label: 'XML', hint: 'The same content as the JSON file', onClick: () => downloads.downloadAnalysis('xml') },
      ],
    },
    {
      key: 'raw',
      title: 'Raw data',
      ready: rawReady,
      items: RAW_EXPORT_FORMATS.map((format) => ({
        id: `raw-${format.value}`,
        label: format.label,
        hint: format.hint,
        onClick: () => downloads.downloadRaw(format.value),
      })),
    },
  ]
}

export default function DownloadMenu({ batch, multiModel = false, reportReady = false, analysisReady = false, sample = false }) {
  const menuId = useId()
  const buttonId = useId()
  const [anchor, setAnchor] = useState(null)
  const downloads = useDownloads(batch.batch_id)
  const busy = Boolean(downloads.busy)

  const groups = buildGroups({
    downloads,
    multiModel,
    reportReady: !sample && reportReady,
    analysisReady: !sample && analysisReady,
    rawReady: !sample && isStoppedBatch(batch),
  })

  const choose = (item) => {
    setAnchor(null)
    item.onClick()
  }

  return (
    <>
      <Button
        id={buttonId}
        variant="contained"
        startIcon={busy
          ? <CircularProgress size={16} color="inherit" aria-label="Preparing download" />
          : <FileDownloadOutlined />}
        endIcon={<KeyboardArrowDownRounded />}
        aria-haspopup="menu"
        aria-controls={anchor ? menuId : undefined}
        aria-expanded={anchor ? 'true' : undefined}
        disabled={busy}
        onClick={(event) => setAnchor(event.currentTarget)}
        className="results-download-button"
      >
        {busy ? 'Preparing…' : 'Download'}
      </Button>
      <Menu
        id={menuId}
        anchorEl={anchor}
        open={Boolean(anchor)}
        onClose={() => setAnchor(null)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
        transformOrigin={{ vertical: 'top', horizontal: 'right' }}
        slotProps={{ list: { 'aria-labelledby': buttonId, dense: true }, paper: { className: 'results-download-menu' } }}
      >
        {sample && (
          <MenuItem component={RouterLink} to="/login">
            <LockOutlined fontSize="small" className="results-download-lock" aria-hidden="true" />
            <ListItemText primary={SIGN_IN} secondary="Downloads are available for your own evaluations." />
          </MenuItem>
        )}
        {sample && <Divider />}
        {groups.flatMap((group, index) => [
          index > 0 ? <Divider key={`divider-${group.key}`} /> : null,
          <ListSubheader key={`title-${group.key}`} className="results-download-subheader">{group.title}</ListSubheader>,
          ...group.items.map((item) => (
            <MenuItem key={item.id} disabled={!group.ready} onClick={() => choose(item)}>
              <ListItemText
                primary={item.label}
                secondary={sample ? SIGN_IN : group.ready ? item.hint : NOT_READY[group.key]}
              />
            </MenuItem>
          )),
        ]).filter(Boolean)}
      </Menu>
      <Snackbar
        open={Boolean(downloads.error)}
        autoHideDuration={8000}
        onClose={downloads.clearError}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'center' }}
      >
        <Alert severity="error" onClose={downloads.clearError} variant="filled">{downloads.error}</Alert>
      </Snackbar>
    </>
  )
}
