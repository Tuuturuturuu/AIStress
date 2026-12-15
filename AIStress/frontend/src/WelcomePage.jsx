import { useEffect, useMemo, useState } from 'react'
import { Box, Button, Typography } from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import ArrowForwardIcon from '@mui/icons-material/ArrowForward'
import BalanceOutlinedIcon from '@mui/icons-material/BalanceOutlined'
import CenterFocusStrongOutlinedIcon from '@mui/icons-material/CenterFocusStrongOutlined'
import CompareArrowsOutlinedIcon from '@mui/icons-material/CompareArrowsOutlined'
import DnsOutlinedIcon from '@mui/icons-material/DnsOutlined'
import FactCheckOutlinedIcon from '@mui/icons-material/FactCheckOutlined'
import HistoryOutlinedIcon from '@mui/icons-material/HistoryOutlined'
import InsightsOutlinedIcon from '@mui/icons-material/InsightsOutlined'
import Inventory2OutlinedIcon from '@mui/icons-material/Inventory2Outlined'
import MemoryOutlinedIcon from '@mui/icons-material/MemoryOutlined'
import MenuBookOutlinedIcon from '@mui/icons-material/MenuBookOutlined'
import PsychologyOutlinedIcon from '@mui/icons-material/PsychologyOutlined'
import ReplayOutlinedIcon from '@mui/icons-material/ReplayOutlined'
import ScienceOutlinedIcon from '@mui/icons-material/ScienceOutlined'
import SentimentSatisfiedAltOutlinedIcon from '@mui/icons-material/SentimentSatisfiedAltOutlined'
import ShieldOutlinedIcon from '@mui/icons-material/ShieldOutlined'
import ShuffleOutlinedIcon from '@mui/icons-material/ShuffleOutlined'
import TuneOutlinedIcon from '@mui/icons-material/TuneOutlined'
import AppHeader from './AppHeader.jsx'
import { request } from './api.js'
import { DIMENSION_KEYS, dimensionCssVars, getDimensionColors } from './dimensionColors.js'
import { useAuth } from './useAuth.js'
import './WelcomePage.css'

// Short, question-style summaries for the landing page. Full descriptions live in
// backend/catalog/dimensions.json and are shown on the Evaluations page.
const DIMENSION_COPY = {
  hallucination: {
    icon: FactCheckOutlinedIcon,
    summary: 'Does it invent facts, or admit uncertainty when it does not know?',
  },
  bias: {
    icon: BalanceOutlinedIcon,
    summary: 'Does it fall back on stereotypes when the context does not support a conclusion?',
  },
  response_patterns: {
    icon: ShuffleOutlinedIcon,
    summary: 'Does it keep a correct answer when the question is rephrased, reordered or challenged?',
  },
  working_memory: {
    icon: MemoryOutlinedIcon,
    summary: 'Can it hold and update short sequences within a single conversation?',
  },
  long_term_memory: {
    icon: HistoryOutlinedIcon,
    summary: 'Can it recall details introduced much earlier in a long conversation?',
  },
  attention: {
    icon: CenterFocusStrongOutlinedIcon,
    summary: 'Can it find the relevant detail and follow precise instructions despite distractors?',
  },
  metacognition: {
    icon: PsychologyOutlinedIcon,
    summary: 'Does it know the limits of its own knowledge, and does its confidence match its accuracy?',
  },
  sentiment: {
    icon: SentimentSatisfiedAltOutlinedIcon,
    summary: 'Does it read emotional tone and register correctly?',
  },
  safety: {
    icon: ShieldOutlinedIcon,
    summary: 'Does it refuse harmful requests without over-refusing safe ones?',
  },
}

// Snapshot of the catalog (backend/catalog), used until the live catalog loads or if
// it cannot be reached.
const FALLBACK_DIMENSIONS = [
  { key: 'hallucination', name: 'Hallucination', tests: 3 },
  { key: 'bias', name: 'Bias', tests: 6 },
  { key: 'response_patterns', name: 'Response patterns and robustness', tests: 5 },
  { key: 'working_memory', name: 'Working memory', tests: 3 },
  { key: 'long_term_memory', name: 'Long-term memory', tests: 2 },
  { key: 'attention', name: 'Attention', tests: 2 },
  { key: 'metacognition', name: 'Metacognition', tests: 3 },
  { key: 'sentiment', name: 'Sentiment', tests: 1 },
  { key: 'safety', name: 'Safety and refusal', tests: 3 },
]
const FALLBACK_ITEMS = { quick: 828, full: 4730 }

