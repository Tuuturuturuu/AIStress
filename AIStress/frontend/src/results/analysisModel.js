// Adapter: API documents → the "view model" the Results components draw.
//
//   batch analysis (GET …/analysis)                ┐
//   one evaluation view per model (GET …/{eval_id}) ├─► buildViewModel() ─► components
//   batch summary (GET /api/evaluations)            ┘
//
// The per-model answer can be the API "evaluation view" (contract §21: core metrics,
// chart series and test summaries) or a full AnalysisDocument (§8.3, also served at
// …/{eval_id}/document). normalizeEvaluation() turns both into the AnalysisDocument
// layout (tests → metrics/series), which is what coreMetrics.js knows how to read.
//
// The components never read API fields directly: if the backend renames a field, only
// this file changes. There is no overall score anywhere (decision of 15/12/2026): only
// one 0–100 score per dimension.

import { CORE_METRICS, DRAFT_TESTS, findMetric, findSeries, testAnalysis } from './coreMetrics.js'

// Categorical model colors (fixed order, never cycled; checked for color-vision deficiency).
export const MODEL_COLORS = ['#257de0', '#f47230', '#00b894', '#f2a600']

// Catalog order of the dimensions (backend/catalog/dimensions.json).
const DIMENSION_ORDER = [
  'hallucination', 'bias', 'response_patterns', 'working_memory', 'long_term_memory',
  'attention', 'metacognition', 'sentiment', 'safety',
]

const isNumber = (value) => typeof value === 'number' && Number.isFinite(value)

// --------------------------------------------------------------------------- validity

// How trustworthy one test is for one model (contract §2.5 and decision "low validity"):
//   invalid      more than 50 % unreadable answers → no score, a note instead
//   caution      20–50 % unreadable answers → score shown with a warning
//   insufficient too few valid answers to score
export function testValidity(doc, testKey) {
  const test = testAnalysis(doc, testKey)
  if (!test || testKey === 'XCUT') return { level: 'ok' }
  const counts = test.counts ?? {}
  const share = counts.rows ? (counts.invalid ?? 0) / counts.rows : 0
  const percent = Math.round(share * 100)
  const score = test.test_score
  if (score?.reason === 'too_many_invalid_rows' || share > 0.5) {
    return { level: 'invalid', share, message: `Not scored: ${percent}% of the answers could not be read.` }
  }
  if (score?.status === 'insufficient_data') {
    return { level: 'insufficient', share, message: 'Not scored: too few valid answers.' }
  }
  if (score?.flags?.includes('low_validity') || share >= 0.2) {
    return { level: 'caution', share, message: `Read with caution: ${percent}% of the answers could not be read.` }
  }
  return { level: 'ok', share }
}

export function isDraftTest(doc, testKey) {
  const test = testAnalysis(doc, testKey)
  return Boolean(test?.draft) || DRAFT_TESTS.has(testKey)
}

// --------------------------------------------------------------------------- findings

// "efron1979" → "Efron, 1979" when the API sends a bare key without its citation.
function prettySource(key) {
  const match = /^([a-z]+?)(\d{4})$/i.exec(String(key))
  return match ? `${match[1].charAt(0).toUpperCase()}${match[1].slice(1)}, ${match[2]}` : String(key)
}

// Sources arrive resolved ({ key, short, url }) or as bare keys ("bbq") to look up.
function sourceList(items, sources) {
  const list = (items ?? []).map((item) => {
    if (item && typeof item === 'object') return { key: item.key, short: item.short ?? item.key, url: item.url ?? null }
    return { key: item, short: sources?.[item]?.short ?? prettySource(item), url: sources?.[item]?.url ?? null }
  })
  // Two keys can share a citation (bbq dataset and bbq paper): list it once.
  return list.filter((source, index) => list.findIndex((other) => other.short === source.short) === index)
}

// --------------------------------------------------------------------------- normalize

