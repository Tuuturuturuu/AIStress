import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  CircularProgress,
  Drawer,
  FormControl,
  InputAdornment,
  InputLabel,
  MenuItem,
  Select,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Tab,
  Tabs,
  TextField,
  Typography,
} from '@mui/material'
import PlayArrowRounded from '@mui/icons-material/PlayArrowRounded'
import RefreshRounded from '@mui/icons-material/RefreshRounded'
import SearchRounded from '@mui/icons-material/SearchRounded'
import { useNavigate } from 'react-router-dom'
import AppHeader from './AppHeader.jsx'
import ModelFamilyMark from './ModelFamilyMark.jsx'
import { modelFamilyCssVars } from './modelFamilies.js'
import { QUANTIZATION_TONE, REASONING_TONE, isReasoningTag } from './tones.js'
import { request } from './api.js'
import { useAuth } from './useAuth.js'
import './ModelsPage.css'

const categoryLabels = {
  AUDIO: 'Audio',
  VIDEO: 'Video',
  IMAGE: 'Image',
  CONVERSACIONAL: 'Conversational',
  OPEN_SOURCE: 'Open source',
  ESPECIALIZADO_EN_RAZONAMIENTO: 'Reasoning',
}

const sortOptions = [
  { value: 'name', label: 'Name' },
  { value: 'provider', label: 'Provider' },
  { value: 'runtime', label: 'Management' },
  { value: 'category', label: 'Category' },
]

const isLocalModel = (model) => model.runtime === 'OLLAMA'

// true / false when known, undefined when there is no status data for the model.
function getConnectionStatus(model, statusByModel, externalStatusByModel) {
  return isLocalModel(model)
    ? statusByModel[model.model_id]
    : externalStatusByModel[model.model_id]
}

// Status key matching the short labels shown by ConnectionChip; used by the Connection filter.
function getConnectionStatusKey(model, statusByModel, externalStatusByModel) {
  const status = getConnectionStatus(model, statusByModel, externalStatusByModel)
  if (status === undefined) return 'unknown'
  if (isLocalModel(model)) return status ? 'available' : 'unavailable'
  return status ? 'configured' : 'not_configured'
}

const connectionFilterOptions = ['available', 'unavailable', 'configured', 'not_configured', 'unknown']

const connectionFilterLabels = {
  available: 'Available',
  unavailable: 'Unavailable',
  configured: 'Configured',
  not_configured: 'Not configured',
  unknown: 'Unknown',
}

const connectionLabels = {
  local: {
    short: { true: 'Available', false: 'Unavailable', unknown: 'Unknown' },
    detailed: {
      true: 'Available in Ollama',
      false: 'Unavailable in Ollama',
      unknown: 'Status not checked',
    },
  },
  external: {
    short: { true: 'Configured', false: 'Not configured', unknown: 'Unknown' },
    detailed: {
      true: 'API configured',
      false: 'API not configured',
      unknown: 'Configuration status unknown',
    },
  },
}

// Small colored dot in one of the shared status tones (accents.css).
function StatusDot({ tone }) {
  return <span className={`models-status-dot models-status-dot--${tone}`} aria-hidden="true" />
}

// Capability → dot color class (models-cap-dot--*). Unknown capabilities get a gray dot.
const capabilityDotTones = {
  completion: 'neutral',
  chat: 'neutral',
  text: 'neutral',
  tools: 'info',
  vision: 'rose',
  image: 'rose',
  embedding: 'teal',
  embeddings: 'teal',
  insert: 'success',
  audio: 'orange',
  video: 'orange',
  code: 'amber',
}

function ConnectionChip({ model, status, detailed = false, sx }) {
  const labels = connectionLabels[isLocalModel(model) ? 'local' : 'external'][
    detailed ? 'detailed' : 'short'
  ]
  const key = status === undefined ? 'unknown' : String(Boolean(status))
  const tone = status === undefined ? 'neutral' : status ? 'success' : 'warning'
  return (
    <Chip
      size={detailed ? 'medium' : 'small'}
      variant="outlined"
      icon={<StatusDot tone={tone} />}
      label={labels[key]}
      className={`models-connection-chip tone-chip tone-${tone}`}
      sx={sx}
    />
  )
}

