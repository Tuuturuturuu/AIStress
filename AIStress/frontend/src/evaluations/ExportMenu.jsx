import { useId, useState } from 'react'
import {
  Alert,
  Button,
  CircularProgress,
  IconButton,
  ListItemText,
  Menu,
  MenuItem,
  Snackbar,
  Tooltip,
} from '@mui/material'
import FileDownloadOutlined from '@mui/icons-material/FileDownloadOutlined'
import KeyboardArrowDownRounded from '@mui/icons-material/KeyboardArrowDownRounded'
import { downloadFile } from '../api.js'
import { isStoppedBatch } from './statusLabels.js'

const FORMATS = [
  { value: 'jsonl', label: 'JSON Lines', hint: 'One JSON object per response (.jsonl)' },
  { value: 'csv', label: 'CSV', hint: 'UTF-8 table for pandas, R or Excel (.csv)' },
  { value: 'xlsx', label: 'Excel (.xlsx)', hint: 'Responses, run settings and logs' },
]

const NOT_READY = 'Available once every model has finished, failed or been cancelled.'

// "Export data" menu: downloads the raw prompts, responses and metadata of a batch.
// `compact` renders an icon button for table rows.
function ExportMenu({ batch, compact = false }) {
  const menuId = useId()
  const buttonId = useId()
  const [anchor, setAnchor] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const ready = isStoppedBatch(batch)
  const disabled = !ready || busy

  const download = async (format) => {
    setAnchor(null)
    setBusy(true)
    setError('')
    try {
      await downloadFile(
        `/api/evaluations/${batch.batch_id}/export?format=${format}`,
        `aistress_${batch.batch_id}.${format}`,
      )
    } catch (cause) {
      setError(cause.message || 'The export could not be downloaded.')
    } finally {
      setBusy(false)
    }
  }

  const open = (event) => setAnchor(event.currentTarget)
  const icon = busy
    ? <CircularProgress size={16} color="inherit" aria-label="Preparing export" />
    : <FileDownloadOutlined fontSize="small" />

  const trigger = compact ? (
    <IconButton
      id={buttonId}
      size="small"
      aria-label="Export data"
      aria-haspopup="menu"
      aria-controls={anchor ? menuId : undefined}
      aria-expanded={anchor ? 'true' : undefined}
      disabled={disabled}
      onClick={open}
    >
      {icon}
    </IconButton>
  ) : (
    <Button
      id={buttonId}
      variant="outlined"
      color="inherit"
      startIcon={icon}
      endIcon={<KeyboardArrowDownRounded />}
      aria-haspopup="menu"
      aria-controls={anchor ? menuId : undefined}
      aria-expanded={anchor ? 'true' : undefined}
      disabled={disabled}
      onClick={open}
      className="eval-nowrap"
    >
      Export data
    </Button>
  )

  return (
    <>
      <Tooltip title={ready ? (compact ? 'Export data' : '') : NOT_READY}>
        {/* A disabled button fires no events: the span keeps the tooltip working. */}
        <span style={{ display: 'inline-flex' }}>{trigger}</span>
      </Tooltip>
      <Menu
        id={menuId}
        anchorEl={anchor}
        open={Boolean(anchor)}
        onClose={() => setAnchor(null)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
        transformOrigin={{ vertical: 'top', horizontal: 'right' }}
        slotProps={{ list: { 'aria-labelledby': buttonId } }}
      >
        {FORMATS.map((format) => (
          <MenuItem key={format.value} onClick={() => download(format.value)}>
            <ListItemText primary={format.label} secondary={format.hint} />
          </MenuItem>
        ))}
      </Menu>
      <Snackbar
        open={Boolean(error)}
        autoHideDuration={8000}
        onClose={() => setError('')}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'center' }}
      >
        <Alert severity="error" onClose={() => setError('')} variant="filled">
          {error}
        </Alert>
      </Snackbar>
    </>
  )
}

export default ExportMenu