// Evaluation view (§21) → AnalysisDocument layout. A full document is returned as is.
export function normalizeEvaluation(view) {
  if (!view || view.tests) return view
  const tests = {}
  let crossCutting = null
  const ensure = (testKey) => {
    if (testKey === 'XCUT') {
      crossCutting ??= { test_key: 'XCUT', metrics: [], series: [], counts: {} }
      return crossCutting
    }
    tests[testKey] ??= { test_key: testKey, metrics: [], series: [], counts: {} }
    return tests[testKey]
  }
  const dimensions = (view.dimensions ?? []).map((dimension) => {
    for (const test of dimension.tests ?? []) {
      Object.assign(ensure(test.test_key), {
        dimension: dimension.key,
        name: test.name,
        draft: Boolean(test.draft),
        counts: test.counts ?? {},
        test_score: {
          value: isNumber(test.score) ? test.score / 100 : null,
          status: test.status,
          reason: test.reason,
          flags: test.flags ?? [],
        },
      })
    }
    return {
      key: dimension.key,
      name: dimension.name,
      score: {
        value: dimension.score,
        ci: dimension.ci ? { low: dimension.ci[0], high: dimension.ci[1] } : null,
        status: dimension.status,
      },
      coverage: dimension.coverage,
      indicative: dimension.indicative,
      tests: (dimension.tests ?? []).map((test) => test.test_key),
    }
  })
  // Core metric values → metrics of their test (same record as Metric, `metric_id` → `id`).
  const seen = new Set()
  for (const core of view.core_metrics ?? []) {
    for (const value of core.values ?? []) {
      const key = `${value.test_key}|${value.metric_id}|${JSON.stringify(value.breakdown ?? {})}`
      if (seen.has(key)) continue
      seen.add(key)
      const test = ensure(value.test_key)
      test.metrics.push({ ...value, id: value.metric_id })
      if (value.draft_test) test.draft = true
    }
  }
  for (const series of view.series ?? []) ensure(series.test_key).series.push(series)
  return { ...view, tests, cross_cutting: crossCutting, dimensions }
}

function findingView(finding, sources, model = null) {
  return {
    id: finding.id,
    text: finding.text,
    explanation: finding.explanation || '',
    sources: sourceList(finding.sources, sources),
    draft: Boolean(finding.draft_test),
    dimension: finding.dimension,
    testKey: finding.test_key,
    polarity: finding.polarity,
    severity: finding.severity,
    model,
  }
}

// The key findings of a model, in the order the backend ranked them (top 5).
function keyFindings(doc, evaluation, sources, model) {
  const byId = new Map((doc?.findings ?? []).map((finding) => [finding.id, finding]))
  // The batch summary may already carry full findings; the document carries ids.
  const fromSummary = (evaluation?.key_findings ?? []).filter((item) => typeof item === 'object')
  const list = fromSummary.length
    ? fromSummary
    : (doc?.key_findings ?? []).map((id) => byId.get(id)).filter(Boolean)
  return list.map((finding) => findingView(finding, sources, model))
}

// --------------------------------------------------------------------------- core metrics

// One card of a dimension section: rows merged across models.
function metricView(definition, docs, models) {
  const rowsByKey = new Map()
  docs.forEach((doc, modelIndex) => {
    for (const entry of definition.rows(doc)) {
      if (!rowsByKey.has(entry.key)) {
        rowsByKey.set(entry.key, {
          key: entry.key,
          label: entry.label,
          testKey: entry.testKey,
          cells: models.map(() => null),
        })
      }
      rowsByKey.get(entry.key).cells[modelIndex] = {
        metric: entry.metric,
        validity: testValidity(doc, entry.testKey),
      }
    }
  })
  let rows = [...rowsByKey.values()]
  if (definition.sortRows === 'absDesc') {
    // Rank by the largest reliable effect: values with status "insufficient_data" (few
    // answers, often an extreme ±1) must not push real effects out of the top rows.
    const reliable = (cell) => cell?.metric?.status === 'ok' && isNumber(cell.metric.value)
    // If nothing is reliable (typical in quick mode) keep every row: the card still shows
    // the values, drawn hollow and marked "Few data", instead of disappearing.
    const reliableRows = rows.filter((item) => item.cells.some(reliable))
    if (reliableRows.length) rows = reliableRows
    const size = (item) => Math.max(0, ...item.cells.filter(reliable).map((cell) => Math.abs(cell.metric.value)))
    rows.sort((a, b) => size(b) - size(a))
  }
  if (definition.maxRows) rows = rows.slice(0, definition.maxRows)
  if (!rows.length) return null

  const testKeys = [...new Set(rows.map((item) => item.testKey))]
  const draft = testKeys.some((testKey) => docs.some((doc) => testAnalysis(doc, testKey) && isDraftTest(doc, testKey)))

  // Short context numbers under the value ("Recognizes real ones 68%").
  const context = (definition.context ?? []).map((item) => ({
    ...item,
    values: docs.map((doc) => findMetric(doc, item.testKey, item.metricId, item.breakdown ?? {})),
  }))

  // Degenerate-strategy flags of this metric's tests (e.g. n-back "always no match").
  const flags = docs.flatMap((doc, index) =>
    (doc?.flags ?? [])
      .filter((flag) => definition.flags?.includes(flag.id) && testKeys.includes(flag.test_key))
      .map((flag) => ({ ...flag, model: models[index] })),
  )

  const chart = definition.chart
    ? { ...definition.chart, perModel: docs.map((doc) => findSeries(doc, definition.chart.testKey, definition.chart.seriesId)) }
    : null

  return { definition, rows, testKeys, draft, context, flags, chart }
}

