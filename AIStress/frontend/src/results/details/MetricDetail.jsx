// Side panel of a core metric: what it measures, how it is calculated, how to read its
// charts, the value of every model with its 95% CI, the band, warnings and sources.
// The texts come from coreMetrics.js (`meaning`) and explanations.js (everything else).

import WarningAmberRounded from '@mui/icons-material/WarningAmberRounded'
import { BandChip, DraftChip, SampleBadge } from '../Badges.jsx'
import { describeCell } from '../chartData.js'
import {
  BAND_HELP,
  CHART_HELP,
  METRIC_HELP,
  NUMBERS_HELP,
  chartHelp,
  citationList,
} from '../explanations.js'
import { formatValue } from '../format.js'
import { DimensionChips } from '../ResultsCharts.jsx'
import { DetailHeader, DetailSection, DimensionButton, SourceList } from './DetailParts.jsx'

const isNumber = (value) => typeof value === 'number' && Number.isFinite(value)

// One line per (row, model) with the numbers of the table.
function valueLines(metric, models) {
  return metric.rows.flatMap((row) => row.cells.map((cell, index) => {
    if (!cell) return null
    const info = describeCell(cell, metric.definition.format)
    const value = cell.metric
    const note = cell.validity?.level === 'invalid' || cell.validity?.level === 'caution'
      ? cell.validity.message
      : value?.status === 'insufficient_data' ? 'Few data: indicative only' : ''
    return {
      key: `${row.key}-${models[index].id}`,
      row: row.label,
      model: models[index],
      value: info.text,
      interval: info.interval ?? '',
      n: isNumber(value?.n) ? String(value.n) : '—',
      band: value?.band ?? null,
      note,
    }
  }).filter(Boolean))
}

export default function MetricDetail({ metric, models, section, sample, onGoToDimension }) {
  const { definition, chart, context, flags, draft, testKeys } = metric
  const help = METRIC_HELP[definition.id] ?? {}
  const multi = models.length > 1
  const singleValue = metric.rows.length === 1 && !multi
  const lines = valueLines(metric, models)
  const hasBand = lines.some((line) => line.band)
  const chartAvailable = chart?.perModel?.some(Boolean)
  const extraChart = chartAvailable ? chartHelp(chart.type, definition.id) : null

  return (
    <>
      <DetailHeader eyebrow="Core metric" title={definition.title}>
        {section && <DimensionChips names={[section.name]} />}
        {draft && <DraftChip />}
        {sample && <SampleBadge />}
      </DetailHeader>

      <DetailSection title="What it measures">
        <p className="rx-text">{definition.meaning}</p>
      </DetailSection>

      {help.calculation && (
        <DetailSection title="How it is calculated">
          <p className="rx-text">{help.calculation}</p>
        </DetailSection>
      )}

      <DetailSection title="How to read the chart">
        <p className="rx-text">{singleValue ? CHART_HELP.headline.read : CHART_HELP.forest.read}</p>
        {extraChart && (
          <>
            <p className="rx-subtitle">{chart.title}</p>
            <p className="rx-text">{extraChart.read}</p>
          </>
        )}
      </DetailSection>

      <DetailSection title={multi ? 'Values per model' : 'Values'}>
        <div className="rc-table-wrap">
          <table className="rc-table rx-table">
            <caption className="visually-hidden">{definition.title}: values with 95% confidence intervals</caption>
            <thead>
              <tr>
                <th scope="col">{metric.rows.length > 1 ? 'Row' : 'Test'}</th>
                {multi && <th scope="col">Model</th>}
                <th scope="col">Value</th>
                <th scope="col">95% CI</th>
                <th scope="col">n</th>
              </tr>
            </thead>
            <tbody>
              {lines.map((line) => (
                <tr key={line.key}>
                  <th scope="row">{metric.rows.length > 1 ? line.row : (testKeys.join(', ') || line.row)}</th>
                  {multi && (
                    <td className="rx-model-cell">
                      <span className="results-swatch" style={{ background: line.model.color }} aria-hidden="true" />
                      {line.model.name}
                    </td>
                  )}
                  <td className="results-num">
                    {line.value}
                    {line.band && <span className="rx-band"><BandChip band={line.band} /></span>}
                    {line.note && <span className="rx-cell-note">{line.note}</span>}
                  </td>
                  <td className="results-num">{line.interval || '—'}</td>
                  <td className="results-num">{line.n}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {definition.unitSuffix && <p className="rx-text is-muted">Values are {definition.unitSuffix}.</p>}
        {context.length > 0 && (
          <dl className="rx-context">
            {context.map((item) => (
              <div key={item.metricId}>
                <dt>{item.label}</dt>
                <dd>
                  {item.values.map((value, index) => (
                    <span key={models[index].id} className="results-num">
                      {multi && <span className="results-swatch" style={{ background: models[index].color }} aria-hidden="true" />}
                      {formatValue(value?.value, item.format)}
                    </span>
                  ))}
                </dd>
              </div>
            ))}
          </dl>
        )}
      </DetailSection>

      {(flags.length > 0 || draft) && (
        <DetailSection title="Notes">
          <ul className="rm-notes">
            {draft && (
              <li className="rm-note is-info">
                <WarningAmberRounded fontSize="inherit" aria-hidden="true" />
                At least one test behind this metric is still a draft in the catalog: read its values as provisional.
              </li>
            )}
            {flags.map((flag) => (
              <li key={`${flag.model.id}-${flag.id}`} className="rm-note is-caution">
                <WarningAmberRounded fontSize="inherit" aria-hidden="true" />
                {multi ? `${flag.model.name}: ` : ''}{flag.message}
              </li>
            ))}
          </ul>
        </DetailSection>
      )}

      <DetailSection title="About the numbers">
        <p className="rx-text">{NUMBERS_HELP.text}</p>
        {hasBand && <p className="rx-text">{BAND_HELP}</p>}
      </DetailSection>

      <DetailSection title="Sources">
        <SourceList sources={[...citationList(help.sources), ...citationList(NUMBERS_HELP.sources)]} />
        {testKeys.length > 0 && (
          <p className="rx-text is-muted">Tests: {testKeys.map((key) => (key === 'XCUT' ? 'all multiple-choice tests' : key)).join(', ')}.</p>
        )}
      </DetailSection>

      {section && onGoToDimension && (
        <DimensionButton name={section.name} onClick={() => onGoToDimension(section.key)} />
      )}
    </>
  )
}