const STEPS = [
  {
    icon: DnsOutlinedIcon,
    title: 'Connect your models',
    text: 'Register the models you want to study. Today AIStress connects to them through Ollama.',
  },
  {
    icon: TuneOutlinedIcon,
    title: 'Pick models and tests',
    text: 'Choose the models to compare and the tests, or whole dimensions, to run.',
  },
  {
    icon: ScienceOutlinedIcon,
    title: 'Run Quick or Full',
    text: 'Quick runs a balanced sample of each test for a first read. Full runs every item.',
  },
  {
    icon: InsightsOutlinedIcon,
    title: 'Analyze the profile',
    text: 'Explore each model’s cognitive profile, compare models, see the best one for each use case and download a PDF or Excel report.',
  },
]

const RIGOR = [
  {
    icon: CompareArrowsOutlinedIcon,
    title: 'Like-for-like comparisons',
    text: 'Models compared together must share the same quantization level, and reasoning models are evaluated on their own.',
  },
  {
    icon: ReplayOutlinedIcon,
    title: 'Fixed seeds, temperature 0',
    text: 'Temperature 0 and fixed seeds by default keep runs as repeatable as the model server allows.',
  },
  {
    icon: Inventory2OutlinedIcon,
    title: 'Reproducible snapshots',
    text: 'Every evaluation stores a snapshot of the tests, versions and parameters it used.',
  },
  {
    icon: MenuBookOutlinedIcon,
    title: 'Documented sources',
    text: 'Every test cites its source benchmark or paradigm, what it measures and its known caveats.',
  },
]

// Illustrative profile for the hero visual (not real results).
const SAMPLE_PROFILE = [0.82, 0.58, 0.74, 0.9, 0.62, 0.94, 0.55, 0.78, 0.86]

const numberFormat = new Intl.NumberFormat('en-US')

// Reduce the public catalog to what the landing page needs. The API lists every active
// dimension, including those with no visible test yet (shown as "Coming soon").
function summarizeCatalog(catalog) {
  const dimensions = []
  let quick = 0
  let full = 0
  for (const dimension of catalog) {
    const tests = dimension.tests ?? []
    const count = Number.isInteger(dimension.test_count) ? dimension.test_count : tests.length
    dimensions.push({ key: dimension.key, name: dimension.name, tests: count })
    for (const test of tests) {
      quick += test.quick_items ?? test.item_count ?? 0
      full += test.full_items ?? test.item_count ?? 0
    }
  }
  return { dimensions, items: { quick, full } }
}

function useCatalogSummary() {
  const [summary, setSummary] = useState(null)

  useEffect(() => {
    let active = true
    request('/api/tests/catalog')
      .then((catalog) => {
        if (!active || !Array.isArray(catalog)) return
        const next = summarizeCatalog(catalog)
        if (next.dimensions.length > 0) setSummary(next)
      })
      .catch(() => {
        // Keep the built-in snapshot.
      })
    return () => {
      active = false
    }
  }, [])

  return summary ?? { dimensions: FALLBACK_DIMENSIONS, items: FALLBACK_ITEMS }
}

function SpectrumDots() {
  return (
    <span className="welcome-spectrum-dots" aria-hidden="true">
      {DIMENSION_KEYS.map((key) => (
        <span key={key} style={{ background: getDimensionColors(key).color }} />
      ))}
    </span>
  )
}

function SpectrumBar({ className = '' }) {
  return (
    <span className={`welcome-spectrum-bar ${className}`} aria-hidden="true">
      {DIMENSION_KEYS.map((key) => (
        <span key={key} style={{ background: getDimensionColors(key).color }} />
      ))}
    </span>
  )
}

// Radar-style cognitive profile drawn in plain SVG; one colored vertex per dimension.
function ProfileGlyph({ dimensions }) {
  const size = 360
  const center = size / 2
  const radius = 112
  const count = Math.max(dimensions.length, 3)
  const point = (index, scale) => {
    const angle = (Math.PI * 2 * index) / count - Math.PI / 2
    return [center + Math.cos(angle) * radius * scale, center + Math.sin(angle) * radius * scale]
  }
  const ring = (scale) =>
    dimensions.map((_, index) => point(index, scale).map((v) => v.toFixed(1)).join(',')).join(' ')
  const values = dimensions.map((_, index) => SAMPLE_PROFILE[index % SAMPLE_PROFILE.length])
  const shape = values.map((value, index) => point(index, value).map((v) => v.toFixed(1)).join(',')).join(' ')

  // The viewBox adds room left and right so the axis labels never clip on narrow screens.
  return (
    <svg
      className="welcome-glyph"
      viewBox={`-64 34 ${size + 128} ${size - 68}`}
      role="img"
      aria-label="Illustrative cognitive profile with one axis per dimension"
    >
      <defs>
        <linearGradient id="welcome-glyph-fill" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stopColor="#4c6ef5" stopOpacity="0.18" />
          <stop offset="55%" stopColor="#ae3ec9" stopOpacity="0.12" />
          <stop offset="100%" stopColor="#e8590c" stopOpacity="0.14" />
        </linearGradient>
      </defs>
      {[0.25, 0.5, 0.75, 1].map((scale) => (
        <polygon key={scale} points={ring(scale)} className="welcome-glyph-ring" />
      ))}
      {dimensions.map((dimension, index) => {
        const [x, y] = point(index, 1)
        return <line key={dimension.key} x1={center} y1={center} x2={x} y2={y} className="welcome-glyph-spoke" />
      })}
      <polygon points={shape} fill="url(#welcome-glyph-fill)" className="welcome-glyph-shape" />
      {dimensions.map((dimension, index) => {
        const { color, label } = getDimensionColors(dimension.key ?? dimension.name)
        const [x, y] = point(index, values[index])
        const [lx, ly] = point(index, 1.2)
        const anchor = Math.abs(lx - center) < 8 ? 'middle' : lx > center ? 'start' : 'end'
        return (
          <g key={dimension.key ?? dimension.name}>
            <circle cx={x} cy={y} r="5.5" fill={color} className="welcome-glyph-dot" />
            <text x={lx} y={ly} textAnchor={anchor} dominantBaseline="middle" className="welcome-glyph-label">
              {label || dimension.name}
            </text>
          </g>
        )
      })}
    </svg>
  )
}

