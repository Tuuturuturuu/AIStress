// Illustrative data for the Results preview. Nothing here comes from real executions:
// values are generated deterministically from a seed so the preview is stable per evaluation.
// Scope: per model and model vs model only.

// Categorical slots for models (fixed order, never cycled; validated for color-vision deficiency).
export const MODEL_COLORS = ['#257de0', '#f47230', '#00b894', '#f2a600']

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

  const byDimension = dimensionNames.map((name) => ({
    name,
    values: base.map((model) => clamp(model.skill + (random() - 0.5) * 0.36, 0.15, 0.97)),
  }))

  const models = base.map((model, index) => {
    const scores = byDimension.map((dimension) => ({ name: dimension.name, value: dimension.values[index] }))
    const ranked = [...scores].sort((a, b) => b.value - a.value)
    return {
      id: model.id,
      name: model.name,
      color: model.color,
      overall: mean(scores.map((score) => score.value)),
      // Best and worst dimension; with a single dimension there is nothing to contrast.
      strengths: ranked.slice(0, 1),
      weaknesses: ranked.length > 1 ? ranked.slice(-1) : [],
    }
  })

  const analysis = { models, dimensions: byDimension }
  return { ...analysis, findings: buildKeyFindings(analysis) }
}

const points = (share) => Math.round(share * 100)

const spread = (values) => Math.max(...values) - Math.min(...values)

// A few plain-language bullets derived from the (sample) scores.
function buildKeyFindings({ models, dimensions }) {
  const findings = []
  const byOverall = [...models].sort((a, b) => b.overall - a.overall)
  const dimensionMeans = dimensions
    .map((dimension) => ({ name: dimension.name, value: mean(dimension.values) }))
    .sort((a, b) => a.value - b.value)

  if (models.length > 1) {
    const [best, second] = byOverall
    const lead = points(best.overall) - points(second.overall)
    findings.push(
      lead > 0
        ? `${best.name} has the strongest overall profile (${points(best.overall)}/100), `
          + `${lead} ${lead === 1 ? 'point' : 'points'} ahead of ${second.name}.`
        : `${best.name} and ${second.name} share the strongest overall profile (${points(best.overall)}/100).`,
    )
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
      `${hardest.name} is the hardest dimension overall (${points(hardest.value)}/100 averaged across models).`,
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
    findings.push(
      `It averages ${points(model.overall)}/100 across ${dimensions.length} dimensions and scores 70 or higher `
      + `on ${solid} of them.`,
    )
  }
  return findings
}

export function formatScore(share) {
  if (share === null || share === undefined || Number.isNaN(share)) return '—'
  return String(points(share))
}
