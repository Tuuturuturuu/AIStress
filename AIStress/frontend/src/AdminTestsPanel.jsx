import { useCallback, useEffect, useState } from 'react'
import {
  Accordion,
  AccordionDetails,
  AccordionSummary,
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
  MenuItem,
  Paper,
  Stack,
  Switch,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TablePagination,
  TableRow,
  TextField,
  Typography,
} from '@mui/material'
import ExpandMoreRounded from '@mui/icons-material/ExpandMoreRounded'
import { adminRequest } from './api.js'
import ItemPreview from './evaluations/ItemPreview.jsx'
import { testStatusLabels } from './evaluations/statusLabels.js'
import { DimensionDot, ToneChip } from './Accents.jsx'
import { toneOf } from './tones.js'

const TEST_NAME_MAX = 200
const DIMENSION_NAME_MAX = 160

// Default-parameter overrides editable by admins. Ranges mirror backend PARAM_SCHEMA.
const numericParams = [
  { key: 'temperature', label: 'Temperature', min: 0, max: 2, integer: false, step: 0.1, hint: '0–2. Lower values make answers more deterministic.' },
  { key: 'seed', label: 'Seed', min: 0, max: null, integer: true, step: 1, hint: 'Whole number, 0 or more.' },
  { key: 'num_ctx', label: 'Context window (tokens)', min: 512, max: 32768, integer: true, step: 512, hint: '512–32,768.' },
  { key: 'num_predict', label: 'Max response tokens', min: 1, max: 4096, integer: true, step: 1, hint: '1–4,096.' },
  { key: 'repetitions', label: 'Repetitions', min: 1, max: 5, integer: true, step: 1, hint: '1–5. Each item runs this many times, with seeds seed, seed+1, and so on.' },
]

function validateParam(field, text) {
  const trimmed = String(text).trim()
  if (!trimmed) return ''
  const value = Number(trimmed)
  const outOfRange = Number.isNaN(value)
    || value < field.min
    || (field.max !== null && value > field.max)
    || (field.integer && !Number.isInteger(value))
  if (!outOfRange) return ''
  if (field.max === null) return `Enter a whole number of ${field.min} or more.`
  return field.integer
    ? `Enter a whole number between ${field.min} and ${field.max}.`
    : `Enter a number between ${field.min} and ${field.max}.`
}

