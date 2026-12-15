// "Dimensions" tab: the 3 core metrics of one dimension at a time (no long scroll).
//
//   left   a vertical list of the dimensions (MUI Tabs), each with its score per model;
//          on narrow screens it becomes a horizontal, scrollable row
//   right  the selected dimension (DimensionPanel): score per model with its CI and the
//          "Best" mark, its tests, validity notes and the core metric cards
//
// The selected dimension lives in the URL (?tab=dimensions&dim=<key>), so other tabs can
// jump here. The test filter (CU 6.5) keeps only the dimensions and cards of one test.

import { useMemo, useState } from 'react'
import { FormControl, InputLabel, MenuItem, Select, Tab, Tabs, useMediaQuery } from '@mui/material'
import WarningAmberRounded from '@mui/icons-material/WarningAmberRounded'
import { dimensionCssVars } from '../../dimensionColors.js'
import { BestMark, DraftChip } from '../Badges.jsx'
import CoreMetricCard from '../CoreMetricCard.jsx'
import { formatInterval, formatScore } from '../format.js'

const isNumber = (value) => typeof value === 'number' && Number.isFinite(value)

// Dimension keys can contain spaces in the guest preview; ids cannot.
const idOf = (key) => String(key).replace(/[^a-zA-Z0-9_-]+/g, '-')

export default function DimensionsTab({ sections, models, selectedKey, onSelect, onOpenMetric }) {
  const [test, setTest] = useState('all')
  // noSsr: read the screen width on the first render, so the list does not start
  // horizontal and then switch (MUI would keep the old indicator size).
  const wide = useMediaQuery('(min-width: 900px)', { noSsr: true })

  // Every test of the batch, for the test filter.
  const tests = useMemo(() => {
    const seen = new Map()
    for (const section of sections) for (const item of section.tests) seen.set(item.key, item)
    return [...seen.values()].sort((a, b) => a.key.localeCompare(b.key))
  }, [sections])

  const matching = test === 'all'
    ? sections
    : sections.filter((section) => section.tests.some((item) => item.key === test))
  const current = matching.find((section) => section.key === selectedKey) ?? matching[0] ?? null
  const shown = current && test !== 'all'
    ? { ...current, metrics: current.metrics.filter((metric) => metric.testKeys.includes(test)) }
    : current

  return (
    <section className="rd-tab" aria-label="Dimensions">
      <div className="rd-toolbar">
        <p className="rd-intro">
          Three core metrics per dimension. Pick a dimension on the {wide ? 'left' : 'list above'}; every other metric is in the analysis download.
        </p>
        <FormControl size="small" className="rd-test-filter">
          <InputLabel id="rd-test-label">Test</InputLabel>
          <Select labelId="rd-test-label" label="Test" value={test} onChange={(event) => setTest(event.target.value)}>
            <MenuItem value="all">All tests</MenuItem>
            {tests.map((item) => (
              <MenuItem key={item.key} value={item.key}>{item.key} · {item.name}</MenuItem>
            ))}
          </Select>
        </FormControl>
      </div>

      {!current ? (
        <p className="results-empty-note">No dimension matches this filter.</p>
      ) : (
        <div className="rd-layout">
          <Tabs
            orientation={wide ? 'vertical' : 'horizontal'}
            variant="scrollable"
            scrollButtons={false}
            value={current.key}
            onChange={(_, key) => onSelect(key)}
            aria-label="Dimension"
            className="rd-nav"
          >
            {matching.map((section) => (
              <Tab
                key={section.key}
                value={section.key}
                id={`rd-tab-${idOf(section.key)}`}
                aria-controls={`rd-panel-${idOf(section.key)}`}
                className="rd-nav-item"
                style={dimensionCssVars(section.key)}
                label={<DimensionTabLabel section={section} models={models} />}
              />
            ))}
          </Tabs>
          <div
            role="tabpanel"
            id={`rd-panel-${idOf(current.key)}`}
            aria-labelledby={`rd-tab-${idOf(current.key)}`}
            className="rd-panel"
          >
            <DimensionPanel section={shown} models={models} testFilter={test} onOpenMetric={onOpenMetric} />
          </div>
        </div>
      )}
    </section>
  )
}

