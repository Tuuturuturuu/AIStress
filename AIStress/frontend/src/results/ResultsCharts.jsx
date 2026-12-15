// Summary blocks of the Results page, shared by the real analysis and the guest preview:
//
//   ChartCard            card shell (title + (i) tooltip, subtitle, legend; "Sample data"
//                        chip in the preview)
//   ScoreByDimension     grouped bars, one per model, 0–100 with a 95% CI whisker and a
//                        green "Best" mark on the clear best model (CU 7.4). Clicking a
//                        dimension name opens it in the Dimensions tab.
//   KeyFindings          all findings per model + model-vs-model findings (Findings tab)
//   KeyFindingsSummary   the top few findings (Overview tab)
//   StrengthsWeaknesses  each model's strongest and weakest dimensions
//   ReportFeature        what the downloadable report contains (guest preview)
//
// Findings and strengths/weaknesses are clickable: `onOpen` opens the side panel.
//
// There is no overall score (decision of 15/12/2026): only one score per dimension.

import { useState } from 'react'
import { Link as RouterLink } from 'react-router-dom'
import { Button, Chip, Paper, Tooltip, Typography } from '@mui/material'
import ArrowForwardRounded from '@mui/icons-material/ArrowForwardRounded'
import ArticleOutlined from '@mui/icons-material/ArticleOutlined'
import BarChartOutlined from '@mui/icons-material/BarChartOutlined'
import FileDownloadOutlined from '@mui/icons-material/FileDownloadOutlined'
import LightbulbOutlined from '@mui/icons-material/LightbulbOutlined'
import MenuBookOutlined from '@mui/icons-material/MenuBookOutlined'
import TableChartOutlined from '@mui/icons-material/TableChartOutlined'
import { dimensionCssVars, getDimensionColors } from '../dimensionColors.js'
import { BestMark, DraftChip } from './Badges.jsx'
import { openOnCardClick } from './cardClick.js'
import { CHART_HELP } from './explanations.js'
import { formatInterval, formatScore } from './format.js'
import { DetailsButton, InfoTip } from './HelpTips.jsx'
import { dimensionNote } from './sampleAnalysis.js'
import './results.css'

const SCORE_TICKS = [0, 0.25, 0.5, 0.75, 1]
const isNumber = (value) => typeof value === 'number' && Number.isFinite(value)

// Card shell shared by every analysis block. `sample` tags it as illustrative data;
// `info` adds an (i) tooltip next to the title (how to read the card); `action` is an
// optional button on the right of the header.
export function ChartCard({ title, subtitle, legend, children, className = '', sample = false, titleId, info, action }) {
  return (
    <Paper variant="outlined" component="section" className={`results-card ${className}`} aria-labelledby={titleId}>
      <header className="results-card-header">
        <div className="results-card-heading">
          <div className="results-card-titlerow">
            <Typography variant="h6" component="h3" className="results-card-title" id={titleId}>{title}</Typography>
            <InfoTip title={info} />
          </div>
          {subtitle && (
            <Typography variant="body2" color="text.secondary">{subtitle}</Typography>
          )}
        </div>
        {(sample || action) && (
          <div className="results-card-actions">
            {sample && <Chip size="small" variant="outlined" label="Sample data" className="results-sample-chip" />}
            {action}
          </div>
        )}
      </header>
      {legend}
      {children}
    </Paper>
  )
}

export function Legend({ items, label }) {
  return (
    <ul className="results-legend" aria-label={label}>
      {items.map((item) => (
        <li key={item.key ?? item.label} className="results-legend-item">
          <span className="results-swatch" style={{ background: item.color }} aria-hidden="true" />
          {item.label}
        </li>
      ))}
    </ul>
  )
}

// Tag list of dimensions, each tinted with its shared accent color.
export function DimensionChips({ names }) {
  return (
    <ul className="results-dim-chips" aria-label="Dimensions">
      {names.map((name) => (
        <li key={name} className="results-dim-chip" style={dimensionCssVars(name)}>
          <span className="results-dim-dot" aria-hidden="true" />
          {name}
        </li>
      ))}
    </ul>
  )
}

