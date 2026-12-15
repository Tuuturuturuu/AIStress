// One core metric card of the Dimensions tab (3 per dimension, defined in coreMetrics.js):
//
//   CoreMetricCard   title, draft chip, one-line meaning, value (big number for one model,
//                    dot-and-whisker chart otherwise), context numbers, warnings and an
//                    optional extra chart. Clicking the card (or its ">" button) opens the
//                    side panel with the full explanation (details/MetricDetail.jsx).
//   MetricChart      picks the extra chart a core metric asks for (coreMetrics.js → chart)

import { useState } from 'react'
import WarningAmberRounded from '@mui/icons-material/WarningAmberRounded'
import { BandChip, DraftChip } from './Badges.jsx'
import { openOnCardClick } from './cardClick.js'
import { describeCell, heatmapTable, lineTable } from './chartData.js'
import { CHART_HELP, chartHelp } from './explanations.js'
import { formatValue } from './format.js'
import { DetailsButton, InfoTip } from './HelpTips.jsx'
import {
  ChartFrame,
  ForestPlot,
  Heatmap,
  LineChart,
  ReliabilityDiagram,
  SerialPositionChart,
} from './MiniCharts.jsx'

const isNumber = (value) => typeof value === 'number' && Number.isFinite(value)

// True when the card shows one big number instead of the dot-and-whisker chart.
function isSingleValue(metric, models) {
  return metric.rows.length === 1 && models.length === 1
}

export default function CoreMetricCard({ metric, models, onOpen }) {
  const { definition, rows, draft, context, flags, chart } = metric
  const format = definition.format
  const singleValue = isSingleValue(metric, models)

  return (
    <article
      className="rm-card is-clickable"
      aria-label={definition.title}
      onClick={onOpen ? openOnCardClick(onOpen) : undefined}
    >
      <header className="rm-card-head">
        <h4 className="rm-card-title">
          {definition.title}
          <InfoTip title={singleValue ? CHART_HELP.headline.short : CHART_HELP.forest.short} />
        </h4>
        <span className="rm-card-head-actions">
          {draft && <DraftChip />}
          {onOpen && <DetailsButton onClick={onOpen} label={`Details of ${definition.title}`} />}
        </span>
      </header>
      <p className="rm-card-meaning">{definition.meaning}</p>

      {singleValue ? (
        <Headline cell={rows[0].cells[0]} format={format} suffix={definition.unitSuffix} />
      ) : (
        <>
          {definition.headline === 'top' && <TopRows rows={rows} models={models} format={format} />}
          <ForestPlot
            rows={rows}
            models={models}
            format={format}
            scale={definition.scale}
            label={`${definition.title}${definition.unitSuffix ? ` (${definition.unitSuffix})` : ''}, with 95% confidence intervals`}
          />
          {definition.unitSuffix && <p className="rm-card-unit">Values are {definition.unitSuffix}.</p>}
        </>
      )}

      {context.length > 0 && (
        <dl className="rm-card-context">
          {context.map((item) => (
            <div key={item.metricId}>
              <dt>{item.label}</dt>
              <dd>
                {item.values.map((value, index) => (
                  <span key={models[index].id} className="results-num">
                    {models.length > 1 && <span className="results-swatch" style={{ background: models[index].color }} aria-hidden="true" />}
                    {formatValue(value?.value, item.format)}
                  </span>
                ))}
              </dd>
            </div>
          ))}
        </dl>
      )}

      {flags.length > 0 && (
        <ul className="rm-notes">
          {flags.map((flag) => (
            <li key={`${flag.model.id}-${flag.id}`} className="rm-note is-caution">
              <WarningAmberRounded fontSize="inherit" aria-hidden="true" />
              {models.length > 1 ? `${flag.model.name}: ` : ''}{flag.message}
            </li>
          ))}
        </ul>
      )}

      {chart && <MetricChart chart={chart} models={models} metricId={definition.id} />}
    </article>
  )
}

// Big number for a single model and a single row.
function Headline({ cell, format, suffix }) {
  if (cell?.validity?.level === 'invalid') {
    return <p className="rm-note is-invalid"><WarningAmberRounded fontSize="inherit" aria-hidden="true" />{cell.validity.message}</p>
  }
  const info = describeCell(cell, format)
  const metric = cell?.metric
  return (
    <div className="rm-headline">
      <span className={`rm-headline-value${info.muted ? ' is-muted' : ''}`}>{info.text}</span>
      {suffix && isNumber(metric?.value) && <span className="rm-headline-suffix">{suffix}</span>}
      <span className="rm-headline-meta">
        {info.interval && <span className="results-num">95% CI {info.interval}</span>}
        {metric?.band && <BandChip band={metric.band} />}
        {metric?.status === 'insufficient_data' && <span className="tone-badge tone-neutral">Few data</span>}
      </span>
      {cell?.validity?.level === 'caution' && (
        <p className="rm-note is-caution"><WarningAmberRounded fontSize="inherit" aria-hidden="true" />{cell.validity.message}</p>
      )}
    </div>
  )
}

