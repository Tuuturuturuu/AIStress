// "Overview" tab: the first thing seen when an evaluation is opened.
//
//   RunFacts            started, finished, tests, executions and dimensions of the run
//   Score by dimension  bars with 95% CIs and "Best" marks
//   Cognitive profile   radar chart
//   Key findings        the top few findings, with a link to the Findings tab
//
// Clicking a dimension in the bars or the radar opens it in the Dimensions tab.

import { Paper, Typography } from '@mui/material'
import { formatDateTime } from '../../evaluations/statusLabels.js'
import { CHART_HELP } from '../explanations.js'
import ProfileRadar from '../ProfileRadar.jsx'
import {
  ChartCard,
  DimensionChips,
  KeyFindingsSummary,
  ModelLegend,
  ScoreByDimension,
} from '../ResultsCharts.jsx'

function RunFacts({ batch, dimensions }) {
  const progress = batch.progress ?? {}
  return (
    <Paper variant="outlined" component="section" className="rv-facts" aria-label="About this run">
      <dl className="results-facts">
        <div className="results-fact">
          <dt>Started</dt>
          <dd>{formatDateTime(batch.started_at ?? batch.created_at)}</dd>
        </div>
        <div className="results-fact">
          <dt>Finished</dt>
          <dd>{formatDateTime(batch.finished_at)}</dd>
        </div>
        <div className="results-fact">
          <dt>Tests</dt>
          <dd>{batch.tests?.length ?? 0}</dd>
        </div>
        <div className="results-fact">
          <dt>Executions</dt>
          <dd>
            {progress.total ?? 0}
            {progress.errors ? (
              <Typography component="span" variant="body2" color="text.secondary">
                ({progress.errors} failed or skipped)
              </Typography>
            ) : null}
          </dd>
        </div>
        {dimensions.length > 0 && (
          <div className="results-fact results-fact-wide">
            <dt>Dimensions</dt>
            <dd><DimensionChips names={dimensions} /></dd>
          </div>
        )}
      </dl>
    </Paper>
  )
}

export default function OverviewTab({ view, batch, onSelectDimension, onOpenFinding, onShowFindings }) {
  const { models, dimensions, sample } = view
  const multi = models.length > 1
  return (
    <div className="rv-stack">
      <RunFacts batch={batch} dimensions={dimensions.map((dimension) => dimension.name)} />
      <div className="results-grid">
        <ScoreByDimension dimensions={dimensions} models={models} sample={sample} onSelectDimension={onSelectDimension} />
        <ChartCard
          title="Cognitive profile"
          sample={sample}
          info={CHART_HELP.radar.short}
          subtitle={multi ? 'The shape of each model’s profile across dimensions.' : 'The shape of the profile across dimensions.'}
          legend={<ModelLegend models={models} />}
        >
          <ProfileRadar dimensions={dimensions} models={models} onSelectDimension={onSelectDimension} />
        </ChartCard>
      </div>
      <KeyFindingsSummary
        sample={sample}
        findings={view.sampleFindings}
        groups={view.modelFindings}
        comparison={view.comparisonFindings}
        onOpen={onOpenFinding}
        onShowAll={onShowFindings}
      />
    </div>
  )
}