// --------------------------------------------------------------------------- dimensions

function dimensionScore(doc, key) {
  const dimension = doc?.dimensions?.find((item) => item.key === key)
  if (!dimension) return null
  // Dimension scores come on the 0–100 scale (contract §5.2); the charts use 0–1.
  const score = dimension.score
  const value = isNumber(score?.value) ? score.value / 100 : null
  const ci = score?.ci && isNumber(score.ci.low) && isNumber(score.ci.high) ? [score.ci.low / 100, score.ci.high / 100] : null
  let note = null
  if (!isNumber(value)) {
    const invalid = (dimension.tests ?? []).some((testKey) => testValidity(doc, testKey).level === 'invalid')
    note = invalid
      ? 'No score: too many answers in this dimension could not be read.'
      : 'No score: not enough valid answers.'
  }
  return {
    name: dimension.name,
    value: isNumber(value) ? value : null,
    ci,
    note,
    indicative: Boolean(dimension.indicative),
    coverage: dimension.coverage,
    tests: dimension.tests ?? [],
  }
}

// Validity notes of a section: unreadable answers and degenerate strategies per test.
function sectionNotes(testKeys, docs, models) {
  const multi = models.length > 1
  const notes = []
  docs.forEach((doc, index) => {
    const prefix = multi ? `${models[index].name}: ` : ''
    // The API already writes the notes (validity_notes, §21): use them when present.
    // They are grouped into one line per test, so a test with several issues reads
    // "ALU-02: 28% of the answers could not be read; read its score with caution. …".
    if (Array.isArray(doc?.validity_notes)) {
      const byTest = new Map()
      for (const note of doc.validity_notes) {
        if (!note.test_key || !testKeys.includes(note.test_key)) continue
        if (!byTest.has(note.test_key)) byTest.set(note.test_key, [])
        byTest.get(note.test_key).push(note)
      }
      for (const [testKey, list] of byTest) {
        const kinds = new Set(list.map((note) => note.kind))
        const level = kinds.has('no_score') ? 'invalid'
          : list.some((note) => note.severity === 'warning') ? 'caution' : 'info'
        const sentences = list
          // "low_validity" repeats "high_invalid" in vaguer words ("between 20% and 50%"):
          // keep the exact share and add the advice to it.
          .filter((note) => !(note.kind === 'low_validity' && kinds.has('high_invalid')))
          .map((note) => {
            let text = note.message.replace(new RegExp(`^${testKey}:\\s*`), '')
            if (note.kind === 'high_invalid' && kinds.has('low_validity')) {
              text = text.replace(/\.$/, '; read its score with caution.')
            }
            return text
          })
        notes.push({
          key: `${index}-${testKey}`,
          level,
          testKey,
          text: `${prefix}${testKey}: ${sentences.join(' ')}`,
        })
      }
      return
    }
    for (const testKey of testKeys) {
      const validity = testValidity(doc, testKey)
      if (validity.level !== 'ok' && testAnalysis(doc, testKey)) {
        notes.push({ key: `${index}-${testKey}-validity`, level: validity.level, testKey, text: `${prefix}${testKey} — ${validity.message}` })
      }
    }
    for (const flag of doc?.flags ?? []) {
      if (flag.severity === 'warning' && testKeys.includes(flag.test_key)) {
        notes.push({ key: `${index}-${flag.test_key}-${flag.id}`, level: 'caution', testKey: flag.test_key, text: `${prefix}${flag.message}` })
      }
    }
  })
  // The same flag can come from the analyzer and from the cross-cutting checks.
  return notes.filter((note, index) => notes.findIndex((other) => other.text === note.text) === index)
}