function AdminTestsPanel({ adminKey }) {
  const [dimensions, setDimensions] = useState([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [updatingId, setUpdatingId] = useState(null)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [syncReport, setSyncReport] = useState(null)
  const [editTest, setEditTest] = useState(null)
  const [editDimension, setEditDimension] = useState(null)
  const [itemsTest, setItemsTest] = useState(null)

  const loadTests = useCallback(async () => {
    setError('')
    try {
      const result = await adminRequest('/api/admin/tests', adminKey)
      setDimensions(Array.isArray(result) ? result : [])
    } catch (cause) {
      setError(cause.message)
    } finally {
      setLoading(false)
    }
  }, [adminKey])

  useEffect(() => {
    const timeoutId = window.setTimeout(loadTests, 0)
    return () => window.clearTimeout(timeoutId)
  }, [loadTests])

  const replaceTest = (updated) => {
    setDimensions((current) => current.map((dimension) => ({
      ...dimension,
      tests: dimension.tests.map((test) => (
        test.test_id === updated.test_id ? { ...test, ...updated } : test
      )),
    })))
  }

  const replaceDimension = (updated) => {
    setDimensions((current) => current.map((dimension) => (
      dimension.dimension_id === updated.dimension_id ? { ...dimension, ...updated } : dimension
    )))
  }

  const setTestVisible = async (test, isActive) => {
    setUpdatingId(`test-${test.test_id}`)
    setError('')
    setMessage('')
    try {
      const updated = await adminRequest(`/api/admin/tests/${test.test_id}`, adminKey, {
        method: 'PATCH',
        body: JSON.stringify({ is_active: isActive }),
      })
      replaceTest({ ...updated, test_id: test.test_id, is_active: updated?.is_active ?? isActive })
      setMessage(isActive ? `${test.name} is now visible to users.` : `${test.name} is now hidden.`)
    } catch (cause) {
      setError(cause.message)
    } finally {
      setUpdatingId(null)
    }
  }

  const setDimensionVisible = async (dimension, isActive) => {
    setUpdatingId(`dimension-${dimension.dimension_id}`)
    setError('')
    setMessage('')
    try {
      const updated = await adminRequest(`/api/admin/dimensions/${dimension.dimension_id}`, adminKey, {
        method: 'PATCH',
        body: JSON.stringify({ is_active: isActive }),
      })
      replaceDimension({
        ...updated,
        dimension_id: dimension.dimension_id,
        is_active: updated?.is_active ?? isActive,
      })
      setMessage(isActive
        ? `The ${dimension.name} dimension is now visible.`
        : `The ${dimension.name} dimension is now hidden. Its tests are hidden from users too.`)
    } catch (cause) {
      setError(cause.message)
    } finally {
      setUpdatingId(null)
    }
  }

  const syncCatalog = async () => {
    setBusy(true)
    setError('')
    setMessage('')
    setSyncReport(null)
    try {
      setSyncReport(await adminRequest('/api/admin/tests/sync', adminKey, { method: 'POST' }))
      await loadTests()
    } catch (cause) {
      setError(cause.message)
    } finally {
      setBusy(false)
    }
  }

  const refresh = async () => {
    setBusy(true)
    setMessage('')
    try {
      await loadTests()
    } finally {
      setBusy(false)
    }
  }

  const totalTests = dimensions.reduce((sum, dimension) => sum + dimension.tests.length, 0)

  return (
    <Stack spacing={3}>
      <Box
        sx={{
          display: 'flex',
          flexWrap: 'wrap',
          alignItems: 'flex-end',
          justifyContent: 'space-between',
          gap: 2,
        }}
      >
        <Box sx={{ minWidth: 0 }}>
          <Typography component="h2" className="section-title" sx={{ mb: 1 }}>
            Tests
          </Typography>
          <Typography color="text.secondary" sx={{ maxWidth: 720 }}>
            Tests are defined in code (the backend catalog folder) and synced into the database, so
            they cannot be created here. You can show or hide them, edit their display text, and
            adjust default generation settings. New tests start hidden until you make them visible.
            Users only see a test when both the test and its dimension are visible.
          </Typography>
        </Box>
        <Stack
          direction={{ xs: 'column', sm: 'row' }}
          spacing={1}
          sx={{ width: { xs: '100%', sm: 'auto' } }}
        >
          <Button variant="contained" onClick={syncCatalog} disabled={busy} aria-busy={busy}>
            {busy ? 'Working…' : 'Sync catalog from files'}
          </Button>
          <Button variant="outlined" color="inherit" onClick={refresh} disabled={busy}>
            Refresh
          </Button>
        </Stack>
      </Box>

      {error && <Alert severity="error">{error}</Alert>}
      {message && <Alert severity="success" onClose={() => setMessage('')}>{message}</Alert>}
      {syncReport && <SyncReport report={syncReport} onClose={() => setSyncReport(null)} />}

      {loading ? (
        <Box sx={{ py: 4, color: 'text.secondary' }}>
          <CircularProgress size={28} aria-label="Loading tests" />
        </Box>
      ) : dimensions.length === 0 ? (
        <Box className="surface-muted" sx={{ px: 3, py: 5, textAlign: 'center' }}>
          <Typography color="text.secondary">
            No tests are registered yet. Use “Sync catalog from files” to load them.
          </Typography>
        </Box>
      ) : (
        <Box>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
            {totalTests} {totalTests === 1 ? 'test' : 'tests'} in {dimensions.length}{' '}
            {dimensions.length === 1 ? 'dimension' : 'dimensions'}
          </Typography>
          {dimensions.map((dimension) => (
            <DimensionAccordion
              key={dimension.dimension_id}
              dimension={dimension}
              updatingId={updatingId}
              onDimensionVisible={setDimensionVisible}
              onEditDimension={setEditDimension}
              onTestVisible={setTestVisible}
              onEditTest={setEditTest}
              onViewItems={setItemsTest}
            />
          ))}
        </Box>
      )}

      {editTest && (
        <TestEditDialog
          key={editTest.test_id}
          test={editTest}
          adminKey={adminKey}
          onClose={() => setEditTest(null)}
          onSaved={(updated) => {
            replaceTest({ ...updated, test_id: editTest.test_id })
            setEditTest(null)
            setMessage('Test saved.')
          }}
        />
      )}
      {editDimension && (
        <DimensionEditDialog
          key={editDimension.dimension_id}
          dimension={editDimension}
          adminKey={adminKey}
          onClose={() => setEditDimension(null)}
          onSaved={(updated) => {
            replaceDimension({ ...updated, dimension_id: editDimension.dimension_id })
            setEditDimension(null)
            setMessage('Dimension saved.')
          }}
        />
      )}
      {itemsTest && (
        <TestItemsDialog
          key={itemsTest.test_id}
          test={itemsTest}
          adminKey={adminKey}
          onClose={() => setItemsTest(null)}
        />
      )}
    </Stack>
  )
}

function SyncReport({ report, onClose }) {
  const errors = report.errors ?? []
  return (
    <Alert severity={errors.length ? 'warning' : 'success'} onClose={onClose}>
      <Typography variant="body2" fontWeight={600}>
        Catalog synced: {report.created ?? 0} created, {report.updated ?? 0} updated,{' '}
        {report.new_versions ?? 0} new versions, {report.unchanged ?? 0} unchanged.
      </Typography>
      {errors.length > 0 && (
        <>
          <Typography variant="body2" sx={{ mt: 1 }}>
            {errors.length} {errors.length === 1 ? 'test was' : 'tests were'} skipped because of errors:
          </Typography>
          <Box component="ul" sx={{ m: 0, mt: 0.5, pl: 2 }}>
            {errors.map((item, index) => (
              <Typography key={`${item.path}-${index}`} component="li" variant="body2" sx={{ overflowWrap: 'anywhere' }}>
                <code>{item.path}</code>: {item.message}
              </Typography>
            ))}
          </Box>
        </>
      )}
    </Alert>
  )
}

function DimensionAccordion({
  dimension,
  updatingId,
  onDimensionVisible,
  onEditDimension,
  onTestVisible,
  onEditTest,
  onViewItems,
}) {
  const visibleCount = dimension.tests.filter((test) => test.is_active).length
  const summaryId = `admin-dimension-${dimension.dimension_id}`
  return (
    <Accordion variant="outlined" disableGutters sx={{ '&:not(:last-of-type)': { borderBottom: 0 } }}>
      <AccordionSummary
        expandIcon={<ExpandMoreRounded />}
        aria-controls={`${summaryId}-content`}
        id={summaryId}
      >
        <Stack
          direction="row"
          spacing={1}
          useFlexGap
          flexWrap="wrap"
          alignItems="center"
          sx={{ minWidth: 0, pr: 1 }}
        >
          <Typography fontWeight={700} className="dim-label">
            <DimensionDot dimension={dimension.key ?? dimension.name} />
            {dimension.name}
          </Typography>
          {dimension.key && (
            <Typography variant="caption" component="span">{dimension.key}</Typography>
          )}
          <Chip size="small" label={`${dimension.tests.length} tests`} />
          <ToneChip tone={visibleCount ? 'success' : 'neutral'} label={`${visibleCount} visible`} />
          {!dimension.is_active && <ToneChip tone="warning" label="Dimension hidden" />}
        </Stack>
      </AccordionSummary>
      <AccordionDetails id={`${summaryId}-content`}>
        <Stack spacing={2}>
          <Stack
            direction={{ xs: 'column', sm: 'row' }}
            spacing={2}
            justifyContent="space-between"
            alignItems={{ sm: 'center' }}
          >
            <Typography
              variant="body2"
              color={dimension.description ? 'text.primary' : 'text.secondary'}
              sx={{ maxWidth: 720 }}
            >
              {dimension.description || 'No description provided.'}
            </Typography>
            <Stack direction="row" spacing={1} alignItems="center" sx={{ flexShrink: 0 }}>
              <FormControlLabel
                control={(
                  <Switch
                    checked={Boolean(dimension.is_active)}
                    disabled={updatingId === `dimension-${dimension.dimension_id}`}
                    onChange={(event) => onDimensionVisible(dimension, event.target.checked)}
                  />
                )}
                label="Dimension visible"
              />
              <Button size="small" variant="outlined" color="inherit" onClick={() => onEditDimension(dimension)}>
                Edit dimension
              </Button>
            </Stack>
          </Stack>

          {dimension.tests.length === 0 ? (
            <Typography variant="body2" color="text.secondary">
              This dimension has no tests yet.
            </Typography>
          ) : (
            <TableContainer component={Paper} variant="outlined">
              <Table size="small" aria-label={`${dimension.name} tests`}>
                <TableHead>
                  <TableRow>
                    <TableCell>Test</TableCell>
                    <TableCell align="right">Items</TableCell>
                    <TableCell>Status</TableCell>
                    <TableCell>Source</TableCell>
                    <TableCell>Visible</TableCell>
                    <TableCell align="right">Actions</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {dimension.tests.map((test) => (
                    <TestRow
                      key={test.test_id}
                      test={test}
                      updating={updatingId === `test-${test.test_id}`}
                      onVisible={onTestVisible}
                      onEdit={onEditTest}
                      onViewItems={onViewItems}
                    />
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          )}
        </Stack>
      </AccordionDetails>
    </Accordion>
  )
}

function TestRow({ test, updating, onVisible, onEdit, onViewItems }) {
  const status = testStatusLabels[test.status] ?? { label: test.status ?? 'Unknown', color: 'default' }
  const source = test.source ?? {}
  const hasOverrides = test.param_overrides && Object.keys(test.param_overrides).length > 0
  return (
    <TableRow>
      <TableCell sx={{ minWidth: 220 }}>
        <Typography variant="body2" fontWeight={600} sx={{ overflowWrap: 'anywhere' }}>
          {test.name}
        </Typography>
        <Stack direction="row" spacing={0.75} useFlexGap flexWrap="wrap" alignItems="center">
          <Typography variant="caption">
            {test.key}{test.version ? ` · v${test.version}` : ''}
          </Typography>
          {hasOverrides && <Chip size="small" variant="outlined" label="Custom settings" sx={{ height: 20 }} />}
          {test.has_executions && <Chip size="small" variant="outlined" label="Used in runs" sx={{ height: 20 }} />}
        </Stack>
      </TableCell>
      <TableCell align="right">
        <Typography variant="body2" className="eval-numeric">{test.item_count}</Typography>
        <Typography variant="caption" className="eval-nowrap">
          Quick {test.quick_items} · Full {test.full_items}
        </Typography>
      </TableCell>
      <TableCell>
        <ToneChip tone={toneOf(status.color)} label={status.label} />
      </TableCell>
      <TableCell sx={{ minWidth: 160 }}>
        <Typography variant="body2" sx={{ overflowWrap: 'anywhere' }}>{source.name || '—'}</Typography>
        {source.license && <Typography variant="caption">{source.license}</Typography>}
      </TableCell>
      <TableCell>
        <Switch
          checked={Boolean(test.is_active)}
          disabled={updating}
          onChange={(event) => onVisible(test, event.target.checked)}
          slotProps={{ input: { 'aria-label': `Visible to users: ${test.name}` } }}
        />
      </TableCell>
      <TableCell align="right">
        <Stack direction="row" spacing={1} justifyContent="flex-end">
          <Button size="small" variant="outlined" color="inherit" onClick={() => onEdit(test)}>
            Edit
          </Button>
          <Button size="small" variant="text" onClick={() => onViewItems(test)} className="eval-nowrap">
            View items
          </Button>
        </Stack>
      </TableCell>
    </TableRow>
  )
}

function TestEditDialog({ test, adminKey, onClose, onSaved }) {
  const overrides = test.param_overrides ?? {}
  const [name, setName] = useState(test.name ?? '')
  const [description, setDescription] = useState(test.description ?? '')
  const [params, setParams] = useState(() => Object.fromEntries(
    numericParams.map((field) => [field.key, overrides[field.key] ?? '']),
  ))
  const [think, setThink] = useState(
    overrides.think === true ? 'on' : overrides.think === false ? 'off' : '',
  )
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const paramErrors = Object.fromEntries(
    numericParams.map((field) => [field.key, validateParam(field, params[field.key])]),
  )
  const nameError = name.trim() ? '' : 'Enter a name.'
  const hasErrors = Boolean(nameError) || Object.values(paramErrors).some(Boolean)
  const effective = test.default_params ?? {}

  const save = async (event) => {
    event.preventDefault()
    if (hasErrors) return
    // Keep any override this form does not manage (for example, one added in the database).
    const nextOverrides = { ...overrides }
    numericParams.forEach((field) => {
      const text = String(params[field.key]).trim()
      if (text) nextOverrides[field.key] = Number(text)
      else delete nextOverrides[field.key]
    })
    if (think) nextOverrides.think = think === 'on'
    else delete nextOverrides.think

    setBusy(true)
    setError('')
    try {
      const updated = await adminRequest(`/api/admin/tests/${test.test_id}`, adminKey, {
        method: 'PATCH',
        body: JSON.stringify({
          name: name.trim(),
          description: description.trim(),
          param_overrides: nextOverrides,
        }),
      })
      onSaved(updated ?? {})
    } catch (cause) {
      setError(cause.message)
      setBusy(false)
    }
  }

  return (
    <Dialog open onClose={() => { if (!busy) onClose() }} fullWidth maxWidth="sm">
      <Box component="form" onSubmit={save} noValidate>
        <DialogTitle>Edit test {test.key}</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ pt: 1 }}>
            <TextField
              label="Display name"
              value={name}
              onChange={(event) => setName(event.target.value)}
              required
              error={Boolean(nameError)}
              helperText={nameError || `${name.length}/${TEST_NAME_MAX}`}
              slotProps={{ htmlInput: { maxLength: TEST_NAME_MAX } }}
            />
            <TextField
              label="Description"
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              multiline
              minRows={3}
              helperText="Plain-English explanation shown to users in the test catalog."
            />
            <Box>
              <Typography variant="subtitle2" component="h3">Default settings</Typography>
              <Typography variant="body2" color="text.secondary">
                Leave a field empty to use the value from the test definition. Changes apply to new
                evaluations only.
              </Typography>
            </Box>
            <Box className="form-grid">
              {numericParams.map((field) => (
                <TextField
                  key={field.key}
                  label={field.label}
                  type="number"
                  value={params[field.key]}
                  onChange={(event) => setParams({ ...params, [field.key]: event.target.value })}
                  error={Boolean(paramErrors[field.key])}
                  helperText={paramErrors[field.key]
                    || `${field.hint}${effective[field.key] !== undefined ? ` Current: ${effective[field.key]}.` : ''}`}
                  placeholder={effective[field.key] !== undefined ? String(effective[field.key]) : ''}
                  slotProps={{
                    htmlInput: {
                      min: field.min,
                      ...(field.max !== null ? { max: field.max } : {}),
                      step: field.step,
                      inputMode: field.integer ? 'numeric' : 'decimal',
                    },
                  }}
                />
              ))}
              <TextField
                select
                label="Thinking mode"
                value={think}
                onChange={(event) => setThink(event.target.value)}
                helperText={`Only for models that support it.${effective.think !== undefined ? ` Current: ${effective.think ? 'on' : 'off'}.` : ''}`}
              >
                <MenuItem value="">Test default</MenuItem>
                <MenuItem value="on">On</MenuItem>
                <MenuItem value="off">Off</MenuItem>
              </TextField>
            </Box>
            {error && <Alert severity="error">{error}</Alert>}
          </Stack>
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2.5 }}>
          <Button variant="outlined" color="inherit" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button type="submit" variant="contained" disabled={busy || hasErrors}>
            Save test
          </Button>
        </DialogActions>
      </Box>
    </Dialog>
  )
}

function DimensionEditDialog({ dimension, adminKey, onClose, onSaved }) {
  const [name, setName] = useState(dimension.name ?? '')
  const [description, setDescription] = useState(dimension.description ?? '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const nameError = name.trim() ? '' : 'Enter a name.'

  const save = async (event) => {
    event.preventDefault()
    if (nameError) return
    setBusy(true)
    setError('')
    try {
      const updated = await adminRequest(`/api/admin/dimensions/${dimension.dimension_id}`, adminKey, {
        method: 'PATCH',
        body: JSON.stringify({ name: name.trim(), description: description.trim() }),
      })
      onSaved(updated ?? {})
    } catch (cause) {
      setError(cause.message)
      setBusy(false)
    }
  }

  return (
    <Dialog open onClose={() => { if (!busy) onClose() }} fullWidth maxWidth="sm">
      <Box component="form" onSubmit={save} noValidate>
        <DialogTitle>Edit dimension</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ pt: 1 }}>
            <TextField
              label="Display name"
              value={name}
              onChange={(event) => setName(event.target.value)}
              required
              error={Boolean(nameError)}
              helperText={nameError || `${name.length}/${DIMENSION_NAME_MAX}`}
              slotProps={{ htmlInput: { maxLength: DIMENSION_NAME_MAX } }}
            />
            <TextField
              label="Description"
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              multiline
              minRows={3}
            />
            {error && <Alert severity="error">{error}</Alert>}
          </Stack>
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2.5 }}>
          <Button variant="outlined" color="inherit" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button type="submit" variant="contained" disabled={busy || Boolean(nameError)}>
            Save dimension
          </Button>
        </DialogActions>
      </Box>
    </Dialog>
  )
}

