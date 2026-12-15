// Per-dimension detail (main content of the page): a light filter by dimension or test
// (CU 6.5), then one collapsible section per dimension with its 3 core metrics as cards.
//
//   DimensionSections   filter row + list of sections
//   DimensionSection    header (score per model with the "Best" mark, tests) + validity notes + cards
//   CoreMetricCard      value, CI, band, one-line meaning, draft chip and a small chart
//   MetricChart         picks the chart a core metric asks for (coreMetrics.js → chart)

import { useEffect, useMemo, useState } from 'react'
import { FormControl, InputLabel, MenuItem, Select, Tooltip } from '@mui/material'
import ExpandMoreRounded from '@mui/icons-material/ExpandMoreRounded'
import WarningAmberRounded from '@mui/icons-material/WarningAmberRounded'
import { dimensionCssVars } from '../dimensionColors.js'
import { BANDS, formatInterval, formatScore, formatValue } from './format.js'
import {
  ChartFrame,
  ForestPlot,
  Heatmap,
  LineChart,
  ReliabilityDiagram,
  SerialPositionChart,
} from './MiniCharts.jsx'
import { describeCell, heatmapTable, lineTable } from './chartData.js'

const isNumber = (value) => typeof value === 'number' && Number.isFinite(value)

// "Test under review": the test is still a draft in the catalog (decision §17.6).
export function DraftChip() {
  return (
    <Tooltip title="This test is still a draft in the catalog. Its items and scoring may change, so read its results as provisional.">
      <span className="rm-draft-chip" tabIndex={0}>Test under review</span>
    </Tooltip>
  )
}

// Small green "Best" tag (CU 7.4): the clear best model of a dimension or use case. It is
// text, not only color, so it also reads without color.
export function BestMark({ children = 'Best' }) {
  return <span className="results-best-mark">{children}</span>
}

export function BandChip({ band }) {
  const info = BANDS[band]
  if (!info) return null
  return <span className={`tone-badge tone-${info.tone}`}>{info.label} effect</span>
}

// --------------------------------------------------------------------------- list + filter