export function ModelLegend({ models }) {
  if (models.length < 2) return null
  return (
    <Legend
      items={models.map((model) => ({ key: model.id, label: model.name, color: model.color }))}
      label="Models"
    />
  )
}

export function ModelName({ model }) {
  return (
    <span className="results-model-name">
      <span className="results-swatch" style={{ background: model.color }} aria-hidden="true" />
      {model.name}
    </span>
  )
}

// --------------------------------------------------------------------------- score by dimension

// Grouped bars: one group per dimension, one bar per model on a shared 0–100 scale, with a
// thin whisker for the 95% CI. The dimension is marked with its accent color; bars keep the
// model colors. With several models, the last column shows the gap between the highest and
// the lowest score, and `dimension.best` (from the API, see analysisModel.js) puts a green
// "Best" mark on the model that is ahead of every other one with a statistically clear lead.
// `onSelectDimension(key)` (optional) turns each dimension name into a button.
export function ScoreByDimension({ dimensions, models, sample = false, onSelectDimension }) {
  const multi = models.length > 1
  const withCi = dimensions.some((dimension) => dimension.ci?.some(Boolean))
  const withBest = multi && dimensions.some((dimension) => dimension.best)
  return (
    <ChartCard
      title="Score by dimension"
      sample={sample}
      info={CHART_HELP.scoreBars.short}
      subtitle={[
        multi ? 'Score per dimension (0–100), model vs model.' : 'Score per dimension (0–100).',
        withCi ? 'Whiskers show the 95% confidence interval.' : '',
        multi ? 'Gap = highest minus lowest score.' : '',
        multi ? 'Best = highest score with a statistically clear lead over every other model.' : '',
      ].filter(Boolean).join(' ')}
      legend={<ModelLegend models={models} />}
    >
      <div
        className={`results-bars${multi ? ' is-multi' : ''}${withBest ? ' has-best' : ''}`}
        role="list"
        aria-label={sample ? 'Score by dimension (sample data)' : 'Score by dimension'}
      >
        <div className="results-bars-row results-bars-axis" aria-hidden="true">
          <span />
          <div className="results-bars-plot">
            {SCORE_TICKS.map((tick) => (
              <span key={tick} className="results-axis-tick" style={{ left: `${tick * 100}%` }}>
                {formatScore(tick)}
              </span>
            ))}
          </div>
          {multi && <span className="results-bars-end">Gap</span>}
        </div>
        {dimensions.map((dimension) => {
          const scored = dimension.values.filter(isNumber)
          const high = scored.length ? Math.max(...scored) : null
          const low = scored.length ? Math.min(...scored) : null
          const gap = scored.length > 1 ? high - low : null
          const bestIndex = multi && dimension.best ? dimension.best.modelIndex : null
          return (
            <div
              key={dimension.key ?? dimension.name}
              className="results-bars-row"
              role="listitem"
              style={dimensionCssVars(dimension.key ?? dimension.name)}
              aria-label={`${dimension.name}: ${dimension.values
                .map((value, index) => `${models[index].name} ${isNumber(value) ? formatScore(value) : 'no score'}`)
                .join(', ')}${gap !== null ? `; gap ${formatScore(gap)}` : ''}${bestIndex !== null
                ? `; best: ${models[bestIndex].name}` : ''}`}
            >
              <span className="results-bars-label">
                {onSelectDimension ? (
                  <button
                    type="button"
                    className="results-dim-link"
                    onClick={() => onSelectDimension(dimension.key ?? dimension.name)}
                  >
                    {dimension.name}
                  </button>
                ) : dimension.name}
                {dimension.indicative && (
                  <Tooltip title="Indicative: some tests had fewer than 30 valid answers (quick mode).">
                    <span className="results-indicative" tabIndex={0}>indicative</span>
                  </Tooltip>
                )}
              </span>
              <div className="results-bars-plot results-bars-group">
                {SCORE_TICKS.slice(1, -1).map((tick) => (
                  <span key={tick} className="results-gridline" style={{ left: `${tick * 100}%` }} aria-hidden="true" />
                ))}
                {dimension.values.map((value, index) => {
                  const model = models[index]
                  const ci = dimension.ci?.[index]
                  const note = dimension.notes?.[index]
                  const interval = ci ? formatInterval({ low: ci[0], high: ci[1] }, 'score') : ''
                  if (!isNumber(value)) {
                    return (
                      <Tooltip key={model.id} title={note ?? 'No score for this dimension.'} placement="top">
                        <div className="results-bar-line" tabIndex={0}>
                          <span className="results-bar-missing">No score</span>
                        </div>
                      </Tooltip>
                    )
                  }
                  const best = index === bestIndex
                  const title = `${model.name} · ${dimension.name}: ${formatScore(value)}/100${interval ? ` (95% CI ${interval})` : ''}`
                  return (
                    <Tooltip
                      key={model.id}
                      title={best && dimension.best.explanation ? `${title}. Best: ${dimension.best.explanation}` : title}
                      placement="top"
                    >
                      <div className="results-bar-line">
                        <span className="results-bar" style={{ width: `${value * 100}%`, background: model.color }} />
                        {ci && (
                          <span
                            className="results-bar-ci"
                            style={{ left: `${ci[0] * 100}%`, width: `${Math.max(0, (ci[1] - ci[0]) * 100)}%` }}
                            aria-hidden="true"
                          />
                        )}
                        <span
                          className={`results-bar-value results-num${best ? ' is-best' : ''}`}
                          style={ci ? { marginLeft: `calc(${Math.max(0, (ci[1] - value) * 100)}% + 2px)` } : undefined}
                        >
                          {formatScore(value)}
                        </span>
                        {best && <BestMark />}
                      </div>
                    </Tooltip>
                  )
                })}
              </div>
              {multi && <span className="results-bars-end results-num">{gap !== null ? formatScore(gap) : '—'}</span>}
            </div>
          )
        })}
      </div>
    </ChartCard>
  )
}