function TestItemsDialog({ test, adminKey, onClose }) {
  const [page, setPage] = useState(0)
  const [rowsPerPage, setRowsPerPage] = useState(25)
  const [state, setState] = useState({ key: '', total: 0, items: [], error: '' })
  const requestKey = `${page}-${rowsPerPage}`

  useEffect(() => {
    let active = true
    adminRequest(
      `/api/admin/tests/${test.test_id}/items?offset=${page * rowsPerPage}&limit=${rowsPerPage}`,
      adminKey,
    )
      .then((result) => {
        if (active) {
          setState({ key: requestKey, total: result.total ?? 0, items: result.items ?? [], error: '' })
        }
      })
      .catch((cause) => {
        if (active) setState({ key: requestKey, total: 0, items: [], error: cause.message })
      })
    return () => { active = false }
  }, [test.test_id, adminKey, page, rowsPerPage, requestKey])

  const loading = state.key !== requestKey

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="md" scroll="paper" aria-labelledby="test-items-title">
      <DialogTitle id="test-items-title">
        {test.name}
        <Typography variant="body2" color="text.secondary">
          {test.key} · {test.item_count} items
        </Typography>
      </DialogTitle>
      <DialogContent dividers>
        {state.error && <Alert severity="error">{state.error}</Alert>}
        {loading ? (
          <Box sx={{ py: 4 }}>
            <CircularProgress size={28} aria-label="Loading items" />
          </Box>
        ) : state.items.length === 0 && !state.error ? (
          <Typography color="text.secondary">This test has no items.</Typography>
        ) : (
          state.items.map((item) => (
            <Box key={item.item_id ?? item.external_id}>
              <ItemPreview item={item} heading={`#${item.position} · ${item.external_id}`} />
              {item.metadata && Object.keys(item.metadata).length > 0 && (
                <Stack direction="row" spacing={0.5} useFlexGap flexWrap="wrap" sx={{ pb: 1.5, mt: -1 }}>
                  {Object.entries(item.metadata).map(([key, value]) => (
                    <Chip
                      key={key}
                      size="small"
                      variant="outlined"
                      label={`${key}: ${typeof value === 'string' ? value : JSON.stringify(value)}`}
                      sx={{ maxWidth: '100%' }}
                    />
                  ))}
                </Stack>
              )}
            </Box>
          ))
        )}
      </DialogContent>
      <TablePagination
        component="div"
        count={state.total}
        page={state.total === 0 ? 0 : page}
        onPageChange={(_, value) => setPage(value)}
        rowsPerPage={rowsPerPage}
        onRowsPerPageChange={(event) => {
          setRowsPerPage(Number(event.target.value))
          setPage(0)
        }}
        rowsPerPageOptions={[25, 50, 100]}
      />
      <DialogActions sx={{ px: 3, pb: 2.5 }}>
        <Button variant="outlined" color="inherit" onClick={onClose}>Close</Button>
      </DialogActions>
    </Dialog>
  )
}

export default AdminTestsPanel
