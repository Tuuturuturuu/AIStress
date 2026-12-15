// Side panel of a "Best model by use case" card (CU 7.4): the use case, its winner (or
// "No clear winner"), the explanation written by the backend, and for each of its
// dimensions who is Best there with the scores of every model.

import { Button } from '@mui/material'
import { dimensionCssVars } from '../../dimensionColors.js'
import { BestMark, SampleBadge } from '../Badges.jsx'
import { USE_CASE_HELP } from '../explanations.js'
import { ModelName } from '../ResultsCharts.jsx'
import { DetailHeader, DetailSection, ScoreList } from './DetailParts.jsx'

function statusText(item) {
  if (item.status === 'not_evaluated') return 'Not evaluated in this run'
  if (item.winner) return null
  return 'No clear winner'
}

export default function UseCaseDetail({ context, findDimension, findSection, models, sample, onGoToDimension }) {
  const { winner } = context
  const total = context.dimensions.length
  return (
    <>
      <DetailHeader eyebrow="Best model by use case" title={context.title}>
        {sample && <SampleBadge />}
      </DetailHeader>

      {context.description && (
        <DetailSection title="What the use case needs">
          <p className="rx-text">{context.description}</p>
        </DetailSection>
      )}

      <DetailSection title="Result">
        <p className="rx-winner">
          {winner ? (
            <>
              <ModelName model={winner} />
              <BestMark>{context.winCount ? `Best in ${context.winCount} of ${total}` : 'Best'}</BestMark>
            </>
          ) : <span className="results-usecase-none">No clear winner</span>}
        </p>
        {context.explanation && <p className="rx-text">{context.explanation}</p>}
      </DetailSection>

      <DetailSection title="Its dimensions">
        <ul className="rx-usecase-dims">
          {context.dimensions.map((item) => {
            const dimension = findDimension(item.key, item.name)
            const section = findSection(item.key, item.name)
            const status = statusText(item)
            return (
              <li key={item.key} className="rx-usecase-dim" style={dimensionCssVars(item.key)}>
                <div className="rx-usecase-dim-head">
                  <span className="rx-usecase-dim-name">
                    <span className="results-dim-dot" aria-hidden="true" />
                    {item.name}
                  </span>
                  {item.winner ? (
                    <span className="rx-usecase-dim-best">
                      <ModelName model={item.winner} />
                      <BestMark />
                    </span>
                  ) : <span className="rx-text is-muted">{status}</span>}
                </div>
                {item.status !== 'not_evaluated' && <ScoreList dimension={dimension} models={models} />}
                {section && onGoToDimension && (
                  <Button size="small" color="inherit" onClick={() => onGoToDimension(section.key)} className="rx-inline-link">
                    Open its metrics
                  </Button>
                )}
              </li>
            )
          })}
        </ul>
      </DetailSection>

      <DetailSection title="How the winner is decided">
        <p className="rx-text">{USE_CASE_HELP}</p>
      </DetailSection>
    </>
  )
}
