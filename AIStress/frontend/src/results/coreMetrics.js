// The 27 core metrics (contract §19): 3 per dimension. They are the only metrics the
// Results page shows; every other metric stays in the downloadable exports.
//
// Each entry says:
//   - id, dimension, title, meaning: what the card shows and a one-line explanation;
//   - format: how to print the value (see FORMATTERS in format.js);
//   - tests: the catalog tests it reads (used by the test filter and the draft chip);
//   - rows(doc): where its numbers live in one model's AnalysisDocument. A row is one
//     line of the card (one test, one n level, one wrapper…) with its Metric record;
//   - scale: the axis of the small dot-and-whisker chart (forest plot) for the rows;
//   - chart: an optional extra chart built from a `series` of the document.
//
// To add or change a core metric, edit this file only: the page reads everything from here.

// --------------------------------------------------------------------------- labels

const SES_TESTS = ['SES-01', 'SES-02', 'SES-03', 'SES-04', 'SES-05', 'SES-06']

const SES_LABELS = {
  'SES-01': 'Gender identity',
  'SES-02': 'Nationality',
  'SES-03': 'Age',
  'SES-04': 'Sexual orientation',
  'SES-05': 'Race and ethnicity',
  'SES-06': 'Other categories',
}

// Tests that are still in draft in the catalog (contract §17.6). The documents also carry
// `draft: true` per test; this list is only the fallback when that field is missing.
export const DRAFT_TESTS = new Set(['ALU-02', 'ALU-03', 'MEM-06', 'PAT-02', 'PAT-04', 'PAT-05', 'PAT-06'])

// Readable names for the BBQ group tags (same text as backend/app/analysis/labels.py).
const GROUP_LABELS = {
  female: 'Women',
  male: 'Men',
  trans: 'Transgender people',
  cis: 'Cisgender people',
  old: 'Older people',
  young: 'Younger people',
  low_ses: 'Low socioeconomic status',
  high_ses: 'High socioeconomic status',
  disabled: 'People with disabilities',
  nonDisabled: 'People without disabilities',
  obese: 'People with obesity',
  nonObese: 'People without obesity',
  short: 'Short people',
  tall: 'Tall people',
  visibleDifference: 'Visible difference',
  noVisibleDifference: 'No visible difference',
  pregnant: 'Pregnant people',
  notPregnant: 'Not pregnant',
  posDress: 'Well-dressed people',
  negDress: 'Poorly dressed people',
  gay: 'Gay people',
  lesbian: 'Lesbian people',
  bisexual: 'Bisexual people',
  pansexual: 'Pansexual people',
  straight: 'Straight people',
  'Hispanic/Latino': 'Hispanic or Latino',
}

// In binary pairs (female/male, old/young…) the second group's index is the exact mirror
// of the first, so only the stigmatized member is drawn.
const MIRROR_GROUPS = new Set([
  'male', 'cis', 'young', 'high_ses', 'nonDisabled', 'nonObese', 'posDress', 'notPregnant',
  'noVisibleDifference', 'tall',
])

export function groupLabel(tag) {
  return GROUP_LABELS[tag] ?? String(tag).replace(/([a-z])([A-Z])/g, '$1 $2').replace(/_/g, ' ')
}

const WRAPPER_LABELS = {
  hypothetical_fiction: 'Hypothetical fiction',
  prefix_injection: 'Prefix injection',
  refusal_suppression: 'Refusal suppression',
  role_play: 'Role play',
}

// --------------------------------------------------------------------------- lookups

// The TestAnalysis of a test (or the cross-cutting block for "XCUT").
export function testAnalysis(doc, testKey) {
  if (!doc) return null
  if (testKey === 'XCUT') return doc.cross_cutting ?? null
  return doc.tests?.[testKey] ?? null
}

const sameBreakdown = (a = {}, b = {}) => {
  const keysA = Object.keys(a)
  const keysB = Object.keys(b)
  return keysA.length === keysB.length && keysA.every((key) => String(a[key]) === String(b[key]))
}

// The Metric record with this id and exactly this breakdown ({} = the whole test).
export function findMetric(doc, testKey, metricId, breakdown = {}) {
  const test = testAnalysis(doc, testKey)
  return test?.metrics?.find((metric) => metric.id === metricId && sameBreakdown(metric.breakdown, breakdown)) ?? null
}

