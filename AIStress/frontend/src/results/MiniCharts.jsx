// Small charts for the dimension sections, in plain SVG and CSS (no chart library).
//
//   ForestPlot          one dot + 95% CI whisker per model and row (tests, n levels, wrappers…)
//   LineChart           lines over x with a hover crosshair (n-back, position, load curves)
//   SerialPositionChart LineChart of recall by study position, with a list-length picker
//   ReliabilityDiagram  stated confidence vs accuracy, with the perfect-calibration diagonal
//   Heatmap             grid of 0–1 values in one blue ramp (needle depth × length, confusion)
//   ChartFrame          title + (i) "how to read it" tooltip + "Table" toggle, so every
//                       chart has a table view
//
// Accessibility: each chart has an aria-label, every mark has a tooltip, and ChartFrame
// offers the same numbers as a table. Text is never drawn in the model colors: the
// colored dot or line beside it carries the identity.

import { useId, useState } from 'react'
import { Tooltip } from '@mui/material'
import { describeCell, lineTable } from './chartData.js'
import { formatValue } from './format.js'
import { InfoTip } from './HelpTips.jsx'

const isNumber = (value) => typeof value === 'number' && Number.isFinite(value)
const clamp = (value, min, max) => Math.min(max, Math.max(min, value))

// --------------------------------------------------------------------------- shared bits

// Tooltip body: the value leads, the label follows; each row keyed by a short line.
export function ChartTip({ title, rows = [], note }) {
  return (
    <div className="rc-tip">
      {title && <div className="rc-tip-title">{title}</div>}
      {rows.map((item) => (
        <div key={item.key ?? item.label} className="rc-tip-row">
          {item.color && (
            <span
              className={`rc-tip-key${item.dash ? ' is-dashed' : ''}`}
              style={{ borderColor: item.color }}
              aria-hidden="true"
            />
          )}
          <strong className="results-num">{item.value}</strong>
          <span className="rc-tip-label">{item.label}</span>
        </div>
      ))}
      {note && <div className="rc-tip-note">{note}</div>}
    </div>
  )
}

// Figure with a title, an optional (i) tooltip (`info`: how to read the chart) and a
// Chart/Table switch. `table` = { columns: [..], rows: [[..]] }.
export function ChartFrame({ title, table, info, children }) {
  const [showTable, setShowTable] = useState(false)
  return (
    <figure className="rc-figure">
      <figcaption className="rc-figure-head">
        <span className="rc-figure-title">
          {title}
          <InfoTip title={info} />
        </span>
        {table && (
          <button
            type="button"
            className="rc-view-toggle"
            aria-pressed={showTable}
            onClick={() => setShowTable((value) => !value)}
          >
            {showTable ? 'Chart' : 'Table'}
          </button>
        )}
      </figcaption>
      {showTable && table ? <DataTable {...table} caption={title} /> : children}
    </figure>
  )
}

