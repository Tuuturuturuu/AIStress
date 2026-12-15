// Guest preview (logged-out visitors), with the same structure as the real pages and
// illustrative data from sampleAnalysis.js:
//
//   GuestResultsList     /results          a list with one sample evaluation + what the
//                                           downloadable report contains
//   GuestResultsDetail   /results/sample   the same header and tabs as a real evaluation,
//                                           labeled "Sample data"; downloads say "Log in"
//   any other /results/:batchId            a message asking to log in

import { useMemo } from 'react'
import { Link as RouterLink } from 'react-router-dom'
import { Alert, Button } from '@mui/material'
import InsightsOutlined from '@mui/icons-material/InsightsOutlined'
import AnalysisTabs from './AnalysisTabs.jsx'
import DownloadMenu from './DownloadMenu.jsx'
import EvaluationHeader from './EvaluationHeader.jsx'
import { ReportFeature } from './ResultsCharts.jsx'
import ResultsTable from './ResultsTable.jsx'
import { SAMPLE_BATCH, buildSampleAnalysis } from './sampleAnalysis.js'

function PreviewBanner({ text }) {
  return (
    <div className="preview-banner" role="note">
      <InsightsOutlined className="preview-banner-icon" fontSize="small" aria-hidden="true" />
      <div>
        <p className="preview-banner-title">Preview with sample data</p>
        <p className="preview-banner-text">{text}</p>
      </div>
    </div>
  )
}

export function GuestResultsList() {
  return (
    <>
      <PreviewBanner text="This list shows one sample evaluation with illustrative values. Open it to see what the results of an evaluation include. Log in to see your own evaluations." />
      <ResultsTable batches={[SAMPLE_BATCH]} sample />
      <div className="rl-guest-report">
        <ReportFeature />
      </div>
    </>
  )
}

export function GuestResultsDetail({ batchId }) {
  // Same fields as the real view model (analysisModel.js buildViewModel).
  const view = useMemo(() => {
    const sample = buildSampleAnalysis()
    return {
      sample: true,
      models: sample.models,
      profiles: sample.models,
      dimensions: sample.dimensions,
      useContexts: sample.useContexts,
      sections: sample.sections,
      sampleFindings: sample.findings,
      modelFindings: [],
      comparisonFindings: [],
    }
  }, [])

  if (batchId !== SAMPLE_BATCH.batch_id) {
    return (
      <Alert
        severity="info"
        action={<Button component={RouterLink} to="/login" color="inherit" size="small">Log in</Button>}
      >
        Log in to see the results of this evaluation, or open the <RouterLink to="/results/sample">sample evaluation</RouterLink>.
      </Alert>
    )
  }

  return (
    <>
      <EvaluationHeader
        batch={SAMPLE_BATCH}
        sample
        actions={<DownloadMenu batch={SAMPLE_BATCH} multiModel sample />}
      />
      <PreviewBanner text="The charts below use illustrative values to show what this page includes. Log in to see the analysis of your own evaluations." />
      <AnalysisTabs view={view} batch={SAMPLE_BATCH} />
    </>
  )
}
