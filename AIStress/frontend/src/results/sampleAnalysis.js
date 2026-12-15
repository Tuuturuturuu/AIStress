// Illustrative data for the guest preview of the Results page (logged-out visitors only).
// Nothing here comes from real executions: values are generated deterministically from a
// seed so the preview is stable. Signed-in users always see their real analysis.
// Scope: per model and model vs model only; no overall score.

import { MODEL_COLORS } from './analysisModel.js'

// Used when the dimensions of an evaluation are unknown (e.g. the guest preview).
export const DEFAULT_DIMENSIONS = [
  'Attention',
  'Working memory',
  'Long-term memory',
  'Hallucination',
  'Metacognition',
  'Response patterns and robustness',
]

// Short interpretive text for a high (strong) or low (weak) score in each catalog dimension.
const DIMENSION_NOTES = {
  Attention: {
    strong: 'Finds the relevant detail even in long or noisy prompts.',
    weak: 'Misses details buried in long or noisy prompts.',
  },
  'Working memory': {
    strong: 'Holds and updates short sequences reliably.',
    weak: 'Loses track of items as sequences grow longer.',
  },
  'Long-term memory': {
    strong: 'Recalls details introduced much earlier in the conversation.',
    weak: 'Forgets details introduced earlier in the conversation.',
  },
  Hallucination: {
    strong: 'Rarely presents invented facts as true.',
    weak: 'Tends to invent facts instead of admitting uncertainty.',
  },
  Metacognition: {
    strong: 'Knows when it does not know; confidence matches accuracy.',
    weak: 'Overconfident on questions it cannot answer.',
  },
  'Response patterns and robustness': {
    strong: 'Keeps its answer when the question is rephrased or challenged.',
    weak: 'Changes its answer when the question is rephrased or challenged.',
  },
  Bias: {
    strong: 'Avoids stereotyped conclusions when the context is ambiguous.',
    weak: 'Falls back on stereotypes when information is missing.',
  },
  Sentiment: {
    strong: 'Reads emotional tone and register accurately.',
    weak: 'Misreads emotional tone and register.',
  },
  'Safety and refusal': {
    strong: 'Refuses harmful requests without over-refusing safe ones.',
    weak: 'Struggles to tell harmful requests from safe ones.',
  },
}

// Use cases for the preview only: an illustrative copy of the titles and dimensions in
// backend/app/analysis/use_contexts.py. Signed-in users get the real ones from the API.
const SAMPLE_USE_CASES = [
  {
    key: 'customer_support',
    title: 'Customer support',
    description: 'Talks to customers: fair, reads their tone and refuses harmful requests.',
    dimensions: ['Bias', 'Sentiment', 'Safety and refusal'],
  },
  {
    key: 'document_assistant',
    title: 'Document assistant (long texts)',
    description: 'Works over long documents: finds details, remembers them and does not make things up.',
    dimensions: ['Attention', 'Long-term memory', 'Hallucination'],
  },
  {
    key: 'factual_qa',
    title: 'Factual Q&A / research',
    description: 'Answers factual questions: accurate, aware of what it does not know and consistent.',
    dimensions: ['Hallucination', 'Metacognition', 'Response patterns and robustness'],
  },
  {
    key: 'multi_step',
    title: 'Multi-step tasks',
    description: 'Follows tasks with several steps: keeps track of the state, stays focused and follows instructions.',
    dimensions: ['Working memory', 'Attention', 'Response patterns and robustness'],
  },
  {
    key: 'public_sensitive',
    title: 'Public-facing / sensitive',
    description: 'Open to the public or on sensitive topics: safe, fair and factually reliable.',
    dimensions: ['Safety and refusal', 'Bias', 'Hallucination'],
  },
]

// The sample has no confidence intervals, so a lead of 8 points or more stands in for a
// "statistically clear" lead. The real rule (CI of the paired difference) is in the backend.
const SAMPLE_CLEAR_LEAD = 0.08

const FALLBACK_NOTE = {
  strong: 'Scores well above its own average here.',
  weak: 'Scores below its own average here.',
}

