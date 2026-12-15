// /results for a signed-in user: the history of evaluations that can be analyzed
// (finished ones, and cancelled ones with finished tests), from GET /api/evaluations.
// It adds a light search and a sort order, and the loading, error and empty states.
// The table itself is ResultsTable.jsx.

import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link as RouterLink } from 'react-router-dom'
import {
  Alert,
  Button,
  CircularProgress,
  FormControl,
  InputAdornment,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Stack,
  TextField,
  Typography,
} from '@mui/material'
import InsightsOutlined from '@mui/icons-material/InsightsOutlined'
import SearchRounded from '@mui/icons-material/SearchRounded'
import { request } from '../api.js'
import { isActiveStatus } from '../evaluations/statusLabels.js'
import { SORTS, filterBatches, isAnalyzableBatch, sortBatches } from './batchInfo.js'
import ResultsTable from './ResultsTable.jsx'

export default function ResultsList() {
  const [batches, setBatches] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [query, setQuery] = useState('')
  const [sort, setSort] = useState('newest')

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const list = await request('/api/evaluations')
      setBatches(Array.isArray(list) ? list : [])
      setError('')
    } catch (cause) {
      setError(cause.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    const timeoutId = window.setTimeout(load, 0)
    return () => window.clearTimeout(timeoutId)
  }, [load])

  const analyzable = useMemo(() => batches.filter(isAnalyzableBatch), [batches])
  const running = batches.filter((batch) => isActiveStatus(batch.status)).length
  const shown = useMemo(() => sortBatches(filterBatches(analyzable, query), sort), [analyzable, query, sort])

  if (loading) return <CircularProgress size={28} aria-label="Loading your evaluations" />

  if (error) {
    return (
      <Alert severity="error" action={<Button color="inherit" size="small" onClick={load}>Retry</Button>}>
        {error}
      </Alert>
    )
  }

  const runningNote = running > 0 && (
    <Alert severity="info" className="results-inline-alert">
      {running === 1 ? '1 evaluation is' : `${running} evaluations are`} still running. Results appear here when they finish.
      {' '}<RouterLink to="/evaluations?tab=history">See the history</RouterLink>
    </Alert>
  )

  if (analyzable.length === 0) {
    return (
      <>
        {runningNote}
        <Paper variant="outlined" className="rl-empty">
          <Stack spacing={1.5} sx={{ alignItems: 'flex-start' }}>
            <InsightsOutlined className="rl-empty-icon" aria-hidden="true" />
            <Typography variant="h6" component="h2">No results yet</Typography>
            <Typography variant="body2" color="text.secondary">
              Run an evaluation on your models. When it finishes, its analysis appears here.
            </Typography>
            <Button component={RouterLink} to="/evaluations?tab=new" variant="contained">New evaluation</Button>
          </Stack>
        </Paper>
      </>
    )
  }

  return (
    <section aria-label="Your evaluations">
      {runningNote}
      <div className="rl-toolbar">
        <TextField
          size="small"
          type="search"
          label="Search"
          placeholder="Name, model or test"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          className="rl-search"
          slotProps={{
            input: { startAdornment: <InputAdornment position="start"><SearchRounded fontSize="small" /></InputAdornment> },
            inputLabel: { shrink: true },
          }}
        />
        <FormControl size="small" className="rl-sort">
          <InputLabel id="rl-sort-label">Sort by</InputLabel>
          <Select labelId="rl-sort-label" label="Sort by" value={sort} onChange={(event) => setSort(event.target.value)}>
            {SORTS.map((option) => <MenuItem key={option.value} value={option.value}>{option.label}</MenuItem>)}
          </Select>
        </FormControl>
        <span className="rl-count" aria-live="polite">
          {shown.length === analyzable.length
            ? `${analyzable.length} ${analyzable.length === 1 ? 'evaluation' : 'evaluations'}`
            : `${shown.length} of ${analyzable.length}`}
        </span>
      </div>

      {shown.length === 0 ? (
        <Paper variant="outlined" className="rl-empty">
          <Typography variant="body2" color="text.secondary">No evaluation matches “{query.trim()}”.</Typography>
          <Button size="small" color="inherit" onClick={() => setQuery('')}>Clear search</Button>
        </Paper>
      ) : (
        <ResultsTable batches={shown} />
      )}
    </section>
  )
}
