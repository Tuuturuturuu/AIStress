// Cognitive profile: a radar (spider) chart of the 0–100 dimension scores, one polygon
// per model. It shows the *shape* of each model's profile; the exact numbers and their
// confidence intervals are in "Score by dimension" next to it. With `onSelectDimension`,
// each dimension label is a button that opens that dimension in the Dimensions tab.

import { Tooltip } from '@mui/material'
import { getDimensionColors } from '../dimensionColors.js'
import { ChartTip } from './MiniCharts.jsx'
import { formatScore } from './format.js'

const SIZE = 340
const CENTER = SIZE / 2
const RADIUS = 112
const RINGS = [0.25, 0.5, 0.75, 1]

const isNumber = (value) => typeof value === 'number' && Number.isFinite(value)

// Point at `share` (0–1) of the radius on axis `index` of `count` (first axis at 12 o'clock).
function point(index, count, share) {
  const angle = (Math.PI * 2 * index) / count - Math.PI / 2
  return [CENTER + Math.cos(angle) * RADIUS * share, CENTER + Math.sin(angle) * RADIUS * share]
}

// Enter or Space on a focused SVG label acts like a click.
const onKeyActivate = (action) => (event) => {
  if (event.key === 'Enter' || event.key === ' ') {
    event.preventDefault()
    action()
  }
}

export default function ProfileRadar({ dimensions, models, onSelectDimension }) {
  const count = dimensions.length
  if (count < 3) {
    return (
      <p className="results-empty-note">
        The profile chart needs at least three dimensions. This evaluation covers {count}.
      </p>
    )
  }

  const label = `Cognitive profile. ${dimensions
    .map((dimension) => `${dimension.name}: ${dimension.values.map((value, index) => `${models[index].name} ${formatScore(value)}`).join(', ')}`)
    .join('; ')}.`

  return (
    <svg className="rc-svg rc-radar" viewBox={`0 0 ${SIZE} ${SIZE}`} role="img" aria-label={label}>
      {/* Rings at 25, 50, 75 and 100 */}
      {RINGS.map((ring) => (
        <polygon
          key={ring}
          className="rc-radar-ring"
          points={dimensions.map((_, index) => point(index, count, ring).join(',')).join(' ')}
        />
      ))}
      {RINGS.map((ring) => (
        <text key={`t-${ring}`} className="rc-axis-text" x={CENTER + 3} y={CENTER - RADIUS * ring - 2}>
          {Math.round(ring * 100)}
        </text>
      ))}
      {/* One spoke per dimension, labeled with its accent dot */}
      {dimensions.map((dimension, index) => {
        const [x, y] = point(index, count, 1)
        const [lx, ly] = point(index, count, 1.2)
        const colors = getDimensionColors(dimension.key ?? dimension.name)
        const anchor = Math.abs(lx - CENTER) < 8 ? 'middle' : lx > CENTER ? 'start' : 'end'
        return (
          <g key={dimension.key ?? dimension.name}>
            <line className="rc-radar-spoke" x1={CENTER} y1={CENTER} x2={x} y2={y} />
            <circle cx={x} cy={y} r="3.5" fill={colors.color} />
            {onSelectDimension ? (
              <text
                className="rc-radar-label is-link"
                x={lx}
                y={ly}
                dy="0.32em"
                textAnchor={anchor}
                role="button"
                tabIndex={0}
                aria-label={`${dimension.name}: open its metrics`}
                onClick={() => onSelectDimension(dimension.key ?? dimension.name)}
                onKeyDown={onKeyActivate(() => onSelectDimension(dimension.key ?? dimension.name))}
              >
                {colors.key ? colors.label : dimension.name}
              </text>
            ) : (
              <text className="rc-radar-label" x={lx} y={ly} dy="0.32em" textAnchor={anchor}>
                {colors.key ? colors.label : dimension.name}
              </text>
            )}
          </g>
        )
      })}
      {/* One polygon per model; a dimension without a score sits at the center */}
      {models.map((model, modelIndex) => (
        <polygon
          key={model.id}
          points={dimensions
            .map((dimension, index) => point(index, count, isNumber(dimension.values[modelIndex]) ? dimension.values[modelIndex] : 0).join(','))
            .join(' ')}
          fill={model.color}
          fillOpacity="0.1"
          stroke={model.color}
          strokeWidth="2"
          strokeLinejoin="round"
        />
      ))}
      {models.map((model, modelIndex) => dimensions.map((dimension, index) => {
        const value = dimension.values[modelIndex]
        const [x, y] = point(index, count, isNumber(value) ? value : 0)
        return (
          <Tooltip
            key={`${model.id}-${dimension.key ?? dimension.name}`}
            placement="top"
            title={(
              <ChartTip
                title={dimension.name}
                rows={[{ key: model.id, label: model.name, value: isNumber(value) ? `${formatScore(value)}/100` : 'No score', color: model.color }]}
              />
            )}
          >
            <circle
              cx={x}
              cy={y}
              r="4.5"
              fill={isNumber(value) ? model.color : '#fff'}
              stroke={isNumber(value) ? '#fff' : model.color}
              strokeWidth="2"
              tabIndex={0}
              aria-label={`${model.name}, ${dimension.name}: ${isNumber(value) ? formatScore(value) : 'no score'}`}
            />
          </Tooltip>
        )
      }))}
    </svg>
  )
}
