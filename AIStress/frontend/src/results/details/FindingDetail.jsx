// Side panel of a key finding: its full text, model, dimension and test, the possible
// explanation written by the analysis, how findings are chosen, and its sources.

import { DraftChip, SampleBadge } from '../Badges.jsx'
import { getDimensionColors } from '../../dimensionColors.js'
import { FINDINGS_HELP } from '../explanations.js'
import { DimensionChips, ModelName } from '../ResultsCharts.jsx'
import { DetailHeader, DetailSection, DimensionButton, SourceList } from './DetailParts.jsx'

export default function FindingDetail({ finding, section, sample, onGoToDimension }) {
  const comparison = !finding.model && !sample
  const dimensionLabel = finding.dimension
    ? (getDimensionColors(finding.dimension).key ? getDimensionColors(finding.dimension).label : finding.dimension)
    : null
  const testKey = finding.testKey && !['DIM', 'XCUT'].includes(finding.testKey) ? finding.testKey : null

  return (
    <>
      <DetailHeader eyebrow={comparison ? 'Model vs model finding' : 'Key finding'} title={finding.text}>
        {finding.model && <ModelName model={finding.model} />}
        {dimensionLabel && <DimensionChips names={[section?.name ?? dimensionLabel]} />}
        {testKey && <span className="tone-badge tone-neutral">{testKey}</span>}
        {finding.draft && <DraftChip />}
        {sample && <SampleBadge />}
      </DetailHeader>

      {finding.explanation && (
        <DetailSection title="Possible explanation">
          <p className="rx-text">{finding.explanation}</p>
        </DetailSection>
      )}

      <DetailSection title="How findings are chosen">
        <p className="rx-text">{FINDINGS_HELP}</p>
        {finding.draft && (
          <p className="rx-text">This finding comes from a test that is still a draft in the catalog: read it as provisional.</p>
        )}
        {sample && (
          <p className="rx-text is-muted">In this preview the findings are written from the sample scores.</p>
        )}
      </DetailSection>

      {!sample && (
        <DetailSection title="Sources">
          <SourceList sources={finding.sources} />
        </DetailSection>
      )}

      {section && onGoToDimension && (
        <DimensionButton name={section.name} onClick={() => onGoToDimension(section.key)} />
      )}
    </>
  )
}