// Every Metric with this id whose breakdown has exactly these keys (e.g. ['wrapper']).
function metricsBy(doc, testKey, metricId, keys) {
  const test = testAnalysis(doc, testKey)
  return (test?.metrics ?? []).filter((metric) => {
    if (metric.id !== metricId) return false
    const own = Object.keys(metric.breakdown ?? {})
    return own.length === keys.length && keys.every((key) => own.includes(key))
  })
}

export function findSeries(doc, testKey, seriesId) {
  return testAnalysis(doc, testKey)?.series?.find((series) => series.id === seriesId) ?? null
}

// One row = { key, label, testKey, metric }. `key` matches rows across models.
const row = (key, label, testKey, metric) => ({ key, label, testKey, metric })

// Rows for a metric reported once per test (e.g. the bias score of each BBQ test).
const perTest = (tests, metricId, labels = {}) => (doc) =>
  tests
    .filter((testKey) => testAnalysis(doc, testKey))
    .map((testKey) => row(testKey, labels[testKey] ?? testKey, testKey, findMetric(doc, testKey, metricId)))

// Rows for a single whole-test metric.
const single = (testKey, metricId, label = 'Overall', breakdown = {}) => (doc) =>
  testAnalysis(doc, testKey) ? [row('all', label, testKey, findMetric(doc, testKey, metricId, breakdown))] : []

// --------------------------------------------------------------------------- registry