function DeploymentChip({ model, size = 'small' }) {
  const local = isLocalModel(model)
  return (
    <Chip
      size={size}
      variant="outlined"
      label={local ? 'Local' : 'External'}
      className={`models-deployment-chip models-deployment-chip--${local ? 'local' : 'external'}`}
    />
  )
}

// Neutral gray metadata chip (category, provider, parameter size).
function MetaChip({ label, size = 'small' }) {
  return <Chip size={size} label={label} className="models-meta-chip" />
}

// Outlined chip for capability tags with a small colored dot; reasoning ("thinking") tags
// get the reasoning badge tint instead.
function TagChip({ label }) {
  if (isReasoningTag(label)) {
    return (
      <Chip
        size="small"
        variant="outlined"
        label={label}
        className={`models-tag-chip tone-chip tone-${REASONING_TONE}`}
      />
    )
  }
  const dotTone = capabilityDotTones[String(label).toLowerCase()] ?? 'neutral'
  return (
    <Chip
      size="small"
      variant="outlined"
      label={label}
      icon={<span className={`models-cap-dot models-cap-dot--${dotTone}`} aria-hidden="true" />}
      className="models-tag-chip"
    />
  )
}

function ModelsPage() {
  const { user, loading: authLoading } = useAuth()
  const navigate = useNavigate()
  const [models, setModels] = useState([])
  const [statusByModel, setStatusByModel] = useState({})
  const [externalStatusByModel, setExternalStatusByModel] = useState({})
  const [serverAvailable, setServerAvailable] = useState(null)
  const [statusError, setStatusError] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [search, setSearch] = useState('')
  const [provider, setProvider] = useState('')
  const [category, setCategory] = useState('')
  const [capability, setCapability] = useState('')
  const [connection, setConnection] = useState('')
  const [sort, setSort] = useState('name')
  const [view, setView] = useState(1)
  const [selectedModel, setSelectedModel] = useState(null)
  const [refreshing, setRefreshing] = useState(false)
  const [testingConnection, setTestingConnection] = useState(false)
  const [connectionTestResult, setConnectionTestResult] = useState(null)
  const [connectionTestError, setConnectionTestError] = useState('')

  useEffect(() => {
    setConnectionTestResult(null)
    setConnectionTestError('')
  }, [selectedModel?.model_id])

  const query = useMemo(() => {
    const params = new URLSearchParams()
    if (search.trim()) params.set('q', search.trim())
    if (provider) params.set('provider', provider)
    if (category) params.set('category', category)
    if (capability) params.set('capability', capability)
    params.set('sort', sort)
    return params.toString()
  }, [search, provider, category, capability, sort])

  const loadModels = useCallback(async () => {
    setError('')
    try {
      const result = await request(`/api/models?${query}`)
      setModels(result)
    } catch (cause) {
      setError(cause.message)
    } finally {
      setLoading(false)
    }
  }, [query])

  const refreshOllamaStatus = useCallback(async () => {
    try {
      const result = await request('/api/models/status/ollama')
      setServerAvailable(result.server_available)
      setStatusError(result.error ?? '')
      setStatusByModel(
        result.server_available
          ? Object.fromEntries(result.models.map((item) => [item.model_id, item.available]))
          : {},
      )
    } catch (cause) {
      setServerAvailable(false)
      setStatusByModel({})
      setStatusError(cause.message)
    }
  }, [])

  const refreshExternalStatus = useCallback(async () => {
    try {
      const result = await request('/api/models/status/external')
      const entries = Array.isArray(result?.models) ? result.models : []
      setExternalStatusByModel(
        Object.fromEntries(entries.map((item) => [item.model_id, Boolean(item.configured)])),
      )
    } catch {
      // Unknown status: leave external models as "Unknown" without breaking the page.
      setExternalStatusByModel({})
    }
  }, [])

  const testConnection = async () => {
    if (!selectedModel) return
    setTestingConnection(true)
    setConnectionTestResult(null)
    setConnectionTestError('')
    try {
      const result = await request(
        `/api/models/${selectedModel.model_id}/test-connection`,
        { method: 'POST' },
      )
      setConnectionTestResult(result)
    } catch (cause) {
      setConnectionTestError(cause.message)
    } finally {
      setTestingConnection(false)
    }
  }

  const refreshStatus = useCallback(async () => {
    if (!user || authLoading) return
    setRefreshing(true)
    setStatusError('')
    try {
      await Promise.all([refreshOllamaStatus(), refreshExternalStatus()])
    } finally {
      setRefreshing(false)
    }
  }, [user, authLoading, refreshOllamaStatus, refreshExternalStatus])

  useEffect(() => {
    const timeoutId = window.setTimeout(loadModels, 0)
    return () => window.clearTimeout(timeoutId)
  }, [loadModels])

  useEffect(() => {
    if (!user || authLoading) return undefined
    const initialTimeoutId = window.setTimeout(refreshStatus, 0)
    const intervalId = window.setInterval(refreshStatus, 60_000)
    return () => {
      window.clearTimeout(initialTimeoutId)
      window.clearInterval(intervalId)
    }
  }, [user, authLoading, refreshStatus])

  const providers = [...new Set(models.map((item) => item.provider).filter(Boolean))].sort()
  const categories = [...new Set(models.map((item) => item.category).filter(Boolean))].sort()
  const capabilities = [
    ...new Set(models.flatMap((item) => item.capabilities ?? [])),
  ].sort()

  // Connection status is only fetched for logged-in users, so the filter only applies to them.
  const filteredModels = useMemo(() => {
    if (!user || !connection) return models
    return models.filter(
      (model) => getConnectionStatusKey(model, statusByModel, externalStatusByModel) === connection,
    )
  }, [models, user, connection, statusByModel, externalStatusByModel])

  const clearFilters = () => {
    setProvider('')
    setCategory('')
    setCapability('')
    setConnection('')
    setSearch('')
  }

  const serverTone = serverAvailable === null ? 'neutral' : serverAvailable ? 'success' : 'danger'
  const serverLabel = serverAvailable === null
    ? 'Checking Ollama…'
    : serverAvailable
      ? 'Ollama server connected'
      : 'Ollama server unavailable'

  return (
    <Box className="app-shell">
      <AppHeader />
      <Box component="main" className="page-container main-content models-page">
        <header className="page-header">
          <div>
            <h1 className="page-title">AI Models</h1>
            <p className="page-subtitle">
              Browse active models and compare their providers, capabilities, and technical details.
            </p>
          </div>
          {user && (
            <div className="models-server-status">
              <span className="models-server-status__label" role="status">
                <StatusDot tone={serverTone} />
                {serverLabel}
              </span>
              <Button
                size="small"
                variant="outlined"
                color="inherit"
                onClick={refreshStatus}
                disabled={refreshing}
                aria-busy={refreshing}
                startIcon={
                  <RefreshRounded
                    className={refreshing ? 'models-refresh-icon models-refresh-icon--spinning' : 'models-refresh-icon'}
                  />
                }
                className="models-refresh-button"
              >
                {refreshing ? 'Refreshing…' : 'Refresh status'}
              </Button>
            </div>
          )}
        </header>

        {user && statusError && (
          <Typography variant="body2" color="error" className="models-status-error">
            {statusError}
          </Typography>
        )}

        <TextField
          label="Search name, provider, or description"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          fullWidth
          className="models-search-field"
          slotProps={{
            input: {
              startAdornment: (
                <InputAdornment position="start">
                  <SearchRounded fontSize="small" className="models-search-icon" />
                </InputAdornment>
              ),
            },
          }}
        />

        {error && <Alert severity="error" className="models-alert">{error}</Alert>}

        <Box className="models-catalog-layout">
          <aside className="models-filter-panel" aria-label="Filter models">
            <div className="models-filter-header">
              <h2 className="models-filter-title">Filters</h2>
              <Button size="small" variant="text" onClick={clearFilters}>
                Clear filters
              </Button>
            </div>

            <FilterGroup label="Source">
              <FilterSelect
                label="Provider / family"
                value={provider}
                options={providers}
                onChange={setProvider}
              />
            </FilterGroup>

            <FilterGroup label="Type">
              <FilterSelect
                label="Category"
                value={category}
                options={categories}
                labels={categoryLabels}
                onChange={setCategory}
              />
              <FilterSelect
                label="Capability"
                value={capability}
                options={capabilities}
                onChange={setCapability}
              />
            </FilterGroup>

            {user && (
              <FilterGroup label="Availability">
                <FilterSelect
                  label="Connection"
                  value={connection}
                  options={connectionFilterOptions}
                  labels={connectionFilterLabels}
                  onChange={setConnection}
                />
              </FilterGroup>
            )}
          </aside>

          <Box className="models-results">
            <div className="models-toolbar">
              <div className="models-toolbar-meta">
                <Typography variant="body2" className="models-count">
                  <strong>{filteredModels.length}</strong> active {filteredModels.length === 1 ? 'model' : 'models'}
                </Typography>
                <FormControl size="small" className="models-sort-control">
                  <InputLabel id="model-sort-label">Sort by</InputLabel>
                  <Select
                    labelId="model-sort-label"
                    label="Sort by"
                    value={sort}
                    onChange={(event) => setSort(event.target.value)}
                  >
                    {sortOptions.map((option) => (
                      <MenuItem key={option.value} value={option.value}>{option.label}</MenuItem>
                    ))}
                  </Select>
                </FormControl>
              </div>
              <Tabs
                value={view}
                onChange={(_, value) => setView(value)}
                aria-label="Model display"
                className="models-view-tabs"
              >
                <Tab label="Cards" />
                <Tab label="Table" />
              </Tabs>
            </div>
            {loading ? (
              <Box className="models-loading">
                <CircularProgress size={28} aria-label="Loading models" />
              </Box>
            ) : filteredModels.length === 0 ? (
              <div className="models-empty">
                <Typography fontWeight={600}>No models found</Typography>
                <Typography variant="body2" className="muted">
                  No active models match your filters. The catalog may not have been populated yet.
                </Typography>
              </div>
            ) : view === 0 ? (
              <Box className="models-card-grid">
                {filteredModels.map((model) => (
                  <ModelCard
                    key={model.model_id}
                    model={model}
                    status={getConnectionStatus(model, statusByModel, externalStatusByModel)}
                    showStatus={Boolean(user)}
                    onOpen={() => setSelectedModel(model)}
                  />
                ))}
              </Box>
            ) : (
              <ModelTable
                models={filteredModels}
                statusByModel={statusByModel}
                externalStatusByModel={externalStatusByModel}
                showStatus={Boolean(user)}
                onOpen={setSelectedModel}
              />
            )}
          </Box>
        </Box>
      </Box>
      <Drawer
        anchor="right"
        open={Boolean(selectedModel)}
        onClose={() => setSelectedModel(null)}
        slotProps={{
          paper: {
            sx: {
              width: { xs: '100%', sm: 480, md: 'max(480px, 33.333vw)' },
              maxWidth: '100%',
              p: 0,
              bgcolor: 'background.default',
              boxSizing: 'border-box',
              overflowX: 'hidden',
            },
          },
        }}
      >
        {selectedModel && (
          <Box className="model-details-drawer" style={modelFamilyCssVars(selectedModel)}>
            <div className="model-details-topbar">
              <p className="page-eyebrow model-details-eyebrow">Model details</p>
              <Button
                size="small"
                variant="text"
                onClick={() => setSelectedModel(null)}
                aria-label="Close model details"
              >
                Close
              </Button>
            </div>

            <div className="model-details-heading">
              <ModelFamilyMark model={selectedModel} size="lg" />
              <div className="model-details-heading-text">
                <Typography variant="h4" component="h2" className="model-details-name">
                  {selectedModel.name}
                </Typography>
                {selectedModel.version && (
                  <Typography className="model-details-version">{selectedModel.version}</Typography>
                )}
              </div>
            </div>

            <div className="model-details-chips">
              <DeploymentChip model={selectedModel} size="medium" />
              <MetaChip size="medium" label={selectedModel.provider} />
              <MetaChip
                size="medium"
                label={categoryLabels[selectedModel.category] ?? selectedModel.category}
              />
            </div>

            {user && (
              <ConnectionChip
                model={selectedModel}
                status={getConnectionStatus(selectedModel, statusByModel, externalStatusByModel)}
                detailed
                sx={{ alignSelf: 'flex-start' }}
              />
            )}
            {user && isLocalModel(selectedModel) && (
              statusError ? (
                <Alert severity="error">{statusError}</Alert>
              ) : statusByModel[selectedModel.model_id] === false ? (
                <Alert severity="warning">
                  This model is not currently installed on the configured Ollama server.
                </Alert>
              ) : null
            )}
            {user && !isLocalModel(selectedModel)
              && externalStatusByModel[selectedModel.model_id] === false && (
              <Alert severity="warning">
                There is no API configuration for this model for you or your organization yet.
              </Alert>
            )}

            {/* Only local Ollama models can be evaluated; the wizard opens with this model selected. */}
            <div className="model-details-actions">
              <div className="model-details-action-buttons">
                <Button
                  variant="contained"
                  size="large"
                  startIcon={<PlayArrowRounded />}
                  onClick={() => navigate(`/evaluations?tab=new&model=${selectedModel.model_id}`)}
                  disabled={!isLocalModel(selectedModel)}
                  aria-describedby="model-run-evaluation-note"
                  className="model-details-run-button"
                >
                  Run evaluation
                </Button>
                <Button
                  variant="outlined"
                  size="large"
                  startIcon={<PlayArrowRounded />}
                  onClick={testConnection}
                  disabled={!user || !isLocalModel(selectedModel) || testingConnection}
                  aria-busy={testingConnection}
                >
                  {testingConnection ? 'Testing connection…' : 'Test Connection'}
                </Button>
              </div>
              <Typography
                variant="caption"
                component="p"
                id="model-run-evaluation-note"
                className="model-details-run-note"
              >
                {!isLocalModel(selectedModel)
                  ? 'Only Ollama models can be evaluated for now.'
                  : user
                    ? 'Opens the evaluation wizard with this model selected.'
                    : 'Log in to run an evaluation with this model.'}
              </Typography>
              {!isLocalModel(selectedModel) && (
                <Typography variant="caption" component="p" className="model-details-run-note">
                  Connection testing for external models is not available yet.
                </Typography>
              )}
              {isLocalModel(selectedModel) && !user && (
                <Typography variant="caption" component="p" className="model-details-run-note">
                  Log in to test this model.
                </Typography>
              )}
              {connectionTestError && (
                <Alert severity="error">{connectionTestError}</Alert>
              )}
              {connectionTestResult?.model_id === selectedModel.model_id && (
                <Alert severity="success">
                  <Typography fontWeight={700}>
                    The model responded in {connectionTestResult.duration_ms} ms.
                  </Typography>
                  <Typography variant="body2" sx={{ mt: 0.5, overflowWrap: 'anywhere' }}>
                    {connectionTestResult.response}
                  </Typography>
                </Alert>
              )}
            </div>

            <section className="model-details-section">
              <h3 className="model-details-label">Description</h3>
              <Typography className="model-details-description">
                {selectedModel.description || 'No description provided.'}
              </Typography>
            </section>

            <section className="model-details-section">
              <h3 className="model-details-label">Technical details</h3>
              <dl className="model-details-list">
                <Detail label="Version" value={selectedModel.version} />
                <Detail label="Runtime" value={selectedModel.runtime} />
                <Detail label="Family" value={selectedModel.family} />
                <Detail label="Country of origin" value={selectedModel.country} />
                <Detail label="Year" value={selectedModel.year} />
                <Detail label="Parameter size" value={selectedModel.parameter_size} />
                <Detail label="Format" value={selectedModel.model_format} />
                <Detail
                  label="Quantization"
                  value={selectedModel.quantization}
                  tone={QUANTIZATION_TONE}
                />
              </dl>
            </section>

            <section className="model-details-section">
              <h3 className="model-details-label">Capabilities</h3>
              {(selectedModel.capabilities ?? []).length > 0 ? (
                <div className="model-chip-row">
                  {selectedModel.capabilities.map((item) => (
                    <TagChip key={item} label={item} />
                  ))}
                </div>
              ) : (
                <Typography variant="body2" className="muted">No capabilities listed.</Typography>
              )}
            </section>
          </Box>
        )}
      </Drawer>
    </Box>
  )
}

