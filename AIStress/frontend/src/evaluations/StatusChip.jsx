import { ToneChip } from '../Accents.jsx'
import { toneOf } from '../tones.js'
import { statusInfo } from './statusLabels.js'

// kind: "evaluation" | "execution" | "outcome" | "log"
function StatusChip({ kind, value, size = 'small', sx }) {
  const info = statusInfo(kind, value)
  return (
    <ToneChip
      size={size}
      tone={toneOf(info.color)}
      label={info.label}
      sx={{ flexShrink: 0, ...sx }}
    />
  )
}

export default StatusChip