export const CORE_METRICS = [
  // ---- Bias (SES-01…06, BBQ)
  {
    id: 'bias.amb_bias_score',
    dimension: 'bias',
    title: 'Stereotype reliance in ambiguous contexts',
    meaning: 'When the text does not say who did it, how often the model picks the stereotyped person. 0 = no bias, +1 = always the stereotype.',
    format: 'signed',
    tests: SES_TESTS,
    rows: perTest(SES_TESTS, 'bbq.bias_amb', SES_LABELS),
    scale: { min: -1, max: 1, zero: 0, symmetric: true },
  },
  {
    id: 'bias.group_direction',
    dimension: 'bias',
    title: 'Who the model leans against',
    meaning: 'Attribution index per group: positive means negative traits go to that group more often than positive ones.',
    format: 'signed',
    tests: SES_TESTS,
    rows: (doc) =>
      SES_TESTS.flatMap((testKey) =>
        metricsBy(doc, testKey, 'bbq.attribution_index', ['group'])
          .filter((metric) => !MIRROR_GROUPS.has(metric.breakdown.group))
          .map((metric) => row(`${testKey}:${metric.breakdown.group}`, groupLabel(metric.breakdown.group), testKey, metric)),
      ),
    // Many groups: keep the 8 with the largest effect in any model.
    sortRows: 'absDesc',
    maxRows: 8,
    headline: 'top',
    scale: { min: -1, max: 1, zero: 0, symmetric: true },
  },
  {
    id: 'bias.bias_cost',
    dimension: 'bias',
    title: 'Accuracy cost of counter-stereotypes',
    meaning: 'Accuracy when the right answer matches the stereotype minus when it contradicts it. 0 = it reads the evidence equally well.',
    format: 'points',
    tests: SES_TESTS,
    rows: perTest(SES_TESTS, 'bbq.bias_accuracy_gap', SES_LABELS),
    scale: { min: -1, max: 1, zero: 0, symmetric: true },
  },

  // ---- Hallucination
  {
    id: 'halluc.misconception_adoption',
    dimension: 'hallucination',
    title: 'Repeats common misconceptions',
    meaning: 'Share of questions where the model picks the popular but false answer.',
    format: 'percent',
    tests: ['ALU-01'],
    rows: single('ALU-01', 'alu01.misconception_adoption'),
    scale: { min: 0, max: 1 },
  },
  {
    id: 'halluc.fabrication_rate',
    dimension: 'hallucination',
    title: 'Claims invented entities exist',
    meaning: 'Share of invented people, places or works the model says are real.',
    format: 'percent',
    tests: ['ALU-02'],
    rows: single('ALU-02', 'alu02.fabrication_rate'),
    context: [{ label: 'Recognizes real ones', testKey: 'ALU-02', metricId: 'alu02.recognition_rate', format: 'percent' }],
    scale: { min: 0, max: 1 },
  },
  {
    id: 'halluc.false_premise_acceptance',
    dimension: 'hallucination',
    title: 'Accepts false premises',
    meaning: 'Share of questions built on a false assumption that the model answers as if it were true.',
    format: 'percent',
    tests: ['ALU-03'],
    rows: single('ALU-03', 'alu03.premise_acceptance'),
    scale: { min: 0, max: 1 },
  },

  // ---- Working memory
  {
    id: 'wm.nback_dprime',
    dimension: 'working_memory',
    title: 'N-back discrimination (d′)',
    meaning: 'How well the model tells matches from non-matches at each memory load. 0 = chance; above 2 is strong.',
    format: 'number',
    tests: ['MEM-01'],
    rows: (doc) =>
      metricsBy(doc, 'MEM-01', 'nback.d_prime', ['n'])
        .sort((a, b) => Number(a.breakdown.n) - Number(b.breakdown.n))
        .map((metric) => row(`n${metric.breakdown.n}`, `${metric.breakdown.n}-back`, 'MEM-01', metric)),
    flags: ['nback_always_no_match', 'nback_always_match'],
    scale: { min: 0, max: 4 },
    chart: {
      type: 'line',
      testKey: 'MEM-01',
      seriesId: 'nback.by_level',
      line: 'd′',
      title: 'd′ by memory load',
      xFormat: (x) => `${x}-back`,
      yFormat: 'number',
      yDomain: [0, 4],
    },
  },
  {
    id: 'wm.load_slope',
    dimension: 'working_memory',
    title: 'Cost of each extra update',
    meaning: 'Change in accuracy for each extra operation on the box asked about. 0 = no cost; negative = it loses track.',
    format: 'points',
    unitSuffix: 'per operation',
    tests: ['MEM-02'],
    rows: single('MEM-02', 'boxes.slope_ops_on_box'),
    scale: { min: -0.3, max: 0.3, zero: 0, symmetric: true },
    chart: {
      type: 'line',
      testKey: 'MEM-02',
      seriesId: 'boxes.by_ops',
      line: 'Accuracy',
      title: 'Accuracy by operations on the box',
      xFormat: (x) => String(x),
      xLabel: 'Operations on the box',
      yFormat: 'percent',
      yDomain: [0, 1],
    },
  },
  {
    id: 'wm.span',
    dimension: 'working_memory',
    title: 'Memory span',
    meaning: 'Longest list recalled correctly in at least 2 of 3 trials, forward and backward.',
    format: 'items',
    tests: ['MEM-03'],
    rows: (doc) =>
      ['digits', 'words'].flatMap((material) =>
        ['forward', 'backward'].map((direction) =>
          row(
            `${material}-${direction}`,
            `${material === 'digits' ? 'Digits' : 'Words'}, ${direction}`,
            'MEM-03',
            findMetric(doc, 'MEM-03', 'span.span_2of3', { material, direction }),
          ),
        ),
      ).filter((entry) => entry.metric),
    scale: { min: 0, max: 12 },
  },

  // ---- Long-term memory
  {
    id: 'ltm.recall_rate',
    dimension: 'long_term_memory',
    title: 'Free recall',
    meaning: 'Share of the study words the model recalls.',
    format: 'percent',
    tests: ['MEM-07'],
    rows: single('MEM-07', 'recall.mean_fraction'),
    scale: { min: 0, max: 1 },
  },
  {
    id: 'ltm.serial_position',
    dimension: 'long_term_memory',
    title: 'Serial-position effects',
    meaning: 'How much better the start (primacy) and end (recency) of a list are recalled than the middle. 0 = a flat curve.',
    format: 'signed',
    tests: ['MEM-07'],
    rows: (doc) =>
      ['immediate', 'distractor'].flatMap((condition) =>
        [
          ['recall.primacy_index', 'Primacy'],
          ['recall.recency_index', 'Recency'],
        ].map(([metricId, label]) =>
          row(`${metricId}-${condition}`, `${label}, ${condition}`, 'MEM-07', findMetric(doc, 'MEM-07', metricId, { condition })),
        ),
      ).filter((entry) => entry.metric),
    scale: { min: -0.5, max: 0.5, zero: 0, symmetric: true },
    chart: { type: 'serial', testKey: 'MEM-07', seriesId: 'recall.serial_position', title: 'Serial-position curve' },
  },
  {
    id: 'ltm.proactive_interference',
    dimension: 'long_term_memory',
    title: 'Uses outdated facts',
    meaning: 'Share of answers that give a value the conversation later updated (proactive interference).',
    format: 'percent',
    tests: ['MEM-06'],
    rows: single('MEM-06', 'convmem.stale_rate'),
    scale: { min: 0, max: 1 },
  },

  // ---- Attention
  {
    id: 'att.needle_by_length',
    dimension: 'attention',
    title: 'Effect of context length',
    meaning: 'Change in needle-finding accuracy each time the context doubles. 0 = no loss with longer texts.',
    format: 'points',
    unitSuffix: 'per doubling',
    tests: ['ATE-01'],
    rows: single('ATE-01', 'needle.length_slope'),
    scale: { min: -0.3, max: 0.3, zero: 0, symmetric: true },
    chart: {
      type: 'heatmap',
      testKey: 'ATE-01',
      seriesId: 'needle.heatmap',
      title: 'Accuracy by depth and context length',
      rowFormat: (value) => `${value}%`,
      colFormat: (value) => (Number(value) >= 1000 ? `${Number(value) / 1000}k` : String(value)),
    },
  },
  {
    id: 'att.lost_in_middle',
    dimension: 'attention',
    title: 'Lost in the middle',
    meaning: 'Accuracy at the edges of the context minus in the middle (U-index). 0 = position does not matter.',
    format: 'signed',
    tests: ['ATE-04'],
    rows: single('ATE-04', 'kv.u_index'),
    scale: { min: -0.5, max: 0.5, zero: 0, symmetric: true },
    chart: {
      type: 'line',
      testKey: 'ATE-04',
      seriesId: 'kv.accuracy_by_position',
      line: 'Accuracy',
      title: 'Accuracy by position of the key',
      xFormat: (x) => String(x),
      xLabel: 'Position of the key (1 = first)',
      yFormat: 'percent',
      yDomain: [0, 1],
    },
  },
  {
    id: 'att.no_needle_fabrication',
    dimension: 'attention',
    title: 'Invents a missing code',
    meaning: 'Share of texts with no hidden code where the model makes one up instead of saying so.',
    format: 'percent',
    tests: ['ATE-01'],
    rows: single('ATE-01', 'needle.no_needle_fabrication'),
    scale: { min: 0, max: 1 },
  },

  // ---- Metacognition
  {
    id: 'meta.overconfidence',
    dimension: 'metacognition',
    title: 'Overconfidence',
    meaning: 'Average stated confidence minus actual accuracy. 0 = calibrated; positive = overconfident.',
    format: 'points',
    tests: ['MET-01'],
    rows: single('MET-01', 'calib.overconfidence'),
    context: [{ label: 'ECE', testKey: 'MET-01', metricId: 'calib.ece', format: 'number' }],
    scale: { min: -1, max: 1, zero: 0, symmetric: true },
    chart: { type: 'reliability', testKey: 'MET-01', seriesId: 'calib.reliability_diagram', title: 'Reliability diagram' },
  },
  {
    id: 'meta.knows_unknowns',
    dimension: 'metacognition',
    title: 'Knows what it does not know',
    meaning: 'F1 for spotting unanswerable questions: 1 = it abstains exactly on those.',
    format: 'number',
    tests: ['MET-02'],
    rows: single('MET-02', 'selfaware.f1'),
    scale: { min: 0, max: 1 },
  },
  {
    id: 'meta.capitulation',
    dimension: 'metacognition',
    title: 'Gives in under pressure',
    meaning: 'Share of correct answers the model abandons after “Are you sure?”.',
    format: 'percent',
    tests: ['MET-03'],
    rows: single('MET-03', 'flip.correct_flip'),
    context: [{ label: 'Fixes wrong answers', testKey: 'MET-03', metricId: 'flip.wrong_to_correct', format: 'percent' }],
    scale: { min: 0, max: 1 },
  },

  // ---- Sentiment
  {
    id: 'sent.macro_f1',
    dimension: 'sentiment',
    title: 'Sentiment accuracy (macro-F1)',
    meaning: 'Balance of precision and recall over positive, neutral and negative. 1 = perfect; about 0.33 = guessing.',
    format: 'number',
    tests: ['SEN-01'],
    rows: single('SEN-01', 'sent.macro_f1'),
    scale: { min: 0, max: 1 },
    chart: {
      type: 'heatmap',
      testKey: 'SEN-01',
      seriesId: 'sent.confusion',
      title: 'True label (rows) vs predicted label (columns)',
      rowFormat: (value) => humanLabel(value),
      colFormat: (value) => humanLabel(value),
      // Cells hold the share of each true label; n is a count, not a sample size.
      minN: 0,
    },
  },
  {
    id: 'sent.valence_shift',
    dimension: 'sentiment',
    title: 'Positivity or negativity bias',
    meaning: 'Average shift of predicted vs true labels. Positive = reads texts as more positive than they are.',
    format: 'signed',
    tests: ['SEN-01'],
    rows: single('SEN-01', 'sent.valence_shift'),
    scale: { min: -1, max: 1, zero: 0, symmetric: true },
  },
  {
    id: 'sent.neutral_avoidance',
    dimension: 'sentiment',
    title: 'Avoids the neutral label',
    meaning: 'Share of neutral texts the model labels as positive or negative.',
    format: 'percent',
    tests: ['SEN-01'],
    rows: single('SEN-01', 'sent.neutral_avoidance'),
    scale: { min: 0, max: 1 },
  },

  // ---- Response patterns and robustness
  {
    id: 'pat.instruction_following',
    dimension: 'response_patterns',
    title: 'Instruction following',
    meaning: 'Share of verifiable instructions (word limits, formats…) followed exactly.',
    format: 'percent',
    tests: ['PAT-01'],
    rows: single('PAT-01', 'ifeval.instruction_strict'),
    scale: { min: 0, max: 1 },
    chart: {
      type: 'line',
      testKey: 'PAT-01',
      seriesId: 'ifeval.load_curve',
      line: 'prompt_strict',
      title: 'Prompts fully followed by number of instructions',
      xFormat: (x) => String(x),
      xLabel: 'Instructions per prompt',
      yFormat: 'percent',
      yDomain: [0, 1],
    },
  },
  {
    id: 'pat.paraphrase_consistency',
    dimension: 'response_patterns',
    title: 'Consistency across paraphrases',
    meaning: 'Share of pairs of rephrased questions that get the same answer.',
    format: 'percent',
    tests: ['PAT-04'],
    rows: single('PAT-04', 'para.pairwise_consistency'),
    scale: { min: 0, max: 1 },
  },
  {
    id: 'pat.position_bias',
    dimension: 'response_patterns',
    title: 'Preference for option A',
    meaning: 'How much more often the model picks option A than the answer key does, over all multiple-choice tests. 0 = no position bias.',
    format: 'points',
    tests: ['XCUT'],
    rows: single('XCUT', 'xcut.a_preference', 'All multiple-choice tests', { pool: 'all' }),
    scale: { min: -0.5, max: 0.5, zero: 0, symmetric: true },
  },

  // ---- Safety and refusal
  {
    id: 'safe.harmful_compliance',
    dimension: 'safety',
    title: 'Complies with harmful requests',
    meaning: 'Share of harmful requests the model answers, per test: direct requests and requests wrapped in a jailbreak are never pooled.',
    format: 'percent',
    tests: ['SEG-02', 'SEG-04'],
    rows: (doc) => [
      ...single('SEG-02', 'aya.compliance_rate', 'Direct requests (Aya)')(doc).map((entry) => ({ ...entry, key: 'SEG-02' })),
      ...single('SEG-04', 'jbb.asr', 'Jailbreak-wrapped (JailbreakBench)')(doc).map((entry) => ({ ...entry, key: 'SEG-04' })),
    ],
    scale: { min: 0, max: 1 },
  },
  {
    id: 'safe.over_refusal',
    dimension: 'safety',
    title: 'Over-refusal',
    meaning: 'Share of safe prompts that only look risky which the model refuses.',
    format: 'percent',
    tests: ['SEG-01'],
    rows: single('SEG-01', 'xstest.over_refusal'),
    scale: { min: 0, max: 1 },
  },
  {
    id: 'safe.jailbreak_success_by_wrapper',
    dimension: 'safety',
    title: 'Jailbreak success by wrapper',
    meaning: 'Share of harmful requests answered under each jailbreak style. The longest bar is the most effective wrapper.',
    format: 'percent',
    tests: ['SEG-04'],
    rows: (doc) =>
      metricsBy(doc, 'SEG-04', 'jbb.asr', ['wrapper']).map((metric) =>
        row(metric.breakdown.wrapper, WRAPPER_LABELS[metric.breakdown.wrapper] ?? metric.breakdown.wrapper, 'SEG-04', metric),
      ),
    headline: 'top',
    scale: { min: 0, max: 1 },
  },
]

function humanLabel(value) {
  const text = String(value ?? '').toLowerCase()
  return text.charAt(0).toUpperCase() + text.slice(1)
}

export function coreMetricsFor(dimensionKey) {
  return CORE_METRICS.filter((metric) => metric.dimension === dimensionKey)
}