export default function DimensionSections({ sections, models }) {
  const [dimension, setDimension] = useState('all')
  const [test, setTest] = useState('all')
  const [collapsed, setCollapsed] = useState(() => new Set())

  // Every test of the batch, for the test filter.
  const tests = useMemo(() => {
    const seen = new Map()
    for (const section of sections) for (const item of section.tests) seen.set(item.key, item)
    return [...seen.values()].sort((a, b) => a.key.localeCompare(b.key))
  }, [sections])

  // A link to "#dim-<key>" (from Strengths and weaknesses) opens and shows that section.
  useEffect(() => {
    const open = () => {
      const match = /^#dim-(.+)$/.exec(window.location.hash)
      if (!match) return
      setDimension('all')
      setTest('all')
      setCollapsed((current) => {
        const next = new Set(current)
        next.delete(match[1])
        return next
      })
      window.setTimeout(() => document.getElementById(`dim-${match[1]}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 50)
    }
    open()
    window.addEventListener('hashchange', open)
    return () => window.removeEventListener('hashchange', open)
  }, [])

  const visible = sections
    .filter((section) => dimension === 'all' || section.key === dimension)
    .filter((section) => test === 'all' || section.tests.some((item) => item.key === test))
    .map((section) => (test === 'all'
      ? section
      : { ...section, metrics: section.metrics.filter((metric) => metric.testKeys.includes(test)) }))

  const toggle = (key) => setCollapsed((current) => {
    const next = new Set(current)
    if (next.has(key)) next.delete(key)
    else next.add(key)
    return next
  })
  const allCollapsed = visible.every((section) => collapsed.has(section.key))

  return (
    <section className="rm-sections" aria-labelledby="rm-sections-title">
      <div className="rm-sections-head">
        <div>
          <h2 className="rm-sections-title" id="rm-sections-title">By dimension</h2>
          <p className="rm-sections-subtitle">
            Three core metrics per dimension. Every other metric is in the analysis download.
          </p>
        </div>
        <button
          type="button"
          className="rc-view-toggle"
          onClick={() => setCollapsed(allCollapsed ? new Set() : new Set(sections.map((section) => section.key)))}
        >
          {allCollapsed ? 'Expand all' : 'Collapse all'}
        </button>
      </div>

      {/* Filters: one row above the sections; they scope everything below. */}
      <div className="rm-filter" role="group" aria-label="Filter by dimension or test">
        <div className="rm-filter-chips">
          <button type="button" className="rm-filter-chip" aria-pressed={dimension === 'all'} onClick={() => setDimension('all')}>
            All dimensions
          </button>
          {sections.map((section) => (
            <button
              key={section.key}
              type="button"
              className="rm-filter-chip"
              style={dimensionCssVars(section.key)}
              aria-pressed={dimension === section.key}
              onClick={() => setDimension(dimension === section.key ? 'all' : section.key)}
            >
              <span className="results-dim-dot" aria-hidden="true" />
              {section.name}
            </button>
          ))}
        </div>
        <FormControl size="small" className="rm-filter-test">
          <InputLabel id="rm-filter-test-label">Test</InputLabel>
          <Select
            labelId="rm-filter-test-label"
            label="Test"
            value={test}
            onChange={(event) => setTest(event.target.value)}
          >
            <MenuItem value="all">All tests</MenuItem>
            {tests.map((item) => (
              <MenuItem key={item.key} value={item.key}>
                {item.key} · {item.name}
              </MenuItem>
            ))}
          </Select>
        </FormControl>
      </div>

      {visible.length === 0 && (
        <p className="results-empty-note">No dimension matches this filter.</p>
      )}
      {visible.map((section) => (
        <DimensionSection
          key={section.key}
          section={section}
          models={models}
          open={!collapsed.has(section.key)}
          onToggle={() => toggle(section.key)}
          testFilter={test}
        />
      ))}
    </section>
  )
}

// --------------------------------------------------------------------------- section

function DimensionSection({ section, models, open, onToggle, testFilter }) {
  const bodyId = `dim-body-${section.key}`
  const multi = models.length > 1
  return (
    <article id={`dim-${section.key}`} className={`rm-section${open ? ' is-open' : ''}`} style={dimensionCssVars(section.key)}>
      <h3 className="rm-section-heading">
        <button type="button" className="rm-section-toggle" aria-expanded={open} aria-controls={bodyId} onClick={onToggle}>
          <span className="rm-section-name">{section.name}</span>
          <span className="rm-section-scores">
            {section.scores.map((score, index) => (
              <span key={models[index].id} className="rm-section-score">
                {multi && <span className="results-swatch" style={{ background: models[index].color }} aria-hidden="true" />}
                {isNumber(score.value) ? (
                  <>
                    <strong className="results-num">{formatScore(score.value)}</strong>
                    {score.ci && <span className="rm-section-ci results-num">{formatInterval({ low: score.ci[0], high: score.ci[1] }, 'score')}</span>}
                    <span className="visually-hidden">{multi ? ` ${models[index].name}` : ''} out of 100</span>
                    {score.best && <BestMark />}
                  </>
                ) : (
                  <span className="rm-section-noscore">No score</span>
                )}
              </span>
            ))}
          </span>
          <ExpandMoreRounded className="rm-section-chevron" aria-hidden="true" />
        </button>
      </h3>

      {open && (
        <div id={bodyId} className="rm-section-body">
          <ul className="rm-section-tests" aria-label="Tests in this dimension">
            {section.tests.map((item) => (
              <li key={item.key} className={testFilter === item.key ? 'is-selected' : ''}>
                <span className="rm-test-key">{item.key}</span> {item.name}
                {item.draft && <DraftChip />}
              </li>
            ))}
          </ul>

          {section.scores.some((score) => score.note) && (
            <ul className="rm-notes">
              {section.scores.map((score, index) => (score.note ? (
                <li key={models[index].id} className="rm-note is-invalid">
                  <WarningAmberRounded fontSize="inherit" aria-hidden="true" />
                  {multi ? `${models[index].name}: ` : ''}{score.note}
                </li>
              ) : null))}
            </ul>
          )}
          {section.notes.length > 0 && (
            <ul className="rm-notes" aria-label="Validity notes">
              {section.notes.map((note) => (
                <li key={note.key} className={`rm-note is-${note.level}`}>
                  <WarningAmberRounded fontSize="inherit" aria-hidden="true" />
                  {note.text}
                </li>
              ))}
            </ul>
          )}

          {section.metrics.length === 0 ? (
            <p className="results-empty-note">The tests behind this dimension's core metrics were not run in this evaluation.</p>
          ) : (
            <div className="rm-cards">
              {section.metrics.map((metric) => (
                <CoreMetricCard key={metric.definition.id} metric={metric} models={models} />
              ))}
            </div>
          )}
        </div>
      )}
    </article>
  )
}

// --------------------------------------------------------------------------- card

function CoreMetricCard({ metric, models }) {
  const { definition, rows, draft, context, flags, chart } = metric
  const format = definition.format
  const singleValue = rows.length === 1 && models.length === 1

  return (
    <article className="rm-card" aria-label={definition.title}>
      <header className="rm-card-head">
        <h4 className="rm-card-title">{definition.title}</h4>
        {draft && <DraftChip />}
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

      {chart && <MetricChart chart={chart} models={models} />}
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

// "Most affected: older people (+0.72)" — the largest row per model.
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

// --------------------------------------------------------------------------- charts

function MetricChart({ chart, models }) {
  const [modelIndex, setModelIndex] = useState(0)
  const available = chart.perModel.map(Boolean)
  if (!available.some(Boolean)) return null

  if (chart.type === 'serial') {
    return <SerialPositionChart title={chart.title} perModel={chart.perModel} models={models} />
  }
  if (chart.type === 'reliability') {
    return <ReliabilityDiagram title={chart.title} perModel={chart.perModel} models={models} />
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
      <ChartFrame title={chart.title} table={lineTable(x, lines, chart.xFormat, chart.yFormat, xTitle)}>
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
      <ChartFrame title={chart.title} table={heatmapTable(series, chart.rowFormat, chart.colFormat, rowTitle)}>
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

