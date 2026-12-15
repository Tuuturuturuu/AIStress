// Header of one evaluation's results, visible above every tab: "← All results", the
// evaluation name, date, mode, number of tests, badges (synthetic, partial run, sample
// data), when the analysis was computed, the models with their chart colors, and the
// actions on the right (the Download menu and "Open run details").

import { Link as RouterLink } from 'react-router-dom'
import ArrowBackRounded from '@mui/icons-material/ArrowBackRounded'
import { formatDateTime, modeLabels } from '../evaluations/statusLabels.js'
import { MODE_TONES } from '../tones.js'
import { ModelChips, PartialBadge, SampleBadge, SyntheticBadge } from './Badges.jsx'
import { batchLabel, batchModels, isPartialBatch, isSyntheticBatch } from './batchInfo.js'
import { formatDate } from './format.js'

export default function EvaluationHeader({ batch, sample = false, computedAt = null, actions = null }) {
  const tests = batch.tests?.length ?? 0
  return (
    <header className="rh-header">
      <RouterLink to="/results" className="rh-back">
        <ArrowBackRounded fontSize="inherit" aria-hidden="true" />
        All results
      </RouterLink>
      <div className="rh-main">
        <div className="rh-title-block">
          <h1 className="rh-title">{batchLabel(batch)}</h1>
          <div className="rh-meta">
            <span>{formatDateTime(batch.created_at)}</span>
            <span className={`tone-badge tone-${MODE_TONES[batch.mode] ?? 'neutral'}`}>
              {modeLabels[batch.mode] ?? batch.mode} mode
            </span>
            <span>{tests} {tests === 1 ? 'test' : 'tests'}</span>
            {isSyntheticBatch(batch) && <SyntheticBadge />}
            {isPartialBatch(batch) && <PartialBadge />}
            {sample && <SampleBadge />}
            {computedAt && <span className="rh-computed">Analysis computed {formatDate(computedAt)}</span>}
          </div>
          <ModelChips models={batchModels(batch)} />
        </div>
        {actions && <div className="rh-actions">{actions}</div>}
      </div>
    </header>
  )
}