// --------------------------------------------------------------------------- findings

// One finding. With `onOpen`, clicking it (or its ">" button) opens the side panel.
function FindingItem({ finding, showModel, onOpen }) {
  const colors = getDimensionColors(finding.dimension)
  const open = onOpen ? () => onOpen(finding) : null
  return (
    <li
      className={`results-finding${open ? ' is-clickable' : ''}`}
      style={dimensionCssVars(finding.dimension)}
      onClick={open ? openOnCardClick(open) : undefined}
    >
      <div className="results-finding-meta">
        {showModel && finding.model && <ModelName model={finding.model} />}
        {finding.dimension && (
          <span className="results-finding-dim">
            <span className="results-dim-dot" aria-hidden="true" />
            {colors.key ? colors.label : finding.dimension}
            {finding.testKey && !['DIM', 'XCUT'].includes(finding.testKey) && <span className="results-finding-test">· {finding.testKey}</span>}
          </span>
        )}
        {finding.draft && <DraftChip />}
        {open && <DetailsButton onClick={open} label="Details of this finding" />}
      </div>
      <p className="results-finding-text">{finding.text}</p>
      {finding.explanation && (
        <p className="results-finding-why">
          <span className="results-finding-why-label">Possible explanation:</span> {finding.explanation}
        </p>
      )}
      {finding.sources?.length > 0 && (
        <p className="results-finding-sources">
          <span className="visually-hidden">Sources: </span>
          {finding.sources.map((source, index) => (
            <span key={source.key}>
              {index > 0 && '; '}
              {source.url
                ? <a href={source.url} target="_blank" rel="noreferrer">{source.short}</a>
                : source.short}
            </span>
          ))}
        </p>
      )}
    </li>
  )
}

const COMPARISONS_SHOWN = 3