// Name of the dimension and a compact score per model (colored square + number).
function DimensionTabLabel({ section, models }) {
  const multi = models.length > 1
  return (
    <span className="rd-nav-label">
      <span className="rd-nav-name">
        <span className="results-dim-dot" aria-hidden="true" />
        {section.name}
      </span>
      <span className="rd-nav-scores">
        {section.scores.map((score, index) => (
          <span key={models[index].id} className={`rd-nav-score${score.best ? ' is-best' : ''}`}>
            {multi && <span className="results-swatch" style={{ background: models[index].color }} aria-hidden="true" />}
            <span className="results-num">{isNumber(score.value) ? formatScore(score.value) : '—'}</span>
            <span className="visually-hidden">{multi ? ` ${models[index].name}` : ''}{score.best ? ', best' : ''}</span>
          </span>
        ))}
      </span>
    </span>
  )
}

// --------------------------------------------------------------------------- one dimension

function DimensionPanel({ section, models, testFilter, onOpenMetric }) {
  const multi = models.length > 1
  return (
    <article className="rd-dimension" style={dimensionCssVars(section.key)}>
      <header className="rd-dimension-head">
        <h3 className="rd-dimension-name">
          <span className="results-dim-dot" aria-hidden="true" />
          {section.name}
        </h3>
        <span className="rm-section-scores">
          {section.scores.map((score, index) => (
            <span key={models[index].id} className="rm-section-score">
              {multi && <span className="results-swatch" style={{ background: models[index].color }} aria-hidden="true" />}
              {isNumber(score.value) ? (
                <>
                  <strong className="results-num">{formatScore(score.value)}</strong>
                  {score.ci && <span className="rm-section-ci results-num">{formatInterval({ low: score.ci[0], high: score.ci[1] }, 'score')}</span>}
                  <span className="visually-hidden">{multi ? ` ${models[index].name}` : ''} out of 100</span>
                  {score.best && <BestMark />}
                </>
              ) : (
                <span className="rm-section-noscore">No score</span>
              )}
            </span>
          ))}
        </span>
      </header>

      <ul className="rm-section-tests" aria-label="Tests in this dimension">
        {section.tests.map((item) => (
          <li key={item.key} className={testFilter === item.key ? 'is-selected' : ''}>
            <span className="rm-test-key">{item.key}</span> {item.name}
            {item.draft && <DraftChip />}
          </li>
        ))}
      </ul>

      {section.scores.some((score) => score.note) && (
        <ul className="rm-notes">
          {section.scores.map((score, index) => (score.note ? (
            <li key={models[index].id} className="rm-note is-invalid">
              <WarningAmberRounded fontSize="inherit" aria-hidden="true" />
              {multi ? `${models[index].name}: ` : ''}{score.note}
            </li>
          ) : null))}
        </ul>
      )}
      {section.notes.length > 0 && (
        <ul className="rm-notes" aria-label="Validity notes">
          {section.notes.map((note) => (
            <li key={note.key} className={`rm-note is-${note.level}`}>
              <WarningAmberRounded fontSize="inherit" aria-hidden="true" />
              {note.text}
            </li>
          ))}
        </ul>
      )}

      {section.metrics.length === 0 ? (
        <p className="results-empty-note">The tests behind this dimension’s core metrics were not run in this evaluation.</p>
      ) : (
        <div className="rm-cards">
          {section.metrics.map((metric) => (
            <CoreMetricCard
              key={metric.definition.id}
              metric={metric}
              models={models}
              onOpen={() => onOpenMetric(metric, section)}
            />
          ))}
        </div>
      )}
    </article>
  )
}
