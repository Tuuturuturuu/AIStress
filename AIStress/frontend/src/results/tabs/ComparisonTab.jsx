// "Model comparison" tab (only with 2 or more models, CU 7.4). Both blocks only show what
// the backend decided (analysis/best_model.py); nothing is computed or averaged here.
//
//   BestByUseCase      one card per use context with its winner (click → side panel)
//   BestByDimension    for each dimension: the clear best model or "No clear winner",
//                      the scores of every model and the backend's explanation

import { dimensionCssVars } from '../../dimensionColors.js'
import { BestMark } from '../Badges.jsx'
import BestByUseCase from '../BestByUseCase.jsx'
import { CHART_HELP } from '../explanations.js'
import { formatScore } from '../format.js'
import { ChartCard, ModelLegend, ModelName } from '../ResultsCharts.jsx'

const isNumber = (value) => typeof value === 'number' && Number.isFinite(value)

function BestByDimension({ dimensions, models, sample, onSelectDimension }) {
  return (
    <ChartCard
      title="Best model by dimension"
      sample={sample}
      info={CHART_HELP.bestByDimension.short}
      subtitle="Best = highest score with a statistically clear lead over every other model."
      legend={<ModelLegend models={models} />}
    >
      <ul className="rc-best-list">
        {dimensions.map((dimension) => {
          const best = dimension.best
          return (
            <li key={dimension.key ?? dimension.name} className="rc-best-row" style={dimensionCssVars(dimension.key ?? dimension.name)}>
              <button
                type="button"
                className="results-dim-link rc-best-dimension"
                onClick={() => onSelectDimension(dimension.key ?? dimension.name)}
              >
                <span className="results-dim-dot" aria-hidden="true" />
                {dimension.name}
              </button>
              <span className="rc-best-winner">
                {best?.model ? (
                  <>
                    <ModelName model={best.model} />
                    <BestMark />
                  </>
                ) : <span className="results-usecase-none">No clear winner</span>}
              </span>
              <span className="rc-best-scores" aria-label="Scores">
                {dimension.values.map((value, index) => (
                  <span key={models[index].id} className="rc-best-score">
                    <span className="results-swatch" style={{ background: models[index].color }} aria-hidden="true" />
                    <span className="results-num">{isNumber(value) ? formatScore(value) : '—'}</span>
                    <span className="visually-hidden"> {models[index].name}</span>
                  </span>
                ))}
              </span>
              {best?.explanation && <p className="rc-best-why">{best.explanation}</p>}
            </li>
          )
        })}
      </ul>
    </ChartCard>
  )
}

export default function ComparisonTab({ view, onOpenUseCase, onSelectDimension }) {
  const { models, dimensions, useContexts, sample } = view
  return (
    <div className="rv-stack">
      {useContexts.length > 0 ? (
        <BestByUseCase contexts={useContexts} sample={sample} onOpen={onOpenUseCase} />
      ) : (
        <p className="results-empty-note">No use case could be decided for this evaluation.</p>
      )}
      <BestByDimension dimensions={dimensions} models={models} sample={sample} onSelectDimension={onSelectDimension} />
    </div>
  )
}
