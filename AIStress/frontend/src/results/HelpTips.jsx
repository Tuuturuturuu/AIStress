// Two tiny buttons used next to titles and cards:
//
//   InfoTip        (i) icon with a hover/focus tooltip: what a chart shows and how to read it
//   DetailsButton  chevron that opens the side panel of a card (metric, finding, use case…)
//
// Both are real buttons, so they work with the keyboard (Tab to focus; the tooltip opens
// on focus) and on touch screens (the tooltip opens on tap).

import { IconButton, Tooltip } from '@mui/material'
import ChevronRightRounded from '@mui/icons-material/ChevronRightRounded'
import InfoOutlined from '@mui/icons-material/InfoOutlined'

export function InfoTip({ title, label = 'How to read this chart' }) {
  if (!title) return null
  return (
    <Tooltip title={title} placement="top" enterTouchDelay={0} leaveTouchDelay={6000} describeChild>
      <IconButton size="small" className="results-info-tip" aria-label={label}>
        <InfoOutlined fontSize="inherit" />
      </IconButton>
    </Tooltip>
  )
}

export function DetailsButton({ onClick, label = 'Open details' }) {
  return (
    <Tooltip title="Details">
      <IconButton size="small" className="results-details-button" aria-label={label} onClick={onClick}>
        <ChevronRightRounded fontSize="small" />
      </IconButton>
    </Tooltip>
  )
}
