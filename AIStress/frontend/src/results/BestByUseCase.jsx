// "Best model by use case" (CU 7.4): one compact card per use context.
//
// Each card shows the context, its dimensions, the winner (with the model color) or
// "No clear winner", and the plain explanation the API wrote. The decision is made by
// the backend (app/analysis/best_model.py, contexts in app/analysis/use_contexts.py):
// a context goes to the model that is the clear "Best" in more of its dimensions than any
// other model. Nothing is averaged and there is no combined score. The section is only
// drawn with 2 or more models (the caller passes an empty list otherwise).

import { dimensionCssVars } from '../dimensionColors.js'
import { BestMark } from './DimensionSections.jsx'
import { ChartCard } from './ResultsCharts.jsx'

function UseCaseCard({ context }) {
  const { winner } = context
  const total = context.dimensions.length
  return (
    <li
      className="results-usecase"
      style={winner ? { '--winner': winner.color } : undefined}
      aria-label={`${context.title}: ${winner ? `best model ${winner.name}` : 'no clear winner'}`}
    >
      <h4 className="results-usecase-title">{context.title}</h4>
      {context.description && <p className="results-usecase-description">{context.description}</p>}
      <ul className="results-usecase-dims" aria-label="Dimensions">
        {context.dimensions.map((dimension) => {
          const off = dimension.status === 'not_evaluated'
          return (
            <li
              key={dimension.key}
              className={`results-dim-chip${off ? ' is-off' : ''}`}
              style={dimensionCssVars(dimension.key)}
              title={off ? 'Not evaluated in this run' : undefined}
            >
              <span className="results-dim-dot" aria-hidden="true" />
              {dimension.name}
              {off && <span className="visually-hidden"> (not evaluated)</span>}
            </li>
          )
        })}
      </ul>
      <div className="results-usecase-winner">
        {winner ? (
          <>
            <span className="results-model-name">
              <span className="results-swatch" style={{ background: winner.color }} aria-hidden="true" />
              {winner.name}
            </span>
            <BestMark>{context.winCount ? `Best in ${context.winCount} of ${total}` : 'Best'}</BestMark>
          </>
        ) : (
          <span className="results-usecase-none">No clear winner</span>
        )}
      </div>
      {context.explanation && <p className="results-usecase-why">{context.explanation}</p>}
    </li>
  )
}

export default function BestByUseCase({ contexts, sample = false }) {
  if (!contexts?.length) return null
  return (
    <ChartCard
      title="Best model by use case"
      titleId="results-usecases-title"
      sample={sample}
      subtitle="A use case goes to the model that is Best in more of its dimensions than any other model. Best = highest score with a statistically clear lead. Ties mean no clear winner; scores are never averaged."
    >
      <ul className="results-usecases-grid">
        {contexts.map((context) => <UseCaseCard key={context.key} context={context} />)}
      </ul>
    </ChartCard>
  )
}
