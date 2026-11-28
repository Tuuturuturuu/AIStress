import { useCallback, useEffect, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogContentText,
  DialogTitle,
  FormControl,
  InputLabel,
  MenuItem,
  Select,
  Stack,
  TextField,
  Typography,
} from '@mui/material'
import { adminRequest } from './api.js'

const categories = [
  'AUDIO',
  'VIDEO',
  'IMAGE',
  'CONVERSACIONAL',
  'OPEN_SOURCE',
  'ESPECIALIZADO_EN_RAZONAMIENTO',
]
const runtimes = ['OPENAI', 'ANTHROPIC', 'OTHER']
const capabilityOptions = [
  'text',
  'image',
  'audio',
  'video',
  'tools',
  'embeddings',
  'reasoning',
]
const MIN_MODEL_YEAR = 1950
const COUNTRY_MAX_LENGTH = 120
// Evaluated once per page load, which is precise enough for a release-year upper bound.
const MAX_MODEL_YEAR = new Date().getFullYear() + 1

// Country and year are required for external models; Ollama models may leave them empty on edit.
function validateOrigin(form, required) {
  const errors = {}
  const country = form.country.trim()
  const yearText = String(form.year).trim()
  if (!country) {
    if (required) errors.country = 'Enter the country of origin.'
  } else if (country.length > COUNTRY_MAX_LENGTH) {
    errors.country = `Use ${COUNTRY_MAX_LENGTH} characters or fewer.`
  }

  if (!yearText) {
    if (required) errors.year = 'Enter the release year.'
  } else {
    const year = Number(yearText)
    if (!Number.isInteger(year) || year < MIN_MODEL_YEAR || year > MAX_MODEL_YEAR) {
      errors.year = `Enter a whole year between ${MIN_MODEL_YEAR} and ${MAX_MODEL_YEAR}.`
    }
  }
  return errors
}