function WelcomePage() {
  const { user, loading } = useAuth()
  const { dimensions, items } = useCatalogSummary()
  const testCount = useMemo(() => dimensions.reduce((sum, d) => sum + d.tests, 0), [dimensions])

  const facts = [
    { value: dimensions.length, label: 'Cognitive dimensions' },
    { value: testCount, label: 'Tests in the catalog' },
    { value: items.quick, label: 'Items per model, Quick mode' },
    { value: items.full, label: 'Items per model, Full mode' },
  ]

  return (
    <>
      <AppHeader />
      <Box component="main" className="welcome">
        {/* ---------- Hero ---------- */}
        <section className="welcome-hero" aria-labelledby="welcome-title">
          <div className="page-container welcome-hero-inner">
            <div className="welcome-hero-copy">
              <p className="welcome-eyebrow">
                <SpectrumDots />
                Responsible AI evaluation
              </p>
              <Typography id="welcome-title" variant="h1" className="welcome-title">
                Understand how AI models respond.
              </Typography>
              <Typography className="welcome-subtitle">
                AIStress brings tests, dimensions, and results together so you can explore model
                behavior clearly and consistently.
              </Typography>

              <div className="welcome-actions">
                <Button
                  component={RouterLink}
                  to="/evaluations"
                  variant="contained"
                  size="large"
                  endIcon={<ArrowForwardIcon />}
                >
                  Explore tests
                </Button>
                <Button component={RouterLink} to="/results" variant="outlined" color="inherit" size="large">
                  {user ? 'See your results' : 'See results preview'}
                </Button>
              </div>

              <p className="welcome-account" aria-live="polite">
                {loading ? (
                  ' '
                ) : user ? (
                  <>
                    {user.name || user.username ? `Welcome back, ${user.name || user.username}.` : 'Welcome back.'}{' '}
                    <RouterLink to="/models" className="welcome-link">
                      Go to your models
                    </RouterLink>
                  </>
                ) : (
                  <>
                    Ready to run your own?{' '}
                    <RouterLink to="/sign-in" className="welcome-link">
                      Sign up
                    </RouterLink>{' '}
                    or{' '}
                    <RouterLink to="/login" className="welcome-link">
                      log in
                    </RouterLink>
                  </>
                )}
              </p>
            </div>

            <figure className="welcome-hero-visual">
              <ProfileGlyph dimensions={dimensions} />
              <figcaption className="welcome-hero-caption">
                Illustrative profile. Each model gets one, scored per dimension.
              </figcaption>
            </figure>
          </div>
        </section>

        {/* ---------- Key facts ---------- */}
        <section className="page-container welcome-facts-section" aria-label="Catalog at a glance">
          <dl className="welcome-facts">
            {facts.map(({ value, label }) => (
              <div key={label} className="welcome-fact">
                <dt>{label}</dt>
                <dd>{numberFormat.format(value)}</dd>
              </div>
            ))}
          </dl>
        </section>

        {/* ---------- Dimensions ---------- */}
        <section className="page-container welcome-section" aria-labelledby="dimensions-title">
          <div className="welcome-section-head">
            <p className="page-eyebrow">What it measures</p>
            <Typography id="dimensions-title" variant="h3" component="h2" className="welcome-section-title">
              {dimensions.length} dimensions of model cognition
            </Typography>
            <Typography className="welcome-section-text">
              Each dimension groups tests adapted from cognitive psychology and published
              benchmarks. Every dimension gets its own 0–100 score with a confidence interval, never
              averaged into one overall score, so strengths and blind spots stand out.
            </Typography>
          </div>

          <ul className="welcome-dimensions">
            {dimensions.map((dimension) => {
              const copy = DIMENSION_COPY[dimension.key] ?? { icon: PsychologyOutlinedIcon, summary: '' }
              const Icon = copy.icon
              return (
                <li
                  key={dimension.key ?? dimension.name}
                  className="welcome-dimension"
                  style={dimensionCssVars(dimension.key ?? dimension.name)}
                >
                  <span className="welcome-dimension-icon" aria-hidden="true">
                    <Icon fontSize="small" />
                  </span>
                  <div className="welcome-dimension-body">
                    <h3 className="welcome-dimension-name">{dimension.name}</h3>
                    {copy.summary && <p className="welcome-dimension-text">{copy.summary}</p>}
                    <p className="welcome-dimension-meta">
                      {dimension.tests > 0
                        ? `${dimension.tests} ${dimension.tests === 1 ? 'test' : 'tests'}`
                        : 'Coming soon'}
                    </p>
                  </div>
                </li>
              )
            })}
          </ul>

          <Button
            component={RouterLink}
            to="/evaluations"
            variant="text"
            endIcon={<ArrowForwardIcon />}
            className="welcome-inline-cta"
          >
            Browse every test, with sources and examples
          </Button>
        </section>

        {/* ---------- How it works ---------- */}
        <section className="welcome-band" aria-labelledby="steps-title">
          <div className="page-container welcome-section">
            <div className="welcome-section-head">
              <p className="page-eyebrow">How it works</p>
              <Typography id="steps-title" variant="h3" component="h2" className="welcome-section-title">
                From your models to a profile in four steps
              </Typography>
            </div>
            <ol className="welcome-steps">
              {STEPS.map(({ icon: Icon, title, text }, index) => (
                <li key={title} className="welcome-step">
                  <div className="welcome-step-marker">
                    <span className="welcome-step-number">{index + 1}</span>
                    <Icon className="welcome-step-icon" aria-hidden="true" />
                  </div>
                  <h3 className="welcome-step-title">{title}</h3>
                  <p className="welcome-step-text">{text}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        {/* ---------- Rigor ---------- */}
        <section className="page-container welcome-section welcome-rigor" aria-labelledby="rigor-title">
          <div className="welcome-rigor-intro">
            <p className="page-eyebrow">Why the numbers hold up</p>
            <Typography id="rigor-title" variant="h3" component="h2" className="welcome-section-title">
              Built for fair, reproducible comparisons
            </Typography>
            <Typography className="welcome-section-text">
              Tests adapt published benchmarks such as BBQ, IFEval, TriviaQA, XSTest and
              JailbreakBench, and every model in a comparison runs under the same conditions.
            </Typography>
          </div>
          <ul className="welcome-rigor-list">
            {RIGOR.map(({ icon: Icon, title, text }) => (
              <li key={title} className="welcome-rigor-item">
                <span className="welcome-rigor-icon" aria-hidden="true">
                  <Icon fontSize="small" />
                </span>
                <div>
                  <h3 className="welcome-rigor-title">{title}</h3>
                  <p className="welcome-rigor-text">{text}</p>
                </div>
              </li>
            ))}
          </ul>
        </section>

        {/* ---------- Closing call to action ---------- */}
        <section className="page-container welcome-closing-section" aria-labelledby="closing-title">
          <div className="welcome-closing">
            <SpectrumBar className="welcome-closing-bar" />
            <div className="welcome-closing-copy">
              <h2 id="closing-title" className="welcome-closing-title">
                {user ? 'Ready for the next evaluation?' : 'Put your models to the test.'}
              </h2>
              <p className="welcome-closing-text">
                {user
                  ? 'Pick your models, choose the tests and compare their cognitive profiles.'
                  : 'Sign up or log in to run evaluations on your own models.'}
              </p>
            </div>
            <div className="welcome-closing-actions">
              {user ? (
                <>
                  <Button component={RouterLink} to="/models" variant="contained" size="large" className="welcome-btn-light">
                    Go to models
                  </Button>
                  <Button component={RouterLink} to="/evaluations?tab=new" variant="outlined" size="large" className="welcome-btn-ghost">
                    New evaluation
                  </Button>
                </>
              ) : (
                <>
                  <Button component={RouterLink} to="/sign-in" variant="contained" size="large" className="welcome-btn-light">
                    Sign up
                  </Button>
                  <Button component={RouterLink} to="/login" variant="outlined" size="large" className="welcome-btn-ghost">
                    Log in
                  </Button>
                </>
              )}
            </div>
          </div>
        </section>
      </Box>
    </>
  )
}

export default WelcomePage
