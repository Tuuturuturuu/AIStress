import { useEffect, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  Drawer,
  Link,
  Stack,
  Typography,
} from '@mui/material'
import { DimensionDot } from '../Accents.jsx'
import { request } from '../api.js'
import { dimensionCssVars } from '../dimensionColors.js'
import ItemPreview from './ItemPreview.jsx'
import { REFERENCE_MODEL_LABEL } from './catalogTable.js'
import {
  describeScorer,
  formatDuration,
  itemFormatLabels,
} from './statusLabels.js'
import './evaluations.css'

const paramLabels = {
  temperature: 'Temperature',
  seed: 'Seed',
  num_ctx: 'Context window (tokens)',
  num_predict: 'Max response tokens',
  think: 'Thinking mode',
  repetitions: 'Repetitions per item',
}

function TestDetailDrawer({ testId, onClose }) {
  const [state, setState] = useState({ testId: null, test: null, error: '' })

  useEffect(() => {
    if (testId == null) return undefined
    let active = true
    request(`/api/tests/${testId}`)
      .then((test) => {
        if (active) setState({ testId, test, error: '' })
      })
      .catch((cause) => {
        if (active) setState({ testId, test: null, error: cause.message })
      })
    return () => { active = false }
  }, [testId])

  const open = testId != null
  const loading = open && state.testId !== testId
  const { test, error } = loading ? { test: null, error: '' } : state

  return (
    <Drawer
      anchor="right"
      open={open}
      onClose={onClose}
      slotProps={{
        paper: {
          sx: {
            width: { xs: '100%', sm: 520, md: 'max(520px, 36vw)' },
            maxWidth: '100%',
            boxSizing: 'border-box',
            overflowX: 'hidden',
          },
        },
      }}
    >
      <Box className="eval-drawer" role="region" aria-label="Test details">
        <div className="eval-drawer-topbar">
          <p className="page-eyebrow">Test details</p>
          <Button size="small" variant="text" onClick={onClose} aria-label="Close test details">
            Close
          </Button>
        </div>

        {loading && (
          <Box sx={{ py: 4 }}>
            <CircularProgress size={28} aria-label="Loading test details" />
          </Box>
        )}
        {error && <Alert severity="error">{error}</Alert>}
        {test && <TestDetails test={test} />}
      </Box>
    </Drawer>
  )
}

function TestDetails({ test }) {
  const source = test.source ?? {}
  const params = Object.entries(test.default_params ?? {})

  return (
    <>
      <Stack spacing={1}>
        <Typography variant="h4" component="h2" sx={{ fontWeight: 800 }}>
          {test.name}
        </Typography>
        <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap">
          <Chip size="small" label={test.key} />
          {test.dimension?.name && (
            <Chip
              size="small"
              variant="outlined"
              label={test.dimension.name}
              icon={<DimensionDot dimension={test.dimension.key ?? test.dimension.name} />}
              className="dim-chip"
              style={dimensionCssVars(test.dimension.key ?? test.dimension.name)}
            />
          )}
          {test.item_format && (
            <Chip
              size="small"
              variant="outlined"
              label={itemFormatLabels[test.item_format] ?? test.item_format}
            />
          )}
        </Stack>
      </Stack>

      <Box className="surface-muted" sx={{ p: 2 }}>
        <dl className="eval-detail-list">
          <DetailRow label="Items in the test" value={test.item_count} />
          <DetailRow label="Quick mode" value={`${test.quick_items} items`} />
          <DetailRow label="Full mode" value={`${test.full_items} items`} />
          <DetailRow
            label={`Time per call (${REFERENCE_MODEL_LABEL})`}
            value={test.reference_seconds_per_call
              ? formatDuration(test.reference_seconds_per_call)
              : null}
          />
          <DetailRow label="Language" value={test.language === 'en' ? 'English' : test.language} />
        </dl>
      </Box>

      <Section title="Description" text={test.description} />
      <Section title="Example" text={test.example} preformatted />
      <Section title="What it measures" text={test.measures} />
      <Section title="Limitations" text={test.caveats} />

      <section className="eval-drawer-section">
        <h3 className="eval-label">How it is scored</h3>
        <Typography variant="body2">{describeScorer(test.scorer)}</Typography>
        {test.solver === 'challenge' && (
          <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
            This test uses a two-turn conversation: after the first answer, the model is
            challenged and asked to reconsider.
          </Typography>
        )}
      </section>

      {params.length > 0 && (
        <section className="eval-drawer-section">
          <h3 className="eval-label">Generation settings</h3>
          <dl className="eval-detail-list">
            {params.map(([key, value]) => (
              <DetailRow
                key={key}
                label={paramLabels[key] ?? key}
                value={typeof value === 'boolean' ? (value ? 'On' : 'Off') : String(value)}
              />
            ))}
          </dl>
        </section>
      )}

      <section className="eval-drawer-section">
        <h3 className="eval-label">Source</h3>
        {source.name || source.authors ? (
          <Stack spacing={1}>
            <dl className="eval-detail-list">
              <DetailRow label="Dataset" value={source.name} />
              <DetailRow label="Authors" value={source.authors} />
              <DetailRow label="Year" value={source.year} />
              <DetailRow label="Published in" value={source.venue} />
              <DetailRow label="License" value={source.license} />
            </dl>
            {source.url && (
              <Link href={source.url} target="_blank" rel="noopener noreferrer" variant="body2">
                Open the original source
              </Link>
            )}
            {source.notes && (
              <Typography variant="body2" color="text.secondary">{source.notes}</Typography>
            )}
          </Stack>
        ) : (
          <Typography variant="body2" color="text.secondary">
            No source information is available.
          </Typography>
        )}
      </section>

      <section className="eval-drawer-section">
        <h3 className="eval-label">Sample items</h3>
        {(test.sample_items ?? []).length === 0 ? (
          <Typography variant="body2" color="text.secondary">No sample items available.</Typography>
        ) : (
          test.sample_items.map((item) => <ItemPreview key={item.external_id} item={item} />)
        )}
      </section>
    </>
  )
}

function Section({ title, text, preformatted = false }) {
  if (!text) return null
  return (
    <section className="eval-drawer-section">
      <h3 className="eval-label">{title}</h3>
      {preformatted ? (
        <Box component="pre" className="eval-pre">{text}</Box>
      ) : (
        <Typography variant="body2" sx={{ lineHeight: 1.7, whiteSpace: 'pre-wrap' }}>{text}</Typography>
      )}
    </section>
  )
}

function DetailRow({ label, value }) {
  if (value === null || value === undefined || value === '') return null
  return (
    <div className="eval-detail-row">
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  )
}

export default TestDetailDrawer