// Model-vs-model findings. "The models differ most on X" (CMP_MOST) repeats the CMP_DIM
// finding of the same pair and dimension, so that one is dropped.
function comparisonFindings(findings, sources) {
  const most = findings.find((finding) => finding.template === 'CMP_MOST')
  const samePair = (finding) => most && finding.template === 'CMP_DIM' && finding.dimension === most.dimension
    && [finding.a, finding.b].sort().join() === [most.a, most.b].sort().join()
  return findings.filter((finding) => !samePair(finding)).map((finding) => findingView(finding, sources))
}

// --------------------------------------------------------------------------- best model (CU 7.4)

// The API decides the "Best" marks (backend app/analysis/best_model.py); this only links
// them to the page's models (name and color). Nothing is computed here: no averages.
//   bestByDimension: Map dimension key → { modelIndex, model, explanation }
//   useContexts: [{ key, title, description, dimensions, winner, winCount, explanation }]
// Both are empty with fewer than 2 models.
export function bestModelsView(analysis, models) {
  const bestByDimension = new Map()
  const useContexts = []
  if (models.length < 2) return { bestByDimension, useContexts }
  const indexById = new Map(models.map((model, index) => [model.id, index]))
  const modelOf = (evalId) => (indexById.has(evalId) ? models[indexById.get(evalId)] : null)

  for (const entry of analysis?.best_by_dimension ?? []) {
    const model = modelOf(entry.winner)
    bestByDimension.set(entry.key, {
      modelIndex: model ? indexById.get(entry.winner) : null,
      model,
      explanation: entry.explanation ?? '',
    })
  }
  for (const context of analysis?.use_contexts ?? []) {
    const winner = modelOf(context.winner)
    useContexts.push({
      key: context.key,
      title: context.title,
      description: context.description ?? '',
      dimensions: (context.dimensions ?? []).map((dimension) => ({
        key: dimension.key,
        name: dimension.name,
        status: dimension.status,
        winner: modelOf(dimension.winner),
      })),
      winner,
      winCount: winner ? context.wins?.find((item) => item.eval_id === context.winner)?.count ?? null : null,
      explanation: context.explanation ?? '',
    })
  }
  return { bestByDimension, useContexts }
}

// --------------------------------------------------------------------------- entry point