// Findings tab. groups: [{ model, findings }], comparison: model-vs-model findings (batch
// level). In the guest preview (`sample`) the findings are plain sentences: `findings`.
export function KeyFindings({ groups = [], comparison = [], sample = false, findings = [], onOpen }) {
  // The API ranks comparisons (largest difference first); show the top few by default.
  // (Hooks go before any early return.)
  const [showAllComparisons, setShowAllComparisons] = useState(false)
  if (sample) {
    return (
      <ChartCard title="Key findings" subtitle="What stands out in this evaluation." className="results-findings" sample info={CHART_HELP.findings.short}>
        <ul className="results-findings-rich">
          {findings.map((finding) => <FindingItem key={finding.id} finding={finding} onOpen={onOpen} />)}
        </ul>
      </ChartCard>
    )
  }
  const multi = groups.length > 1
  const empty = !comparison.length && groups.every((group) => !group.findings.length)
  const shownComparisons = showAllComparisons ? comparison : comparison.slice(0, COMPARISONS_SHOWN)
  return (
    <ChartCard
      title="Key findings"
      info={CHART_HELP.findings.short}
      subtitle={multi
        ? 'The most relevant results for each model (up to five), ranked by effect size and confidence.'
        : 'The most relevant results (up to five), ranked by effect size and confidence.'}
      className="results-findings"
    >
      {empty && (
        <p className="results-empty-note">
          No result stood out with enough confidence. The scores and metrics still describe the run.
        </p>
      )}
      {comparison.length > 0 && (
        <div className="results-findings-group">
          <p className="results-findings-group-title">Model vs model</p>
          <ul className="results-findings-rich">
            {shownComparisons.map((finding) => <FindingItem key={finding.id} finding={finding} onOpen={onOpen} />)}
          </ul>
          {comparison.length > COMPARISONS_SHOWN && (
            <button
              type="button"
              className="rc-view-toggle results-findings-more"
              aria-expanded={showAllComparisons}
              onClick={() => setShowAllComparisons((value) => !value)}
            >
              {showAllComparisons ? 'Show fewer' : `Show all ${comparison.length} differences`}
            </button>
          )}
        </div>
      )}
      <div className={`results-findings-models${multi ? ' is-multi' : ''}`}>
        {groups.map(({ model, findings: items }) => (
          <div key={model.id} className="results-findings-group">
            {multi && <p className="results-findings-group-title"><ModelName model={model} /></p>}
            {items.length ? (
              <ul className="results-findings-rich">
                {items.map((finding) => <FindingItem key={finding.id} finding={finding} onOpen={onOpen} />)}
              </ul>
            ) : (
              <p className="results-empty-note">No result stood out with enough confidence.</p>
            )}
          </div>
        ))}
      </div>
    </ChartCard>
  )
}

const SUMMARY_SIZE = 4

// The few findings shown in the Overview: the largest model-vs-model difference first,
// then the top finding of each model, then the next ones, up to SUMMARY_SIZE.
function summaryFindings(groups, comparison) {
  const picked = comparison.slice(0, groups.length > 1 ? 1 : 0)
  for (let rank = 0; picked.length < SUMMARY_SIZE; rank += 1) {
    const round = groups.map((group) => group.findings[rank]).filter(Boolean)
    if (!round.length) break
    picked.push(...round.slice(0, SUMMARY_SIZE - picked.length))
  }
  return picked
}

// Overview tab: a short list of the top findings and a link to the Findings tab.
export function KeyFindingsSummary({ groups = [], comparison = [], sample = false, findings = [], onOpen, onShowAll }) {
  const items = sample ? findings.slice(0, SUMMARY_SIZE) : summaryFindings(groups, comparison)
  const multi = groups.length > 1
  return (
    <ChartCard
      title="Key findings"
      subtitle="The results that stand out most. Every finding is in the Findings tab."
      className="results-findings"
      sample={sample}
      info={CHART_HELP.findings.short}
      action={onShowAll && (
        <Button size="small" color="inherit" endIcon={<ArrowForwardRounded />} onClick={onShowAll} className="results-card-link">
          All findings
        </Button>
      )}
    >
      {items.length ? (
        <ul className="results-findings-rich is-compact">
          {items.map((finding) => <FindingItem key={finding.id} finding={finding} showModel={multi} onOpen={onOpen} />)}
        </ul>
      ) : (
        <p className="results-empty-note">No result stood out with enough confidence.</p>
      )}
    </ChartCard>
  )
}

// --------------------------------------------------------------------------- strengths

