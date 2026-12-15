// The table of the results list: one row per evaluation with its name and date, models
// (with their chart colors), mode, number of tests and analysis status. Clicking a row
// (or its name, which is a real link for the keyboard) opens /results/:batchId.
// Used by ResultsList.jsx (your evaluations) and GuestResults.jsx (the sample one).
// On phones the Mode, Tests and Analysis columns move under the name (see results.css).

import { Link as RouterLink, useNavigate } from 'react-router-dom'
import { Paper, Table, TableBody, TableCell, TableContainer, TableHead, TableRow } from '@mui/material'
import ChevronRightRounded from '@mui/icons-material/ChevronRightRounded'
import { formatDateTime, modeLabels } from '../evaluations/statusLabels.js'
import { MODE_TONES } from '../tones.js'
import { AnalysisStatusBadge, ModelChips, PartialBadge, SampleBadge, SyntheticBadge } from './Badges.jsx'
import { batchLabel, batchModels, isPartialBatch, isSyntheticBatch } from './batchInfo.js'

function ModeBadge({ mode }) {
  return <span className={`tone-badge tone-${MODE_TONES[mode] ?? 'neutral'}`}>{modeLabels[mode] ?? mode}</span>
}

export default function ResultsTable({ batches, sample = false }) {
  const navigate = useNavigate()
  const open = (batch) => (event) => {
    // The name link navigates by itself; badges with tooltips are not a click on the row.
    if (event.target.closest('a, [tabindex]')) return
    navigate(`/results/${batch.batch_id}`)
  }

  return (
    <TableContainer component={Paper} variant="outlined" className="rl-table">
      <Table aria-label={sample ? 'Sample evaluation' : 'Your evaluations'}>
        <TableHead>
          <TableRow>
            <TableCell>Evaluation</TableCell>
            <TableCell>Models</TableCell>
            <TableCell className="rl-col-wide">Mode</TableCell>
            <TableCell className="rl-col-wide" align="right">Tests</TableCell>
            <TableCell className="rl-col-wide">Analysis</TableCell>
            <TableCell className="rl-col-chevron"><span className="visually-hidden">Open</span></TableCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {batches.map((batch) => {
            const tests = batch.tests?.length ?? 0
            return (
              <TableRow key={batch.batch_id} hover className="rl-row" onClick={open(batch)}>
                <TableCell className="rl-name-cell">
                  <RouterLink to={`/results/${batch.batch_id}`} className="rl-name">
                    {batchLabel(batch)}
                  </RouterLink>
                  <span className="rl-date">{formatDateTime(batch.created_at)}</span>
                  <span className="rl-badges">
                    {sample && <SampleBadge />}
                    {isSyntheticBatch(batch) && <SyntheticBadge />}
                    {isPartialBatch(batch) && <PartialBadge />}
                  </span>
                  {/* Phones only: the columns hidden on narrow screens. */}
                  <span className="rl-inline-meta">
                    <ModeBadge mode={batch.mode} />
                    <span>{tests} {tests === 1 ? 'test' : 'tests'}</span>
                    {!sample && <AnalysisStatusBadge status={batch.analysis_status} />}
                  </span>
                </TableCell>
                <TableCell><ModelChips models={batchModels(batch)} /></TableCell>
                <TableCell className="rl-col-wide"><ModeBadge mode={batch.mode} /></TableCell>
                <TableCell className="rl-col-wide results-num" align="right">{tests}</TableCell>
                <TableCell className="rl-col-wide">
                  {sample ? <span className="tone-badge tone-success">Ready</span> : <AnalysisStatusBadge status={batch.analysis_status} />}
                </TableCell>
                <TableCell className="rl-col-chevron" align="right">
                  <ChevronRightRounded fontSize="small" className="rl-chevron" aria-hidden="true" />
                </TableCell>
              </TableRow>
            )
          })}
        </TableBody>
      </Table>
    </TableContainer>
  )
}