// analysis: batch analysis; documents: AnalysisDocuments (one per finished model);
// batch: the batch summary (for test names and the synthetic flag).
export function buildViewModel(analysis, rawDocuments, batch) {
  const documents = rawDocuments.map(normalizeEvaluation)
  const sources = { ...(analysis?.sources ?? {}) }
  const finished = (analysis?.evaluations ?? []).filter((evaluation) => evaluation.status === 'TERMINADO')
  const failedModels = (analysis?.evaluations ?? [])
    .filter((evaluation) => evaluation.status === 'ERROR')
    .map((evaluation) => evaluation.model_name)

  const models = documents.map((doc, index) => ({
    id: doc.eval_id ?? finished[index]?.eval_id ?? index,
    name: finished[index]?.model_name ?? doc.model?.name ?? `Model ${index + 1}`,
    color: MODEL_COLORS[index % MODEL_COLORS.length],
    isPartial: Boolean(doc.is_partial),
  }))

  const testNames = new Map((batch?.tests ?? []).map((test) => [test.key, test.name]))

  // Dimensions present in any document, in catalog order.
  const present = new Set(documents.flatMap((doc) => (doc.dimensions ?? []).map((dimension) => dimension.key)))
  const dimensionKeys = [
    ...DIMENSION_ORDER.filter((key) => present.has(key)),
    ...[...present].filter((key) => !DIMENSION_ORDER.includes(key)),
  ]

  const { bestByDimension, useContexts } = bestModelsView(analysis, models)

  const dimensions = dimensionKeys.map((key) => {
    const scores = documents.map((doc) => dimensionScore(doc, key))
    const name = scores.find(Boolean)?.name ?? key
    return {
      key,
      name,
      values: scores.map((score) => score?.value ?? null),
      ci: scores.map((score) => score?.ci ?? null),
      notes: scores.map((score) => score?.note ?? null),
      indicative: scores.some((score) => score?.indicative),
      // CU 7.4: { modelIndex, explanation } of the clear best model, or null.
      best: bestByDimension.get(key)?.model ? bestByDimension.get(key) : null,
    }
  })

  const sections = dimensions.map((dimension) => {
    const testKeys = [...new Set(documents.flatMap((doc) => doc.dimensions?.find((item) => item.key === dimension.key)?.tests ?? []))]
    const tests = testKeys.map((testKey) => ({
      key: testKey,
      name: testNames.get(testKey) ?? testKey,
      draft: documents.some((doc) => isDraftTest(doc, testKey)),
    }))
    const metrics = CORE_METRICS.filter((definition) => definition.dimension === dimension.key)
      .map((definition) => metricView(definition, documents, models))
      .filter(Boolean)
    return {
      key: dimension.key,
      name: dimension.name,
      scores: dimension.values.map((value, index) => ({
        value,
        ci: dimension.ci[index],
        note: dimension.notes[index],
        best: dimension.best?.modelIndex === index,
      })),
      tests,
      metrics,
      notes: sectionNotes(testKeys, documents, models),
    }
  })

  const findingsById = new Map()
  const modelFindings = models.map((model, index) => {
    const findings = keyFindings(documents[index], finished[index], sources, model)
    for (const finding of documents[index]?.findings ?? []) findingsById.set(`${model.id}:${finding.id}`, finding)
    return { model, findings }
  })

  // Strengths and weaknesses (contract §5.4) with the text of their top finding.
  const profileEntry = (model) => (entry) => {
    const top = entry.top_finding_id ? findingsById.get(`${model.id}:${entry.top_finding_id}`) : null
    // The API sends `score` (0–100); the AnalysisDocument `value` (0–1). Use 0–1 here.
    const fromScore = isNumber(entry.score)
    return {
      key: entry.key,
      name: entry.name,
      value: fromScore ? entry.score / 100 : entry.value,
      ci: entry.ci ? entry.ci.map((bound) => (fromScore && isNumber(bound) ? bound / 100 : bound)) : null,
      relative: Boolean(entry.relative),
      finding: top?.text ?? null,
    }
  }
  const profiles = models.map((model, index) => {
    const doc = documents[index]
    const evaluation = finished[index]
    return {
      ...model,
      strengths: (evaluation?.strengths ?? doc?.strengths ?? []).map(profileEntry(model)),
      weaknesses: (evaluation?.weaknesses ?? doc?.weaknesses ?? []).map(profileEntry(model)),
    }
  })

  const isSynthetic = Boolean(
    analysis?.is_synthetic
    || batch?.is_synthetic
    || (documents.length > 0 && documents.every((doc) => doc.is_synthetic)),
  )

  return {
    models,
    profiles,
    dimensions,
    useContexts,
    sections,
    modelFindings,
    comparisonFindings: comparisonFindings(analysis?.findings ?? [], sources),
    failedModels,
    isSynthetic,
    isPartial: documents.some((doc) => doc.is_partial),
    stale: Boolean(analysis?.stale),
    computedAt: analysis?.computed_at ?? documents[0]?.computed_at ?? null,
    suiteVersion: analysis?.suite_version ?? documents[0]?.suite_version ?? null,
    warnings: [...new Set(documents.flatMap((doc) => doc.warnings ?? []))],
  }
}
