// Side panel of one strength or weakness of a model: the dimension, the model's score with
// its 95% CI, the finding behind it, what "strength" and "weakness" mean here, and the
// scores of every model in that dimension for context.

import { SampleBadge } from '../Badges.jsx'
import { PROFILE_HELP } from '../explanations.js'
import { formatInterval, formatScore } from '../format.js'
import { DimensionChips, ModelName } from '../ResultsCharts.jsx'
import { dimensionNote } from '../sampleAnalysis.js'
import { DetailHeader, DetailSection, DimensionButton, ScoreList } from './DetailParts.jsx'

export default function ProfileDetail({ item, model, kind, dimension, section, models, sample, onGoToDimension }) {
  const strong = kind === 'strong'
  const eyebrow = item.relative
    ? (strong ? 'Relatively strongest dimension' : 'Relatively weakest dimension')
    : (strong ? 'Strength' : 'Weakness')
  const interval = item.ci ? formatInterval({ low: item.ci[0], high: item.ci[1] }, 'score') : ''

  return (
    <>
      <DetailHeader eyebrow={eyebrow} title={item.name}>
        <ModelName model={model} />
        <DimensionChips names={[item.name]} />
        {sample && <SampleBadge />}
      </DetailHeader>

      <DetailSection title="Score">
        <p className="rx-big-number">
          <strong className="results-num">{formatScore(item.value)}</strong>
          <span className="rx-unit">/100</span>
          {interval && <span className="rx-ci results-num">95% CI {interval}</span>}
        </p>
      </DetailSection>

      <DetailSection title={item.finding ? 'The finding behind it' : 'What it suggests'}>
        <p className="rx-text">{item.finding ?? dimensionNote(item.name, kind)}</p>
      </DetailSection>

      <DetailSection title="What this means">
        <p className="rx-text">{strong ? PROFILE_HELP.strong : PROFILE_HELP.weak} {PROFILE_HELP.own}</p>
        {item.relative && <p className="rx-text">{PROFILE_HELP.relative}</p>}
      </DetailSection>

      {dimension && models.length > 1 && (
        <DetailSection title="Every model in this dimension">
          <ScoreList dimension={dimension} models={models} />
        </DetailSection>
      )}

      {section && onGoToDimension && (
        <DimensionButton name={section.name} onClick={() => onGoToDimension(section.key)} />
      )}
    </>
  )
}
