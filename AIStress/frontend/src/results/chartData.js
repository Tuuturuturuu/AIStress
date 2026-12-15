// Plain data helpers for the small charts (no components, so React Fast Refresh keeps
// working in MiniCharts.jsx): value text for a forest-plot cell, and the rows of the
// "Table" view of each chart.

import { BANDS, formatInterval, formatValue } from './format.js'

const isNumber = (value) => typeof value === 'number' && Number.isFinite(value)

// Text and tooltip for one model's value in one row.
export function describeCell(cell, format) {
  const metric = cell?.metric
  if (cell?.validity?.level === 'invalid') return { text: 'Not scored', note: cell.validity.message, muted: true }
  if (!metric || !isNumber(metric.value)) {
    return { text: 'n/a', note: metric?.status === 'unavailable' ? 'Not available for this run.' : 'Not enough data.', muted: true }
  }
  const interval = formatInterval(metric.ci, format)
  const parts = []
  if (interval) parts.push(`95% CI ${interval}`)
  if (isNumber(metric.n)) parts.push(`n = ${metric.n}`)
  if (metric.band && BANDS[metric.band]) parts.push(`${BANDS[metric.band].label} effect`)
  if (metric.status === 'insufficient_data') parts.push('few data, indicative only')
  if (cell.validity?.level === 'caution') parts.push(cell.validity.message)
  return {
    text: formatValue(metric.value, format),
    interval,
    note: parts.join(' · '),
    muted: metric.status !== 'ok',
  }
}

// Table rows for a LineChart (used by ChartFrame's table view).
export function lineTable(x, lines, xFormat, yFormat, xTitle = 'x') {
  return {
    columns: [xTitle, ...lines.map((line) => line.name)],
    rows: x.map((value, index) => [xFormat(value), ...lines.map((line) => formatValue(line.y[index], yFormat))]),
  }
}

export function heatmapTable(series, rowFormat = String, colFormat = String, rowTitle = '') {
  return {
    columns: [rowTitle || '', ...series.cols.map(colFormat)],
    rows: series.rows.map((rowValue, rowIndex) => [
      rowFormat(rowValue),
      ...series.cols.map((_, colIndex) => {
        const cell = series.cells[rowIndex]?.[colIndex]
        return isNumber(cell?.value) ? `${formatValue(cell.value, 'percent')} (n = ${cell.n})` : '—'
      }),
    ]),
  }
}