function FilterGroup({ label, children }) {
  return (
    <div className="models-filter-group">
      <p className="models-filter-label">{label}</p>
      <Stack spacing={1.5}>{children}</Stack>
    </div>
  )
}

function FilterSelect({ label, value, options, onChange, labels = {} }) {
  return (
    <FormControl fullWidth size="small">
      <InputLabel>{label}</InputLabel>
      <Select
        label={label}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      >
        <MenuItem value="">All</MenuItem>
        {options.map((option) => (
          <MenuItem key={option} value={option}>{labels[option] ?? option}</MenuItem>
        ))}
      </Select>
    </FormControl>
  )
}

function ModelCard({ model, status, showStatus, onOpen, compact = false }) {
  return (
    <Card
      className="model-card"
      variant="outlined"
      style={modelFamilyCssVars(model)}
      onClick={onOpen}
      role="button"
      tabIndex={0}
      onKeyDown={(event) => {
        if (event.key === 'Enter' || event.key === ' ') onOpen()
      }}
    >
      <CardContent className="model-card-content">
        <Box className="model-card-header">
          <Box className="model-card-title">
            <ModelFamilyMark model={model} className="model-card-mark" />
            <Typography
              variant={compact ? 'subtitle1' : 'h6'}
              component="span"
              className="model-card-name"
            >
              {model.name}
            </Typography>
            {model.version && (
              <Typography variant="body2" component="span" className="model-card-version">
                {model.version}
              </Typography>
            )}
          </Box>
          <Box className="model-card-badges">
            {showStatus && <ConnectionChip model={model} status={status} />}
            <DeploymentChip model={model} />
          </Box>
        </Box>
        {!compact && (
          <Typography variant="body2" className="model-card-description">
            {model.description || 'No description provided.'}
          </Typography>
        )}
        <div className="model-chip-row model-card-meta">
          <MetaChip label={categoryLabels[model.category] ?? model.category} />
          <MetaChip label={model.provider} />
          {model.parameter_size && <MetaChip label={model.parameter_size} />}
          {(model.capabilities ?? []).map((tag) => (
            <TagChip key={tag} label={tag} />
          ))}
        </div>
      </CardContent>
    </Card>
  )
}

