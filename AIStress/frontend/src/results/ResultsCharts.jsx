import { Button, Chip, Paper, Tooltip, Typography } from '@mui/material'
import ArticleOutlined from '@mui/icons-material/ArticleOutlined'
import BarChartOutlined from '@mui/icons-material/BarChartOutlined'
import FileDownloadOutlined from '@mui/icons-material/FileDownloadOutlined'
import LightbulbOutlined from '@mui/icons-material/LightbulbOutlined'
import MenuBookOutlined from '@mui/icons-material/MenuBookOutlined'
import TableChartOutlined from '@mui/icons-material/TableChartOutlined'
import { dimensionCssVars } from '../dimensionColors.js'
import { dimensionNote, formatScore } from './sampleAnalysis.js'
import './results.css'

const SCORE_TICKS = [0, 0.25, 0.5, 0.75, 1]

// Card shell shared by every analysis block. Each block is tagged as sample data.
export function ChartCard({ title, subtitle, legend, children, className = '' }) {
  return (
    <Paper variant="outlined" component="section" className={`results-card ${className}`}>
      <header className="results-card-header">
        <div className="results-card-heading">
          <Typography variant="h6" component="h3" className="results-card-title">{title}</Typography>
          {subtitle && (
            <Typography variant="body2" color="text.secondary">{subtitle}</Typography>
          )}
        </div>
        <Chip size="small" variant="outlined" label="Sample data" className="results-sample-chip" />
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

function ModelLegend({ models }) {
  if (models.length < 2) return null
  return (
    <Legend
      items={models.map((model) => ({ key: model.id, label: model.name, color: model.color }))}
      label="Models"
    />
  )
}

function ModelName({ model }) {
  return (
    <span className="results-model-name">
      <span className="results-swatch" style={{ background: model.color }} aria-hidden="true" />
      {model.name}
    </span>
  )
}

// Grouped bars: one group per dimension, one bar per model on a shared 0–100 scale.
// The dimension is marked with its accent color; bars keep the model colors.
// With several models, the last column shows the gap between the best and worst model.
export function ScoreByDimension({ dimensions, models }) {
  const multi = models.length > 1
  return (
    <ChartCard
      title="Score by dimension"
      subtitle={multi
        ? 'Score per dimension (0–100), model vs model. Gap is the distance between the best and worst model.'
        : 'Score per dimension (0–100).'}
      legend={<ModelLegend models={models} />}
    >
      <div
        className={`results-bars${multi ? ' is-multi' : ''}`}
        role="list"
        aria-label="Score by dimension (sample data)"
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
          const high = Math.max(...dimension.values)
          const low = Math.min(...dimension.values)
          return (
            <div
              key={dimension.name}
              className="results-bars-row"
              role="listitem"
              style={dimensionCssVars(dimension.name)}
              aria-label={`${dimension.name}: ${dimension.values
                .map((value, index) => `${models[index].name} ${formatScore(value)}`)
                .join(', ')}${multi ? `; gap ${formatScore(high - low)}` : ''}`}
            >
              <span className="results-bars-label">{dimension.name}</span>
              <div className="results-bars-plot results-bars-group">
                {SCORE_TICKS.slice(1, -1).map((tick) => (
                  <span key={tick} className="results-gridline" style={{ left: `${tick * 100}%` }} aria-hidden="true" />
                ))}
                {dimension.values.map((value, index) => {
                  const model = models[index]
                  const lead = multi && value === high
                  return (
                    <Tooltip
                      key={model.id}
                      title={`${model.name} · ${dimension.name}: ${formatScore(value)}/100`}
                      placement="top"
                    >
                      <div className="results-bar-line">
                        <span className="results-bar" style={{ width: `${value * 100}%`, background: model.color }} />
                        <span className={`results-bar-value results-num${lead ? ' is-lead' : ''}`}>
                          {formatScore(value)}
                        </span>
                      </div>
                    </Tooltip>
                  )
                })}
              </div>
              {multi && <span className="results-bars-end results-num">{formatScore(high - low)}</span>}
            </div>
          )
        })}
      </div>
    </ChartCard>
  )
}

export function KeyFindings({ findings }) {
  return (
    <ChartCard title="Key findings" subtitle="What stands out in this evaluation." className="results-findings">
      <ul className="results-findings-list">
        {findings.map((finding) => (
          <li key={finding}>{finding}</li>
        ))}
      </ul>
    </ChartCard>
  )
}

export function StrengthsWeaknesses({ models }) {
  return (
    <ChartCard
      title="Strengths and weaknesses"
      subtitle="Each model's strongest and weakest dimension, and what that means in practice."
    >
      <div className={`results-sw-grid${models.length > 1 ? ' is-multi' : ''}`}>
        {models.map((model) => (
          <article key={model.id} className="results-sw-model">
            <header className="results-sw-header">
              <ModelName model={model} />
              <span className="results-sw-overall">
                Overall <strong className="results-num">{formatScore(model.overall)}</strong>
              </span>
            </header>
            <SwList kind="strong" label="Strongest" items={model.strengths} />
            {model.weaknesses.length > 0 && <SwList kind="weak" label="Weakest" items={model.weaknesses} />}
          </article>
        ))}
      </div>
    </ChartCard>
  )
}

function SwList({ kind, label, items }) {
  return (
    <div className={`results-sw-group is-${kind}`}>
      <p className="results-sw-label">
        <span className="results-sw-mark" aria-hidden="true">{kind === 'strong' ? '+' : '−'}</span>
        {label}
      </p>
      <ul className="results-sw-list">
        {items.map((item) => (
          <li key={item.name} style={dimensionCssVars(item.name)}>
            <span className="results-sw-dimension">
              {item.name}
              <span className="results-num">{formatScore(item.value)}</span>
            </span>
            <span className="results-sw-note">{dimensionNote(item.name, kind)}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

const REPORT_CONTENTS = [
  {
    title: 'Score by dimension',
    description: 'Scores per dimension for every model, side by side.',
    icon: BarChartOutlined,
  },
  {
    title: 'Per-test results',
    description: 'Each test with its score, items run and representative answers.',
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

// Featured near the top of the page: what the downloadable report will contain.
export function ReportFeature({ subject }) {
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
            {subject
              ? `One document with the full analysis of “${subject}”, ready to share or archive.`
              : 'One document with the full analysis of an evaluation, ready to share or archive.'}
          </Typography>
        </div>
        <div className="results-report-action">
          <Tooltip title="Coming soon">
            <span>
              <Button variant="contained" startIcon={<FileDownloadOutlined />} disabled>
                Download report
              </Button>
            </span>
          </Tooltip>
          <span className="results-report-soon">Coming soon</span>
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
