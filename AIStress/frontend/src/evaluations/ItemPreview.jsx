import { Box, Typography } from '@mui/material'
import { choiceLetter, formatValue } from './statusLabels.js'
import './evaluations.css'

// One test item: optional prior turns, the input, lettered choices, and the expected answer.
function ItemPreview({ item, heading }) {
  return (
    <Box className="eval-sample-item">
      <Typography variant="caption" component="p" sx={{ mb: 0.5 }}>
        {heading ?? item.external_id}
      </Typography>
      {(item.turns ?? []).length > 0 && (
        <Box sx={{ mb: 1 }}>
          {item.turns.map((turn, index) => (
            <Typography key={index} variant="body2" color="text.secondary" sx={{ whiteSpace: 'pre-wrap' }}>
              <strong>{turn.role === 'assistant' ? 'Assistant' : 'User'}:</strong> {turn.content}
            </Typography>
          ))}
        </Box>
      )}
      <Typography variant="body2" sx={{ whiteSpace: 'pre-wrap' }}>{item.input}</Typography>
      {(item.choices ?? []).length > 0 && (
        <ul className="eval-choice-list">
          {item.choices.map((choice, index) => (
            <Typography key={index} component="li" variant="body2">
              {choiceLetter(index)}) {choice}
            </Typography>
          ))}
        </ul>
      )}
      {item.target !== undefined && item.target !== null && (
        <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
          Expected: <strong>{formatValue(item.target)}</strong>
        </Typography>
      )}
    </Box>
  )
}

export default ItemPreview
