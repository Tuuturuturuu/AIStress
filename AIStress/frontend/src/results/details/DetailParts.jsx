// Building blocks shared by the four side panels (MetricDetail, FindingDetail,
// ProfileDetail and UseCaseDetail):
//
//   DetailHeader      small label above + title + optional chips below it
//   DetailSection     a titled block of the panel ("What it measures", "Sources"…)
//   SourceList        list of citations with links
//   DimensionButton   "Open <dimension> in the Dimensions tab"
//   ScoreList         the 0–100 score of every model in one dimension

import { Button } from '@mui/material'
import ArrowForwardRounded from '@mui/icons-material/ArrowForwardRounded'
import { BestMark } from '../Badges.jsx'
import { formatInterval, formatScore } from '../format.js'

const isNumber = (value) => typeof value === 'number' && Number.isFinite(value)

export function DetailHeader({ eyebrow, title, children }) {
  return (
    <header className="rx-header">
      <p className="rx-eyebrow">{eyebrow}</p>
      <h2 className="rx-title" id="results-detail-title">{title}</h2>
      {children && <div className="rx-chips">{children}</div>}
    </header>
  )
}

export function DetailSection({ title, children }) {
  return (
    <section className="rx-section">
      <h3 className="rx-section-title">{title}</h3>
      {children}
    </section>
  )
}

// sources: [{ key, short, url }]
export function SourceList({ sources }) {
  if (!sources?.length) return <p className="rx-text is-muted">No sources listed.</p>
  return (
    <ul className="rx-sources">
      {sources.map((source) => (
        <li key={source.key ?? source.short}>
          {source.url
            ? <a href={source.url} target="_blank" rel="noreferrer">{source.short}</a>
            : source.short}
        </li>
      ))}
    </ul>
  )
}

export function DimensionButton({ name, onClick }) {
  if (!onClick) return null
  return (
    <Button variant="outlined" color="inherit" size="small" endIcon={<ArrowForwardRounded />} onClick={onClick} className="rx-dimension-button">
      Open {name} in Dimensions
    </Button>
  )
}

// dimension: { values, ci, best } of the view model (scores on the 0–1 scale).
export function ScoreList({ dimension, models }) {
  if (!dimension) return null
  return (
    <ul className="rx-scores">
      {models.map((model, index) => {
        const value = dimension.values[index]
        const ci = dimension.ci?.[index]
        return (
          <li key={model.id}>
            <span className="results-model-name">
              <span className="results-swatch" style={{ background: model.color }} aria-hidden="true" />
              {model.name}
            </span>
            <span className="rx-score-value">
              {isNumber(value) ? (
                <>
                  <strong className="results-num">{formatScore(value)}</strong>
                  <span className="rx-unit">/100</span>
                  {ci && <span className="rx-ci results-num">95% CI {formatInterval({ low: ci[0], high: ci[1] }, 'score')}</span>}
                </>
              ) : <span className="rx-unit">No score</span>}
              {dimension.best?.modelIndex === index && models.length > 1 && <BestMark />}
            </span>
          </li>
        )
      })}
    </ul>
  )
}