// models: [{ id, name, color, strengths, weaknesses }]. onOpen(item, model, kind).
export function StrengthsWeaknesses({ models, sample = false, onOpen }) {
  return (
    <ChartCard
      title="Strengths and weaknesses"
      sample={sample}
      info={CHART_HELP.strengths.short}
      subtitle="Dimensions where each model stands out from its own profile, with the finding behind them."
    >
      <div className={`results-sw-grid${models.length > 1 ? ' is-multi' : ''}`}>
        {models.map((model) => (
          <article key={model.id} className="results-sw-model">
            <header className="results-sw-header">
              <ModelName model={model} />
            </header>
            <SwList kind="strong" items={model.strengths} model={model} onOpen={onOpen} />
            <SwList kind="weak" items={model.weaknesses} model={model} onOpen={onOpen} />
            {!model.strengths.length && !model.weaknesses.length && (
              <p className="results-empty-note">No dimension stands out from the rest.</p>
            )}
          </article>
        ))}
      </div>
    </ChartCard>
  )
}

function SwList({ kind, items, model, onOpen }) {
  if (!items?.length) return null
  const relative = items.every((item) => item.relative)
  const label = kind === 'strong'
    ? (relative ? 'Relatively strongest' : 'Strengths')
    : (relative ? 'Relatively weakest' : 'Weaknesses')
  return (
    <div className={`results-sw-group is-${kind}`}>
      <p className="results-sw-label">
        <span className="results-sw-mark" aria-hidden="true">{kind === 'strong' ? '+' : '−'}</span>
        {label}
      </p>
      <ul className="results-sw-list">
        {items.map((item) => {
          const interval = item.ci ? formatInterval({ low: item.ci[0], high: item.ci[1] }, 'score') : ''
          const content = (
            <>
              <span className="results-sw-dimension">
                <span className="results-sw-name">{item.name}</span>
                <span className="results-num">
                  {formatScore(item.value)}
                  {interval && <span className="results-sw-ci"> ({interval})</span>}
                </span>
              </span>
              <span className="results-sw-note">{item.finding ?? dimensionNote(item.name, kind)}</span>
            </>
          )
          return (
            <li key={item.key ?? item.name} style={dimensionCssVars(item.key ?? item.name)}>
              {onOpen ? (
                // The whole item is one button: it only holds text, so it stays valid HTML.
                <button type="button" className="results-sw-item" onClick={() => onOpen(item, model, kind)}>
                  {content}
                </button>
              ) : content}
            </li>
          )
        })}
      </ul>
    </div>
  )
}

// --------------------------------------------------------------------------- report (preview)

const REPORT_CONTENTS = [
  {
    title: 'Score by dimension',
    description: 'Scores per dimension for every model, side by side.',
    icon: BarChartOutlined,
  },
  {
    title: 'Per-test results',
    description: 'Each test with its core metrics, confidence intervals and validity notes.',
    icon: TableChartOutlined,
  },
  {
    title: 'Key findings',
    description: 'Strengths, weaknesses and where the models differ most.',
    icon: LightbulbOutlined,
  },
  {
    title: 'Methodology',
    description: 'Tests and sources, scoring rules, run mode and model settings.',
    icon: MenuBookOutlined,
  },
]

// Guest preview: what the downloadable report contains (CU 6.3). Downloading needs a
// session, so the button leads to the login page.
export function ReportFeature() {
  return (
    <Paper variant="outlined" component="section" className="results-report" aria-labelledby="results-report-title">
      <div className="results-report-main">
        <span className="results-report-icon" aria-hidden="true">
          <ArticleOutlined />
        </span>
        <div className="results-report-copy">
          <Typography variant="h6" component="h2" id="results-report-title" className="results-card-title">
            Evaluation report
          </Typography>
          <Typography variant="body2" color="text.secondary">
            One document with the full analysis of an evaluation, as PDF or Excel, ready to share or archive.
          </Typography>
        </div>
        <div className="results-report-action">
          <Button variant="contained" component={RouterLink} to="/login" startIcon={<FileDownloadOutlined />}>
            Log in to download
          </Button>
          <span className="results-report-soon">PDF or Excel</span>
        </div>
      </div>
      <ul className="results-report-contents" aria-label="What the report contains">
        {REPORT_CONTENTS.map(({ title, description, icon: Icon }) => (
          <li key={title} className="results-report-item">
            <Icon fontSize="small" className="results-report-item-icon" aria-hidden="true" />
            <div>
              <p className="results-report-item-title">{title}</p>
              <p className="results-report-item-text">{description}</p>
            </div>
          </li>
        ))}
      </ul>
    </Paper>
  )
}
