import { Chip } from '@mui/material'
import { dimensionCssVars } from './dimensionColors.js'

// Small colored dot for a cognitive dimension (by catalog key or name). Decorative only:
// the dimension name always sits next to it.
export function DimensionDot({ dimension, className = '' }) {
  return (
    <span
      className={`dim-dot ${className}`.trim()}
      style={dimensionCssVars(dimension)}
      aria-hidden="true"
    />
  )
}

// MUI Chip in one of the muted tones from accents.css (soft tint, colored text). Same
// size as a regular small chip, so swapping one in never shifts a layout.
export function ToneChip({ tone = 'neutral', className = '', ...props }) {
  return (
    <Chip
      size="small"
      {...props}
      className={`tone-chip tone-${tone} ${className}`.trim()}
    />
  )
}