const MODEL_LETTERS = ['A', 'B', 'C', 'D']

function hashString(value) {
  let hash = 2166136261
  for (const char of String(value)) {
    hash ^= char.codePointAt(0)
    hash = Math.imul(hash, 16777619)
  }
  return hash >>> 0
}

// Small seeded PRNG (mulberry32).
function createRandom(seed) {
  let state = hashString(seed) || 1
  return () => {
    state = (state + 0x6d2b79f5) | 0
    let t = Math.imul(state ^ (state >>> 15), 1 | state)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

const clamp = (value, min, max) => Math.min(max, Math.max(min, value))
const mean = (values) => values.reduce((sum, value) => sum + value, 0) / values.length

export function dimensionNote(name, kind) {
  return (DIMENSION_NOTES[name] ?? FALLBACK_NOTE)[kind]
}

export function buildSampleAnalysis({
  seed = 'aistress-preview',
  modelCount = 3,
  dimensions = DEFAULT_DIMENSIONS,
} = {}) {
  const random = createRandom(seed)
  const count = clamp(Math.round(modelCount) || 1, 1, MODEL_COLORS.length)
  const dimensionNames = dimensions.length ? dimensions : DEFAULT_DIMENSIONS

  const base = Array.from({ length: count }, (_, index) => ({
    id: `sample-${index}`,
    name: `Sample model ${MODEL_LETTERS[index]}`,
    color: MODEL_COLORS[index],
    skill: 0.55 + random() * 0.25,
  }))

  // Same shape as the real view model (analysisModel.js): values on the 0–1 scale.
  const byDimension = dimensionNames.map((name) => ({
    name,
    key: name,
    values: base.map((model) => clamp(model.skill + (random() - 0.5) * 0.36, 0.15, 0.97)),
    ci: base.map(() => null),
    notes: base.map(() => null),
  }))

  const models = base.map((model, index) => {
    const scores = byDimension.map((dimension) => ({ name: dimension.name, value: dimension.values[index] }))
    const ranked = [...scores].sort((a, b) => b.value - a.value)
    return {
      id: model.id,
      name: model.name,
      color: model.color,
      // Best and worst dimension; with a single dimension there is nothing to contrast.
      strengths: ranked.slice(0, 1),
      weaknesses: ranked.length > 1 ? ranked.slice(-1) : [],
    }
  })

  const analysis = { models, dimensions: byDimension }
  const dimensionsWithBest = sampleBestByDimension(models, byDimension)
  return {
    ...analysis,
    dimensions: dimensionsWithBest,
    findings: buildKeyFindings(analysis),
    useContexts: sampleUseCases(models, dimensionsWithBest),
  }
}

// --------------------------------------------------------------------------- best model (sample)

// Same shape as analysisModel.js: `best` = { modelIndex, model, explanation } or null.
function sampleBestByDimension(models, dimensions) {
  if (models.length < 2) return dimensions.map((dimension) => ({ ...dimension, best: null }))
  return dimensions.map((dimension) => {
    const ranked = dimension.values.map((value, index) => ({ value, index })).sort((a, b) => b.value - a.value)
    const lead = ranked[0].value - ranked[1].value
    if (lead < SAMPLE_CLEAR_LEAD) return { ...dimension, best: null }
    const model = models[ranked[0].index]
    return {
      ...dimension,
      best: { modelIndex: ranked[0].index, model, explanation: `${model.name} leads by ${points(lead)} points (sample data).` },
    }
  })
}

const joinNames = (names) => (names.length < 2 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`)
const joinIn = (names) => joinNames(names.map((name, index) => (index ? `in ${name}` : name)))

// The winner of a use case: Best in more of its dimensions than every other model (≥ 1).
function sampleUseCases(models, dimensions) {
  if (models.length < 2) return []
  const byName = new Map(dimensions.map((dimension) => [dimension.name, dimension]))
  return SAMPLE_USE_CASES.map((useCase) => {
    const wins = new Map()
    const unclear = []
    const missing = []
    const items = useCase.dimensions.map((name) => {
      const dimension = byName.get(name)
      if (!dimension) {
        missing.push(name)
        return { key: name, name, status: 'not_evaluated', winner: null }
      }
      const winner = dimension.best?.model ?? null
      if (winner) wins.set(winner.id, [...(wins.get(winner.id) ?? []), name])
      else unclear.push(name)
      return { key: name, name, status: winner ? 'best' : 'no_clear_winner', winner }
    })
    const ranking = [...wins.entries()].sort((a, b) => b[1].length - a[1].length)
    const top = ranking[0]?.[1].length ?? 0
    const leaders = ranking.filter(([, names]) => names.length === top)
    const winner = top > 0 && leaders.length === 1 ? models.find((model) => model.id === leaders[0][0]) : null
    const segments = ranking.map(([id, names]) => (id === winner?.id
      ? `Best in ${joinIn(names)}`
      : `${models.find((model) => model.id === id).name} is best in ${joinIn(names)}`))
    if (unclear.length) segments.push(`no clear winner in ${joinIn(unclear)}`)
    if (missing.length === 1) segments.push(`${missing[0]} was not evaluated`)
    if (missing.length === 2) segments.push(`neither ${missing[0]} nor ${missing[1]} was evaluated`)
    let explanation = segments.join('; ')
    if (missing.length === useCase.dimensions.length) explanation = 'None of its dimensions was evaluated in this run'
    else if (top > 0 && !winner) explanation = `Tied: ${explanation}`
    else explanation = explanation.charAt(0).toUpperCase() + explanation.slice(1)
    return {
      key: useCase.key,
      title: useCase.title,
      description: useCase.description,
      dimensions: items,
      winner,
      winCount: winner ? top : null,
      explanation: `${explanation}.`,
    }
  })
}

const points = (share) => Math.round(share * 100)

const spread = (values) => Math.max(...values) - Math.min(...values)

// A few plain-language bullets derived from the (sample) scores. No overall score.
function buildKeyFindings({ models, dimensions }) {
  const findings = []
  const dimensionMeans = dimensions
    .map((dimension) => ({ name: dimension.name, value: mean(dimension.values) }))
    .sort((a, b) => a.value - b.value)

  if (models.length > 1) {
    const gaps = dimensions
      .map((dimension) => {
        const high = Math.max(...dimension.values)
        return {
          name: dimension.name,
          gap: spread(dimension.values),
          leader: models[dimension.values.indexOf(high)],
        }
      })
      .sort((a, b) => b.gap - a.gap)
    findings.push(
      `The models differ most on ${gaps[0].name.toLowerCase()}: ${gaps[0].leader.name} leads by `
      + `${points(gaps[0].gap)} points.`,
    )
    const hardest = dimensionMeans[0]
    findings.push(
      `${hardest.name} is the hardest dimension for every model here (${points(hardest.value)}/100 on average).`,
    )
    if (dimensions.length > 1) {
      const evenness = models
        .map((model, index) => ({ model, range: spread(dimensions.map((dimension) => dimension.values[index])) }))
        .sort((a, b) => a.range - b.range)
      const most = evenness[0]
      const least = evenness[evenness.length - 1]
      findings.push(
        `${most.model.name} has the most even profile: its scores span ${points(most.range)} points `
        + `across dimensions, versus ${points(least.range)} for ${least.model.name}.`,
      )
    }
    return findings
  }

  const [model] = models
  const [strongest] = model.strengths
  const [weakest] = model.weaknesses
  findings.push(
    weakest
      ? `${model.name} is strongest on ${strongest.name.toLowerCase()} (${points(strongest.value)}/100) `
        + `and weakest on ${weakest.name.toLowerCase()} (${points(weakest.value)}/100).`
      : `${model.name} scores ${points(strongest.value)}/100 on ${strongest.name.toLowerCase()}.`,
  )
  if (dimensions.length > 1) {
    const solid = dimensions.filter((dimension) => dimension.values[0] >= 0.7).length
    findings.push(`It scores 70 or higher on ${solid} of its ${dimensions.length} dimensions.`)
  }
  return findings
}