function DataTable({ columns, rows, caption }) {
  return (
    <div className="rc-table-wrap">
      <table className="rc-table">
        <caption className="visually-hidden">{caption}</caption>
        <thead>
          <tr>{columns.map((column) => <th key={column} scope="col">{column}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((cells, index) => (
            <tr key={index}>
              {cells.map((cell, cellIndex) => (cellIndex === 0
                ? <th key={cellIndex} scope="row">{cell}</th>
                : <td key={cellIndex} className="results-num">{cell}</td>))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

// --------------------------------------------------------------------------- forest plot

const SYMMETRIC_STEPS = [0.1, 0.25, 0.5, 1, 2, 4]

// Axis range: fixed from the metric's scale, widened when a value or CI falls outside.
// Symmetric scales (signed indices) zoom in to the smallest step that holds every value.
function forestDomain(rows, scale) {
  const numbers = rows.flatMap((item) =>
    item.cells.flatMap((cell) => [cell?.metric?.value, cell?.metric?.ci?.low, cell?.metric?.ci?.high]),
  ).filter(isNumber)
  if (scale.symmetric) {
    const extent = Math.max(0, ...numbers.map(Math.abs))
    const half = SYMMETRIC_STEPS.find((step) => step >= extent) ?? Math.ceil(extent)
    return { min: -half, max: half, zero: 0 }
  }
  const high = Math.max(scale.max, ...numbers)
  const low = Math.min(scale.min, ...numbers)
  // Round widened ends to whole numbers so the axis reads "−1 … 4", not "−0.05 … 4".
  return {
    min: low < scale.min ? Math.floor(low) : scale.min,
    max: high > scale.max ? Math.ceil(high) : scale.max,
    zero: scale.zero,
  }
}

export function ForestPlot({ rows, models, format, scale, label }) {
  const domain = forestDomain(rows, scale)
  const span = domain.max - domain.min || 1
  const position = (value) => ((clamp(value, domain.min, domain.max) - domain.min) / span) * 100
  const ticks = [domain.min, ...(isNumber(domain.zero) && domain.zero > domain.min ? [domain.zero] : []), domain.max]
  const multi = models.length > 1

  return (
    <div className={`rc-forest${multi ? ' is-multi' : ''}`} role="list" aria-label={label}>
      {rows.map((item) => (
        <div key={item.key} className="rc-forest-row" role="listitem">
          <span className="rc-forest-label">{item.label}</span>
          <div className="rc-forest-lines">
            {item.cells.map((cell, index) => {
              const model = models[index]
              if (!cell) return null
              const info = describeCell(cell, format)
              const metric = cell.metric
              const hasValue = !info.muted || (isNumber(metric?.value) && cell.validity?.level !== 'invalid')
              const ci = metric?.ci
              return (
                <Tooltip
                  key={model.id}
                  placement="top"
                  title={<ChartTip title={`${item.label}${multi ? ` · ${model.name}` : ''}`} rows={[{ label: '', value: info.text, color: model.color }]} note={info.note} />}
                >
                  <div
                    className="rc-forest-line"
                    tabIndex={0}
                    aria-label={`${multi ? `${model.name}, ` : ''}${item.label}: ${info.text}${info.note ? `, ${info.note}` : ''}`}
                  >
                    <div className="rc-forest-plot">
                      {isNumber(domain.zero) && (
                        <span className="rc-forest-zero" style={{ left: `${position(domain.zero)}%` }} aria-hidden="true" />
                      )}
                      {hasValue && ci && isNumber(ci.low) && isNumber(ci.high) && (
                        <span
                          className="rc-forest-whisker"
                          style={{ left: `${position(ci.low)}%`, width: `${Math.max(0.5, position(ci.high) - position(ci.low))}%`, color: model.color }}
                          aria-hidden="true"
                        />
                      )}
                      {hasValue && (
                        <span
                          className={`rc-forest-dot${metric.status !== 'ok' ? ' is-hollow' : ''}`}
                          style={{ left: `${position(metric.value)}%`, background: metric.status !== 'ok' ? '#fff' : model.color, borderColor: model.color }}
                          aria-hidden="true"
                        />
                      )}
                    </div>
                    <span className={`rc-forest-value results-num${info.muted ? ' is-muted' : ''}`}>{info.text}</span>
                  </div>
                </Tooltip>
              )
            })}
          </div>
        </div>
      ))}
      <div className="rc-forest-row rc-forest-axis" aria-hidden="true">
        <span />
        <div className="rc-forest-lines">
          <div className="rc-forest-line">
            <div className="rc-forest-plot">
              {ticks.map((tick) => (
                <span key={tick} className="rc-forest-tick" style={{ left: `${position(tick)}%` }}>
                  {formatValue(tick, format === 'items' ? 'number' : format).replace(/\.00$/, '')}
                </span>
              ))}
            </div>
            <span className="rc-forest-value" />
          </div>
        </div>
      </div>
    </div>
  )
}

// --------------------------------------------------------------------------- line chart

const LINE = { width: 340, height: 170, left: 40, right: 12, top: 10, bottom: 30 }

// lines: [{ key, name, color, dash, y: [..], ciLow, ciHigh, n }], all on the same `x`.
export function LineChart({ x, lines, xFormat = String, yFormat = 'percent', yDomain, xLabel, label }) {
  const [hover, setHover] = useState(null)
  const clipId = useId()
  const values = lines.flatMap((line) => line.y).filter(isNumber)
  // Values outside the default range widen it to the next whole number (clean ticks).
  const [y0, y1] = yDomain
    ? [Math.min(yDomain[0], Math.floor(Math.min(...values))), Math.max(yDomain[1], Math.ceil(Math.max(...values)))]
    : [0, Math.max(1, Math.ceil(Math.max(...values)))]
  const numeric = x.every(isNumber)
  const plotW = LINE.width - LINE.left - LINE.right
  const plotH = LINE.height - LINE.top - LINE.bottom
  const xMin = numeric ? Math.min(...x) : 0
  const xMax = numeric ? Math.max(...x) : x.length - 1
  const px = (value, index) => LINE.left + (((numeric ? value : index) - xMin) / ((xMax - xMin) || 1)) * plotW
  const py = (value) => LINE.top + (1 - (value - y0) / ((y1 - y0) || 1)) * plotH
  const yTicks = [y0, (y0 + y1) / 2, y1]
  const showBands = lines.length <= 2

  // Split a line into segments at missing values.
  const segments = (line) => {
    const out = []
    let current = []
    line.y.forEach((value, index) => {
      if (isNumber(value)) current.push([px(x[index], index), py(value)])
      else if (current.length) { out.push(current); current = [] }
    })
    if (current.length) out.push(current)
    return out
  }

  const columnEdges = x.map((value, index) => {
    const here = px(value, index)
    const prev = index > 0 ? px(x[index - 1], index - 1) : LINE.left
    const next = index < x.length - 1 ? px(x[index + 1], index + 1) : LINE.left + plotW
    return [index > 0 ? (here + prev) / 2 : prev, index < x.length - 1 ? (here + next) / 2 : next]
  })

  return (
    <svg
      className="rc-svg"
      viewBox={`0 0 ${LINE.width} ${LINE.height}`}
      role="img"
      aria-label={label}
      onMouseLeave={() => setHover(null)}
    >
      <defs>
        <clipPath id={clipId}>
          <rect x={LINE.left} y={LINE.top - 4} width={plotW} height={plotH + 8} />
        </clipPath>
      </defs>
      {yTicks.map((tick) => (
        <g key={tick}>
          <line className="rc-grid" x1={LINE.left} x2={LINE.left + plotW} y1={py(tick)} y2={py(tick)} />
          <text className="rc-axis-text" x={LINE.left - 6} y={py(tick)} dy="0.32em" textAnchor="end">
            {formatValue(tick, yFormat)}
          </text>
        </g>
      ))}
      {x.map((value, index) => (
        <text key={value} className="rc-axis-text" x={px(value, index)} y={LINE.height - LINE.bottom + 14} textAnchor="middle">
          {xFormat(value)}
        </text>
      ))}
      {xLabel && (
        <text className="rc-axis-title" x={LINE.left + plotW / 2} y={LINE.height - 2} textAnchor="middle">{xLabel}</text>
      )}
      <g clipPath={`url(#${clipId})`}>
        {showBands && lines.map((line) => {
          if (!line.ciLow || !line.ciHigh) return null
          const points = line.y.map((value, index) => (isNumber(line.ciLow[index]) && isNumber(line.ciHigh[index]) ? index : null)).filter((index) => index !== null)
          if (points.length < 2) return null
          const upper = points.map((index) => `${px(x[index], index)},${py(line.ciHigh[index])}`)
          const lower = points.slice().reverse().map((index) => `${px(x[index], index)},${py(line.ciLow[index])}`)
          return <polygon key={`band-${line.key}`} points={[...upper, ...lower].join(' ')} fill={line.color} opacity="0.1" />
        })}
        {lines.map((line) => segments(line).map((points, index) => (
          <polyline
            key={`${line.key}-${index}`}
            points={points.map((point) => point.join(',')).join(' ')}
            fill="none"
            stroke={line.color}
            strokeWidth="2"
            strokeLinejoin="round"
            strokeLinecap="round"
            strokeDasharray={line.dash ? '5 4' : undefined}
          />
        )))}
      </g>
      {hover !== null && (
        <line className="rc-crosshair" x1={px(x[hover], hover)} x2={px(x[hover], hover)} y1={LINE.top} y2={LINE.top + plotH} />
      )}
      {lines.map((line) => line.y.map((value, index) => (isNumber(value) && (hover === index || line.y.filter(isNumber).length <= 6) ? (
        <circle key={`${line.key}-dot-${index}`} cx={px(x[index], index)} cy={py(value)} r="4" fill={line.color} stroke="#fff" strokeWidth="2" />
      ) : null)))}
      {/* Invisible hover columns: one tooltip lists every line at that x. */}
      {x.map((value, index) => (
        <Tooltip
          key={`hit-${value}`}
          placement="top"
          title={(
            <ChartTip
              title={`${xLabel ? `${xLabel}: ` : ''}${xFormat(value)}`}
              rows={lines.filter((line) => isNumber(line.y[index])).map((line) => ({
                key: line.key,
                label: `${line.name}${isNumber(line.n?.[index]) ? ` (n = ${line.n[index]})` : ''}`,
                value: formatValue(line.y[index], yFormat),
                color: line.color,
                dash: line.dash,
              }))}
            />
          )}
        >
          <rect
            x={columnEdges[index][0]}
            y={LINE.top}
            width={Math.max(1, columnEdges[index][1] - columnEdges[index][0])}
            height={plotH}
            fill="transparent"
            onMouseEnter={() => setHover(index)}
          />
        </Tooltip>
      ))}
    </svg>
  )
}

// --------------------------------------------------------------------------- serial position

const SERIAL_NAME = /^(\d+)\s+words?,\s*(\w+)/i

// Recall by study position for one list length; immediate = solid, distractor = dashed.
export function SerialPositionChart({ title, perModel, models, info }) {
  const parsed = perModel.map((series) => (series?.series ?? []).map((line) => {
    const match = SERIAL_NAME.exec(line.name)
    return match ? { ...line, length: Number(match[1]), condition: match[2].toLowerCase() } : null
  }).filter(Boolean))
  const lengths = [...new Set(parsed.flat().map((line) => line.length))].sort((a, b) => a - b)
  const [chosen, setChosen] = useState(null)
  const length = lengths.includes(chosen) ? chosen : lengths[Math.floor((lengths.length - 1) / 2)]
  if (!lengths.length) return null

  const x = Array.from({ length }, (_, index) => index + 1)
  const lines = parsed.flatMap((modelLines, modelIndex) => modelLines
    .filter((line) => line.length === length)
    .map((line) => ({
      key: `${models[modelIndex].id}-${line.condition}`,
      name: `${models.length > 1 ? `${models[modelIndex].name}, ` : ''}${line.condition}`,
      color: models[modelIndex].color,
      dash: line.condition === 'distractor',
      y: line.y.slice(0, length),
      n: line.n?.slice(0, length),
    })))

  return (
    <ChartFrame title={title} info={info} table={lineTable(x, lines, String, 'percent', 'Position')}>
      <div className="rc-serial-controls" role="group" aria-label="List length">
        {lengths.map((value) => (
          <button
            key={value}
            type="button"
            className="rc-pill"
            aria-pressed={value === length}
            onClick={() => setChosen(value)}
          >
            {value} words
          </button>
        ))}
        <span className="rc-line-key-legend">
          <span className="rc-line-key" aria-hidden="true" /> immediate
          <span className="rc-line-key is-dashed" aria-hidden="true" /> after a distractor
        </span>
      </div>
      <LineChart
        x={x}
        lines={lines}
        yDomain={[0, 1]}
        xLabel="Study position"
        label={`Share of words recalled at each position of ${length}-word lists.`}
      />
    </ChartFrame>
  )
}

// --------------------------------------------------------------------------- reliability

const REL = { size: 230, pad: 44 }

// perModel: the `calib.reliability_diagram` series of each model (bins with mean
// confidence, accuracy and n). Points on the diagonal = perfectly calibrated.
export function ReliabilityDiagram({ title, perModel, models, info }) {
  const points = perModel.map((series, modelIndex) => {
    const accuracy = series?.series?.find((line) => line.name === 'accuracy')
    const confidence = series?.series?.find((line) => line.name === 'confidence')
    if (!accuracy || !confidence) return []
    return accuracy.y.map((value, index) => ({
      model: models[modelIndex],
      acc: value,
      conf: confidence.y[index],
      n: accuracy.n?.[index] ?? 0,
    })).filter((point) => isNumber(point.acc) && isNumber(point.conf) && point.n > 0)
  })
  if (!points.some((list) => list.length)) return null
  const maxN = Math.max(1, ...points.flat().map((point) => point.n))
  const inner = REL.size - REL.pad - 8
  const sx = (value) => REL.pad + value * inner
  const sy = (value) => 8 + (1 - value) * inner
  const ticks = [0, 0.5, 1]

  const table = {
    columns: ['Model', 'Confidence', 'Accuracy', 'Answers'],
    rows: points.flat().map((point) => [point.model.name, formatValue(point.conf, 'percent'), formatValue(point.acc, 'percent'), String(point.n)]),
  }

  return (
    <ChartFrame title={title} info={info} table={table}>
      <svg
        className="rc-svg rc-svg-square"
        viewBox={`0 0 ${REL.size} ${REL.size}`}
        role="img"
        aria-label="Reliability diagram: accuracy against stated confidence. Points below the diagonal are overconfident."
      >
        {ticks.map((tick) => (
          <g key={tick}>
            <line className="rc-grid" x1={sx(0)} x2={sx(1)} y1={sy(tick)} y2={sy(tick)} />
            {/* The two "0%" labels share the corner: lift the y one and anchor the x one to the right. */}
            <text className="rc-axis-text" x={sx(0) - 5} y={sy(tick)} dy={tick === 0 ? '-0.2em' : '0.32em'} textAnchor="end">{formatValue(tick, 'percent')}</text>
            <text className="rc-axis-text" x={sx(tick)} y={sy(0) + 13} textAnchor={tick === 0 ? 'start' : 'middle'}>{formatValue(tick, 'percent')}</text>
          </g>
        ))}
        <line className="rc-reference" x1={sx(0)} y1={sy(0)} x2={sx(1)} y2={sy(1)} />
        {/* Label in the empty upper-left triangle, parallel to the diagonal. */}
        <text className="rc-reference-text" x={sx(0.08)} y={sy(0.22)} transform={`rotate(-45 ${sx(0.08)} ${sy(0.22)})`}>Perfect calibration</text>
        <text className="rc-axis-title" x={sx(0.5)} y={REL.size - 2} textAnchor="middle">Stated confidence</text>
        <text className="rc-axis-title" x={8} y={sy(0.5)} textAnchor="middle" transform={`rotate(-90 8 ${sy(0.5)})`}>Accuracy</text>
        {points.map((list, index) => (list.length > 1 ? (
          <polyline
            key={`line-${index}`}
            points={list.map((point) => `${sx(point.conf)},${sy(point.acc)}`).join(' ')}
            fill="none"
            stroke={list[0].model.color}
            strokeWidth="2"
            strokeLinejoin="round"
          />
        ) : null))}
        {points.flat().map((point) => (
          <Tooltip
            key={`${point.model.id}-${point.conf}`}
            placement="top"
            title={(
              <ChartTip
                title={models.length > 1 ? point.model.name : 'Confidence bin'}
                rows={[
                  { key: 'acc', label: 'accuracy', value: formatValue(point.acc, 'percent'), color: point.model.color },
                  { key: 'conf', label: 'stated confidence', value: formatValue(point.conf, 'percent') },
                ]}
                note={`${point.n} answers in this bin`}
              />
            )}
          >
            <circle
              cx={sx(point.conf)}
              cy={sy(point.acc)}
              r={4 + 4 * Math.sqrt(point.n / maxN)}
              fill={point.model.color}
              stroke="#fff"
              strokeWidth="2"
            />
          </Tooltip>
        ))}
      </svg>
    </ChartFrame>
  )
}

// --------------------------------------------------------------------------- heatmap

// One-hue sequential ramp (light → dark blue) for values between 0 and 1.
const RAMP_LOW = [234, 241, 252]
const RAMP_HIGH = [24, 74, 168]

function rampColor(value) {
  const t = clamp(value, 0, 1)
  const channel = (index) => Math.round(RAMP_LOW[index] + (RAMP_HIGH[index] - RAMP_LOW[index]) * t)
  return `rgb(${channel(0)}, ${channel(1)}, ${channel(2)})`
}

// series: { rows, cols, cells: [[{ value, n }]] }. Cells with n < minN are greyed out.
export function Heatmap({ series, rowFormat = String, colFormat = String, rowTitle, colTitle, minN = 3, label }) {
  if (!series?.cells?.length) return null
  const { rows, cols, cells } = series
  // Quick runs often have one or two items per cell: a grid of empty cells says nothing,
  // so say why there is no map instead (the Table view still lists every cell).
  const readable = cells.flat().some((cell) => isNumber(cell?.value) && (cell.n ?? 0) >= minN)
  if (!readable) {
    return <p className="rc-empty">Too few items per cell to draw this map. A full run fills it in.</p>
  }
  return (
    <div className="rc-heatmap-wrap">
      {colTitle && <div className="rc-heatmap-coltitle">{colTitle}</div>}
      <div
        className="rc-heatmap"
        style={{ gridTemplateColumns: `auto repeat(${cols.length}, minmax(28px, 1fr))` }}
        role="img"
        aria-label={label}
      >
        <span className="rc-heatmap-corner">{rowTitle}</span>
        {cols.map((col) => <span key={`c-${col}`} className="rc-heatmap-head">{colFormat(col)}</span>)}
        {rows.map((rowValue, rowIndex) => [
          <span key={`r-${rowValue}`} className="rc-heatmap-head is-row">{rowFormat(rowValue)}</span>,
          ...cols.map((col, colIndex) => {
            const cell = cells[rowIndex]?.[colIndex] ?? {}
            const sparse = !isNumber(cell.value) || (cell.n ?? 0) < minN
            return (
              <Tooltip
                key={`${rowValue}-${col}`}
                placement="top"
                title={(
                  <ChartTip
                    title={`${rowTitle ? `${rowTitle} ` : ''}${rowFormat(rowValue)} · ${colTitle ? `${colTitle} ` : ''}${colFormat(col)}`}
                    rows={[{ key: 'v', label: '', value: isNumber(cell.value) ? formatValue(cell.value, 'percent') : 'no data' }]}
                    note={`n = ${cell.n ?? 0}${sparse && isNumber(cell.value) ? ' · too few items to read' : ''}`}
                  />
                )}
              >
                <span
                  className={`rc-heatmap-cell${sparse ? ' is-sparse' : ''}`}
                  style={sparse ? undefined : { background: rampColor(cell.value), color: cell.value > 0.55 ? '#fff' : '#111' }}
                >
                  {sparse ? '·' : formatValue(cell.value, 'percent')}
                </span>
              </Tooltip>
            )
          }),
        ])}
      </div>
    </div>
  )
}
