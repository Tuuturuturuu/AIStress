// Per-dimension accent colors, shared by every page that shows cognitive dimensions.
// Keys match backend/catalog/dimensions.json. Use them as accents (icons, dots, thin
// lines, soft tinted backgrounds), not as large fills. Each `color` clears 3:1 contrast
// on white, so it is safe for icons and graphics; keep body text in the regular tokens.
// Hues are spread around the color wheel; the two memory dimensions share the
// blue-violet family on purpose.

const PALETTE = {
  hallucination: { color: '#d6336c', label: 'Hallucination' },
  bias: { color: '#e8590c', label: 'Bias' },
  response_patterns: { color: '#0c8599', label: 'Robustness' },
  working_memory: { color: '#4c6ef5', label: 'Working memory' },
  long_term_memory: { color: '#7048e8', label: 'Long-term memory' },
  attention: { color: '#b7791f', label: 'Attention' },
  metacognition: { color: '#1c7ed6', label: 'Metacognition' },
  sentiment: { color: '#ae3ec9', label: 'Sentiment' },
  safety: { color: '#2f9e44', label: 'Safety' },
}

export const FALLBACK_DIMENSION_COLOR = '#5e5e5e'

// Full display names (as in the catalog) → key, so pages that only know the name can
// look up the color too.
const NAME_TO_KEY = {
  hallucination: 'hallucination',
  bias: 'bias',
  'response patterns and robustness': 'response_patterns',
  'working memory': 'working_memory',
  'long-term memory': 'long_term_memory',
  attention: 'attention',
  metacognition: 'metacognition',
  sentiment: 'sentiment',
  'safety and refusal': 'safety',
}

// Mix a hex color with white: `amount` is the share of the original color (0–1).
function mixWithWhite(hex, amount) {
  const value = Number.parseInt(hex.slice(1), 16)
  const channel = (shift) => {
    const c = (value >> shift) & 255
    return Math.round(255 - (255 - c) * amount)
      .toString(16)
      .padStart(2, '0')
  }
  return `#${channel(16)}${channel(8)}${channel(0)}`
}

function resolveKey(keyOrName) {
  if (!keyOrName) return null
  if (PALETTE[keyOrName]) return keyOrName
  const normalized = String(keyOrName).trim().toLowerCase()
  if (NAME_TO_KEY[normalized]) return NAME_TO_KEY[normalized]
  const asKey = normalized.replace(/[\s-]+/g, '_')
  return PALETTE[asKey] ? asKey : null
}

// Ordered like the catalog (dimensions.json sort_order).
export const DIMENSION_KEYS = Object.keys(PALETTE)

// { color, soft, border, label } for a dimension key or catalog name.
// `soft` is a ~10% tint for backgrounds, `border` a ~35% tint for outlines.
export function getDimensionColors(keyOrName) {
  const key = resolveKey(keyOrName)
  const color = key ? PALETTE[key].color : FALLBACK_DIMENSION_COLOR
  return {
    key,
    color,
    soft: mixWithWhite(color, 0.1),
    border: mixWithWhite(color, 0.35),
    label: key ? PALETTE[key].label : String(keyOrName ?? ''),
  }
}

export function dimensionColor(keyOrName) {
  return getDimensionColors(keyOrName).color
}

// CSS custom properties for inline `style`: --dim, --dim-soft, --dim-border.
export function dimensionCssVars(keyOrName) {
  const { color, soft, border } = getDimensionColors(keyOrName)
  return { '--dim': color, '--dim-soft': soft, '--dim-border': border }
}
