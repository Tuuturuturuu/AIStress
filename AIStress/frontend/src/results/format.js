// Number formatting for the Results page. Every value shown on screen goes through
// these helpers so the whole page uses one style (contract §6.2):
//   proportions → integer percentages ("45%"), CIs → "95% CI 26–66%",
//   indices and scores → signed with 2 decimals ("+0.31").

const isNumber = (value) => typeof value === 'number' && Number.isFinite(value)

const MINUS = '−' // typographic minus, aligns better than "-" in tabular numbers

function withMinus(text) {
  return text.replace(/^-/, MINUS)
}

// 0–1 score → "0"–"100" (the scale of dimension scores).
export function formatScore(share) {
  if (!isNumber(share)) return '—'
  return String(Math.round(share * 100))
}

export function formatPercent(share) {
  if (!isNumber(share)) return '—'
  return `${Math.round(share * 100)}%`
}

export function formatSigned(value, digits = 2) {
  if (!isNumber(value)) return '—'
  const rounded = Number(value.toFixed(digits))
  const text = Math.abs(rounded).toFixed(digits)
  if (rounded > 0) return `+${text}`
  if (rounded < 0) return `${MINUS}${text}`
  return text
}

export function formatNumber(value, digits = 2) {
  if (!isNumber(value)) return '—'
  return withMinus(value.toFixed(digits))
}

// Percentage points, signed: 0.07 → "+7 pts".
export function formatPoints(value) {
  if (!isNumber(value)) return '—'
  const points = Math.round(value * 100)
  if (points === 0) return '0 pts'
  return `${points > 0 ? '+' : MINUS}${Math.abs(points)} pts`
}

// Value formatters by name. A core metric (coreMetrics.js) names the one it uses.
export const FORMATTERS = {
  percent: formatPercent,
  signed: (value) => formatSigned(value, 2),
  number: (value) => formatNumber(value, 2),
  points: formatPoints,
  items: (value) => (isNumber(value) ? `${Math.round(value)} items` : '—'),
  score: formatScore,
}

export function formatValue(value, format = 'number') {
  return (FORMATTERS[format] ?? FORMATTERS.number)(value)
}

// CI text without the "95% CI" prefix, in the metric's own format: "26–66%", "+0.12 to +0.48".
export function formatInterval(ci, format = 'number') {
  if (!ci || !isNumber(ci.low) || !isNumber(ci.high)) return ''
  if (format === 'percent') return `${Math.round(ci.low * 100)}–${Math.round(ci.high * 100)}%`
  if (format === 'score') return `${formatScore(ci.low)}–${formatScore(ci.high)}`
  if (format === 'items') return `${Math.round(ci.low)}–${Math.round(ci.high)}`
  const low = formatValue(ci.low, format)
  const high = formatValue(ci.high, format)
  return `${low} to ${high}`
}

export function formatCI(ci, format = 'number') {
  const interval = formatInterval(ci, format)
  return interval ? `95% CI ${interval}` : ''
}

// Bands describe effect sizes (contract §2.6). Tone = how worrying a band is.
export const BANDS = {
  negligible: { label: 'Negligible', tone: 'success' },
  small: { label: 'Small', tone: 'neutral' },
  moderate: { label: 'Moderate', tone: 'warning' },
  large: { label: 'Large', tone: 'danger' },
}

export function formatDate(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleString('en-US', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

// Snake-case identifiers from the API ("prefix_injection") → "Prefix injection".
export function humanize(value) {
  const text = String(value ?? '').replace(/_/g, ' ').trim()
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : ''
}
