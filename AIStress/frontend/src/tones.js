// Muted status tones shared by chips, dots and progress bars (see accents.css).
// Pages describe a status with an MUI-style color name; this maps it to a tone class.

const TONE_BY_COLOR = {
  default: 'neutral',
  info: 'info',
  success: 'success',
  warning: 'warning',
  error: 'danger',
}

export function toneOf(color) {
  return TONE_BY_COLOR[color] ?? 'neutral'
}

// Badge tones for things that are not statuses.
export const REASONING_TONE = 'violet'
export const QUANTIZATION_TONE = 'teal'
export const MODE_TONES = { quick: 'info', full: 'violet' }

const REASONING_TAGS = ['reasoning', 'thinking']

export function isReasoningTag(tag) {
  return REASONING_TAGS.includes(String(tag).toLowerCase())
}