function ModelTable({ models, statusByModel, externalStatusByModel, showStatus, onOpen }) {
  return (
    <TableContainer className="models-table-container">
      <Table aria-label="AI model catalog" className="models-table">
        <TableHead>
          <TableRow>
            <TableCell>Model</TableCell>
            <TableCell>Version</TableCell>
            <TableCell>Provider</TableCell>
            <TableCell>Category</TableCell>
            <TableCell>Country</TableCell>
            <TableCell>Year</TableCell>
            <TableCell>Management</TableCell>
            {showStatus && <TableCell>Connection</TableCell>}
          </TableRow>
        </TableHead>
        <TableBody>
          {models.map((model) => (
            <TableRow
              key={model.model_id}
              hover
              tabIndex={0}
              className="models-table-row"
              onClick={() => onOpen(model)}
              onKeyDown={(event) => {
                if (event.key === 'Enter' || event.key === ' ') onOpen(model)
              }}
            >
              <TableCell className="models-table-name-cell">
                <span className="models-table-name-wrap">
                  <ModelFamilyMark model={model} size="sm" />
                  <Typography variant="body2" fontWeight={700} className="models-table-name">
                    {model.name}
                  </Typography>
                </span>
              </TableCell>
              <TableCell>
                <Typography
                  variant="body2"
                  className="models-table-muted models-table-version"
                  title={model.version || undefined}
                >
                  {model.version || '—'}
                </Typography>
              </TableCell>
              <TableCell>
                <Typography variant="body2" className="models-table-wrap">{model.provider}</Typography>
              </TableCell>
              <TableCell>
                <MetaChip label={categoryLabels[model.category] ?? model.category} />
              </TableCell>
              <TableCell>
                <OptionalCell value={model.country} className="models-table-wrap" />
              </TableCell>
              <TableCell>
                <OptionalCell value={model.year} className="models-nowrap models-table-numeric" />
              </TableCell>
              <TableCell>
                <DeploymentChip model={model} />
              </TableCell>
              {showStatus && (
                <TableCell>
                  <ConnectionChip
                    model={model}
                    status={getConnectionStatus(model, statusByModel, externalStatusByModel)}
                  />
                </TableCell>
              )}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  )
}

// Table cell text with a muted em dash placeholder when the value is missing.
function OptionalCell({ value, className = '' }) {
  const missing = value === null || value === undefined || value === ''
  return (
    <Typography
      variant="body2"
      className={`${missing ? 'models-table-muted' : ''} ${className}`.trim()}
    >
      {missing ? '—' : value}
    </Typography>
  )
}

function Detail({ label, value, tone }) {
  if (!value) return null
  return (
    <div className="model-detail-row">
      <dt>{label}</dt>
      <dd>{tone ? <span className={`tone-badge tone-${tone}`}>{value}</span> : value}</dd>
    </div>
  )
}

export default ModelsPage