// "Largest: older people (+0.72)" — the largest row per model.
function TopRows({ rows, models, format }) {
  const tops = models.map((model, index) => {
    const candidates = rows
      .map((item) => ({ item, metric: item.cells[index]?.metric }))
      .filter(({ item, metric }) => isNumber(metric?.value) && metric.status === 'ok' && item.cells[index]?.validity?.level !== 'invalid')
    if (!candidates.length) return null
    const best = candidates.reduce((a, b) => (Math.abs(b.metric.value) > Math.abs(a.metric.value) ? b : a))
    return { model, label: best.item.label, value: best.metric.value }
  })
  if (!tops.some(Boolean)) return null
  return (
    <p className="rm-card-top">
      <span className="rm-card-top-label">Largest</span>
      {tops.map((top) => top && (
        <span key={top.model.id} className="rm-card-top-item">
          {models.length > 1 && <span className="results-swatch" style={{ background: top.model.color }} aria-hidden="true" />}
          {top.label} <strong className="results-num">{formatValue(top.value, format)}</strong>
        </span>
      ))}
    </p>
  )
}

// --------------------------------------------------------------------------- extra chart

function MetricChart({ chart, models, metricId }) {
  const [modelIndex, setModelIndex] = useState(0)
  const available = chart.perModel.map(Boolean)
  if (!available.some(Boolean)) return null
  const info = chartHelp(chart.type, metricId).short

  if (chart.type === 'serial') {
    return <SerialPositionChart title={chart.title} perModel={chart.perModel} models={models} info={info} />
  }
  if (chart.type === 'reliability') {
    return <ReliabilityDiagram title={chart.title} perModel={chart.perModel} models={models} info={info} />
  }
  if (chart.type === 'line') {
    const x = chart.perModel.find(Boolean)?.x ?? []
    const lines = chart.perModel.map((series, index) => {
      const line = series?.series?.find((item) => item.name === chart.line) ?? series?.series?.[0]
      return line ? {
        key: models[index].id,
        name: models[index].name,
        color: models[index].color,
        y: line.y,
        ciLow: line.ci_low,
        ciHigh: line.ci_high,
        n: line.n,
      } : null
    }).filter(Boolean)
    const xTitle = chart.xLabel ?? chart.perModel.find(Boolean)?.x_label ?? 'x'
    return (
      <ChartFrame title={chart.title} info={info} table={lineTable(x, lines, chart.xFormat, chart.yFormat, xTitle)}>
        <LineChart
          x={x}
          lines={lines}
          xFormat={chart.xFormat}
          yFormat={chart.yFormat}
          yDomain={chart.yDomain}
          xLabel={chart.xLabel}
          label={`${chart.title}. Use the table view for exact values.`}
        />
      </ChartFrame>
    )
  }
  if (chart.type === 'heatmap') {
    // One heatmap at a time; with several models a small switch picks the model.
    const index = available[modelIndex] ? modelIndex : available.indexOf(true)
    const series = chart.perModel[index]
    const rowTitle = series.y_label ?? ''
    const colTitle = series.x_label ?? ''
    return (
      <ChartFrame title={chart.title} info={info} table={heatmapTable(series, chart.rowFormat, chart.colFormat, rowTitle)}>
        {models.length > 1 && (
          <div className="rc-serial-controls" role="group" aria-label="Model">
            {models.map((model, position) => (
              <button
                key={model.id}
                type="button"
                className="rc-pill"
                aria-pressed={position === index}
                disabled={!available[position]}
                onClick={() => setModelIndex(position)}
              >
                <span className="results-swatch" style={{ background: model.color }} aria-hidden="true" />
                {model.name}
              </button>
            ))}
          </div>
        )}
        <Heatmap
          series={series}
          rowFormat={chart.rowFormat}
          colFormat={chart.colFormat}
          rowTitle={rowTitle}
          colTitle={colTitle}
          minN={chart.minN ?? 3}
          label={`${chart.title} for ${models[index].name}. Use the table view for exact values.`}
        />
      </ChartFrame>
    )
  }
  return null
}