function AdminModelsPanel({ adminKey }) {
  const [models, setModels] = useState([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [modelDialog, setModelDialog] = useState(null)
  const [deactivationTarget, setDeactivationTarget] = useState(null)
  const [form, setForm] = useState(emptyExternalModel())
  const [showValidation, setShowValidation] = useState(false)

  const originRequired = !(modelDialog?.mode === 'edit' && modelDialog.model.runtime === 'OLLAMA')
  const originErrors = validateOrigin(form, originRequired)
  const visibleOriginErrors = showValidation ? originErrors : {}

  // Replace the browser's validation bubble with inline helper text for these fields.
  const handleOriginInvalid = (event) => {
    event.preventDefault()
    setShowValidation(true)
  }

  const loadModels = useCallback(async () => {
    setError('')
    try {
      setModels(await adminRequest('/api/admin/models', adminKey))
    } catch (cause) {
      setError(cause.message)
    } finally {
      setLoading(false)
    }
  }, [adminKey])

  useEffect(() => {
    const timeoutId = window.setTimeout(loadModels, 0)
    return () => window.clearTimeout(timeoutId)
  }, [loadModels])

  const saveExternalModel = async (event) => {
    event.preventDefault()
    if (Object.keys(originErrors).length > 0) {
      setShowValidation(true)
      return
    }
    const country = form.country.trim()
    const yearText = String(form.year).trim()
    const origin = {
      ...(country ? { country } : {}),
      ...(yearText ? { year: Number(yearText) } : {}),
    }
    setBusy(true)
    setError('')
    try {
      if (modelDialog?.mode === 'edit') {
        await adminRequest(`/api/admin/models/${modelDialog.model.model_id}`, adminKey, {
          method: 'PATCH',
          body: JSON.stringify({
            name: form.name,
            version: form.version,
            provider: form.provider,
            category: form.category,
            description: form.description,
            capabilities: form.capabilities,
            parameter_size: form.parameter_size.trim() || null,
            ...origin,
          }),
        })
      } else {
        await adminRequest('/api/admin/models', adminKey, {
          method: 'POST',
          body: JSON.stringify({
            name: form.name,
            version: form.version,
            provider: form.provider,
            runtime: form.runtime,
            category: form.category,
            description: form.description,
            capabilities: form.capabilities,
            parameter_size: form.parameter_size.trim() || null,
            country,
            year: Number(yearText),
          }),
        })
      }
      setModelDialog(null)
      setMessage('Model saved.')
      await loadModels()
    } catch (cause) {
      setError(cause.message)
    } finally {
      setBusy(false)
    }
  }

  const setModelActive = async (model, isActive) => {
    setBusy(true)
    setError('')
    try {
      await adminRequest(`/api/admin/models/${model.model_id}`, adminKey, {
        method: 'PATCH',
        body: JSON.stringify({ is_active: isActive }),
      })
      setMessage(isActive ? 'Model reactivated.' : 'Model deactivated.')
      await loadModels()
      return true
    } catch (cause) {
      setError(cause.message)
      return false
    } finally {
      setBusy(false)
    }
  }

  const refreshCatalog = async () => {
    setBusy(true)
    setError('')
    setMessage('')
    try {
      await loadModels()
    } catch (cause) {
      setError(cause.message)
    } finally {
      setBusy(false)
    }
  }

  const openCreateExternal = () => {
    setForm(emptyExternalModel())
    setShowValidation(false)
    setModelDialog({ mode: 'create' })
  }

  const openEdit = (model) => {
    setForm({
      name: model.name,
      version: model.version,
      provider: model.provider,
      runtime: model.runtime,
      category: model.category,
      description: model.description ?? '',
      capabilities: model.capabilities ?? [],
      parameter_size: model.parameter_size ?? '',
      country: model.country ?? '',
      year: model.year != null ? String(model.year) : '',
    })
    setShowValidation(false)
    setModelDialog({ mode: 'edit', model })
  }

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
            AI Models
          </Typography>
          <Typography color="text.secondary" sx={{ maxWidth: 640 }}>
            Add and manage external provider models for the public catalog.
          </Typography>
        </Box>
        <Stack
          direction={{ xs: 'column', sm: 'row' }}
          spacing={1}
          sx={{ width: { xs: '100%', sm: 'auto' } }}
        >
          <Button variant="contained" onClick={openCreateExternal} disabled={busy}>
            Add external model
          </Button>
          <Button variant="outlined" color="inherit" onClick={refreshCatalog} disabled={busy}>
            Refresh catalog
          </Button>
        </Stack>
      </Box>
      {error && <Alert severity="error">{error}</Alert>}
      {message && <Alert severity="success">{message}</Alert>}
      {loading ? (
        <Box sx={{ py: 4, color: 'text.secondary' }}>
          <CircularProgress size={28} aria-label="Loading model catalog" />
        </Box>
      ) : models.length === 0 ? (
        <Box className="surface-muted" sx={{ px: 3, py: 5, textAlign: 'center' }}>
          <Typography color="text.secondary">No models are registered yet.</Typography>
        </Box>
      ) : (
        <Box className="form-grid">
          {models.map((model) => (
            <Card key={model.model_id} className="status-card" sx={{ display: 'flex' }}>
              <CardContent sx={{ display: 'flex', flexDirection: 'column', flexGrow: 1, minWidth: 0 }}>
                <Stack spacing={2} sx={{ flexGrow: 1 }}>
                  <Stack
                    direction="row"
                    justifyContent="space-between"
                    alignItems="flex-start"
                    spacing={1.5}
                  >
                    <Box sx={{ minWidth: 0 }}>
                      <Typography variant="h6" component="h3" sx={{ overflowWrap: 'anywhere' }}>
                        {model.name}
                      </Typography>
                      <Typography
                        variant="body2"
                        color="text.secondary"
                        sx={{ overflowWrap: 'anywhere' }}
                      >
                        {model.provider} · {model.version}
                      </Typography>
                    </Box>
                    <Chip
                      size="small"
                      variant="outlined"
                      color={model.is_active ? 'success' : 'default'}
                      label={model.is_active ? 'Catalog active' : 'Inactive'}
                      sx={{ flexShrink: 0 }}
                    />
                  </Stack>
                  <Stack direction="row" spacing={0.75} useFlexGap flexWrap="wrap">
                    <Chip size="small" label={model.runtime} />
                    <Chip size="small" label={model.category} sx={{ maxWidth: '100%' }} />
                    {model.parameter_size && <Chip size="small" label={model.parameter_size} />}
                    {model.country && (
                      <Chip size="small" label={model.country} sx={{ maxWidth: '100%' }} />
                    )}
                    {model.year != null && <Chip size="small" label={model.year} />}
                  </Stack>
                  <Typography
                    variant="body2"
                    color={model.description ? 'text.primary' : 'text.secondary'}
                    sx={{ flexGrow: 1, overflowWrap: 'anywhere' }}
                  >
                    {model.description || 'No description provided.'}
                  </Typography>
                  <Stack
                    direction="row"
                    spacing={1}
                    sx={{ pt: 2, borderTop: 1, borderColor: 'divider' }}
                  >
                    <Button
                      size="small"
                      variant="outlined"
                      color="inherit"
                      onClick={() => openEdit(model)}
                      disabled={busy}
                    >
                      Edit
                    </Button>
                    <Button
                      size="small"
                      variant="outlined"
                      color={model.is_active ? 'error' : 'inherit'}
                      onClick={() => {
                        if (model.is_active) setDeactivationTarget(model)
                        else setModelActive(model, true)
                      }}
                      disabled={busy}
                    >
                      {model.is_active ? 'Deactivate' : 'Reactivate'}
                    </Button>
                  </Stack>
                </Stack>
              </CardContent>
            </Card>
          ))}
        </Box>
      )}

      <Dialog
        open={Boolean(deactivationTarget)}
        onClose={() => {
          if (!busy) setDeactivationTarget(null)
        }}
      >
        <DialogTitle>Deactivate this model?</DialogTitle>
        <DialogContent>
          <DialogContentText>
            {deactivationTarget?.name} will be hidden from the public catalog and new evaluations.
            Existing configurations and evaluation history will be preserved.
          </DialogContentText>
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2.5 }}>
          <Button
            variant="outlined"
            color="inherit"
            onClick={() => setDeactivationTarget(null)}
            disabled={busy}
          >
            Cancel
          </Button>
          <Button
            color="error"
            variant="contained"
            disabled={busy}
            onClick={async () => {
              const succeeded = await setModelActive(deactivationTarget, false)
              if (succeeded) setDeactivationTarget(null)
            }}
          >
            Deactivate
          </Button>
        </DialogActions>
      </Dialog>

      <Dialog
        open={Boolean(modelDialog)}
        onClose={() => {
          if (!busy) setModelDialog(null)
        }}
        fullWidth
        maxWidth="sm"
      >
        <Box component="form" onSubmit={saveExternalModel}>
          <DialogTitle>
            {modelDialog?.mode === 'edit' ? 'Edit model' : 'Add external model'}
          </DialogTitle>
          <DialogContent>
            <Stack spacing={2} sx={{ pt: 1 }}>
              <TextField
                label="Model name"
                value={form.name}
                onChange={(event) => setForm({ ...form, name: event.target.value })}
                required
              />
              <TextField
                label="Version"
                value={form.version}
                onChange={(event) => setForm({ ...form, version: event.target.value })}
                required
              />
              <TextField
                label="Provider"
                value={form.provider}
                onChange={(event) => setForm({ ...form, provider: event.target.value })}
                required
              />
              {modelDialog?.mode !== 'edit' && (
                <TextField
                  select
                  label="Runtime"
                  value={form.runtime}
                  onChange={(event) => setForm({ ...form, runtime: event.target.value })}
                >
                  {runtimes.map((runtime) => <MenuItem key={runtime} value={runtime}>{runtime}</MenuItem>)}
                </TextField>
              )}
              <TextField
                select
                label="Category"
                value={form.category}
                onChange={(event) => setForm({ ...form, category: event.target.value })}
                required
                disabled={modelDialog?.mode === 'edit' && modelDialog.model.runtime === 'OLLAMA'}
                helperText={modelDialog?.model?.runtime === 'OLLAMA'
                  ? 'Ollama categories are derived from model capabilities.'
                  : undefined}
              >
                {categories.map((category) => (
                  <MenuItem key={category} value={category}>{category}</MenuItem>
                ))}
              </TextField>
              <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
                <TextField
                  label="Country of origin"
                  value={form.country}
                  onChange={(event) => setForm({ ...form, country: event.target.value })}
                  required={originRequired}
                  placeholder="United States"
                  error={Boolean(visibleOriginErrors.country)}
                  helperText={visibleOriginErrors.country ?? 'Where the model was developed'}
                  sx={{ flex: 2 }}
                  slotProps={{
                    htmlInput: {
                      maxLength: COUNTRY_MAX_LENGTH,
                      onInvalid: handleOriginInvalid,
                    },
                  }}
                />
                <TextField
                  label="Year"
                  type="number"
                  value={form.year}
                  onChange={(event) => setForm({ ...form, year: event.target.value })}
                  required={originRequired}
                  placeholder="2024"
                  error={Boolean(visibleOriginErrors.year)}
                  helperText={visibleOriginErrors.year ?? `${MIN_MODEL_YEAR}–${MAX_MODEL_YEAR}`}
                  sx={{ flex: 1 }}
                  slotProps={{
                    htmlInput: {
                      min: MIN_MODEL_YEAR,
                      max: MAX_MODEL_YEAR,
                      step: 1,
                      inputMode: 'numeric',
                      onInvalid: handleOriginInvalid,
                    },
                  }}
                />
              </Stack>
              <TextField
                label="Parameter size"
                value={form.parameter_size}
                onChange={(event) => setForm({ ...form, parameter_size: event.target.value })}
                helperText="e.g. 70B, or leave empty if undisclosed"
                slotProps={{ htmlInput: { maxLength: 80 } }}
              />
              <TextField
                label="Description"
                value={form.description}
                onChange={(event) => setForm({ ...form, description: event.target.value })}
                required
                multiline
                minRows={3}
              />
              {!(modelDialog?.mode === 'edit' && modelDialog.model.runtime === 'OLLAMA') && (
                <FormControl fullWidth>
                  <InputLabel id="model-capabilities-label">Capabilities</InputLabel>
                  <Select
                    labelId="model-capabilities-label"
                    multiple
                    label="Capabilities"
                    value={form.capabilities}
                    onChange={(event) => setForm({
                      ...form,
                      capabilities: event.target.value,
                    })}
                    renderValue={(selected) => selected.join(', ')}
                  >
                    {capabilityOptions.map((capability) => (
                      <MenuItem key={capability} value={capability}>{capability}</MenuItem>
                    ))}
                  </Select>
                </FormControl>
              )}
            </Stack>
          </DialogContent>
          <DialogActions sx={{ px: 3, pb: 2.5 }}>
            <Button
              variant="outlined"
              color="inherit"
              onClick={() => setModelDialog(null)}
              disabled={busy}
            >
              Cancel
            </Button>
            <Button type="submit" variant="contained" disabled={busy}>
              Save model
            </Button>
          </DialogActions>
        </Box>
      </Dialog>
    </Stack>
  )
}

function emptyExternalModel() {
  return {
    name: '',
    version: '',
    provider: '',
    runtime: 'OPENAI',
    category: 'CONVERSACIONAL',
    description: '',
    capabilities: [],
    parameter_size: '',
    country: '',
    year: '',
  }
}

export default AdminModelsPanel
