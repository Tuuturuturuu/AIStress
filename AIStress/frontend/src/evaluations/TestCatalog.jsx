import { useEffect, useMemo, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Checkbox,
  Chip,
  CircularProgress,
  FormControlLabel,
  IconButton,
  InputAdornment,
  Paper,
  Stack,
  Switch,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TableSortLabel,
  TextField,
  Tooltip,
  Typography,
  useMediaQuery,
  useTheme,
} from '@mui/material'
import CloseRounded from '@mui/icons-material/CloseRounded'
import ExpandMoreRounded from '@mui/icons-material/ExpandMoreRounded'
import FactCheckOutlined from '@mui/icons-material/FactCheckOutlined'
import SearchRounded from '@mui/icons-material/SearchRounded'
import { useSearchParams } from 'react-router-dom'
import { DimensionDot } from '../Accents.jsx'
import { request } from '../api.js'
import { dimensionCssVars } from '../dimensionColors.js'
import TestDetailDrawer from './TestDetailDrawer.jsx'
import {
  countByDimension,
  filterTests,
  flattenCatalog,
  formatIdList,
  fullItems,
  groupByDimension,
  isEmptyDimension,
  parseIdList,
  quickSeconds,
  REFERENCE_MODEL_LABEL,
  selectionState,
  sortTests,
  sourceLabel,
  sourceTooltip,
  toggleMany,
  totalQuickSeconds,
} from './catalogTable.js'
import { MAX_TESTS, formatDuration } from './statusLabels.js'
import './evaluations.css'
import './catalogEmptyDimension.css'

// Fixed column widths (the Test column takes the rest). Hidden columns are not rendered,
// so colSpan on group rows always matches the real column count.
const widths = { key: 150, dimension: 150, items: 84, quick: 68, time: 104, source: 200 }

// readOnly: browse-only view for guests (no selection, no actions that start an evaluation).
function TestCatalog({ onStartEvaluation, onEvaluateTests, readOnly = false }) {
  const [searchParams, setSearchParams] = useSearchParams()
  const theme = useTheme()
  const showKey = useMediaQuery(theme.breakpoints.up('sm'), { noSsr: true })
  const wide = useMediaQuery(theme.breakpoints.up('md'), { noSsr: true })
  const [dimensions, setDimensions] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [reloadToken, setReloadToken] = useState(0)
  const [detailTestId, setDetailTestId] = useState(null)

  const [query, setQuery] = useState(() => searchParams.get('q') ?? '')
  const [dimensionFilter, setDimensionFilter] = useState(() => parseIdList(searchParams.get('dims')))
  const [grouped, setGrouped] = useState(true)
  const [collapsed, setCollapsed] = useState(() => new Set())
  const [sort, setSort] = useState({ orderBy: null, order: 'asc' })
  const [selected, setSelected] = useState(() => new Set())

  useEffect(() => {
    let active = true
    request('/api/tests/catalog')
      .then((result) => {
        if (!active) return
        setDimensions(Array.isArray(result) ? result : [])
        setError('')
      })
      .catch((cause) => {
        if (active) setError(cause.message)
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => { active = false }
  }, [reloadToken])

  // Light URL state so the view survives a reload: ?q=…&dims=1,4
  const writeUrl = (nextQuery, nextDims) => {
    setSearchParams((current) => {
      const next = new URLSearchParams(current)
      const trimmed = nextQuery.trim()
      if (trimmed) next.set('q', trimmed)
      else next.delete('q')
      if (nextDims.length) next.set('dims', formatIdList(nextDims))
      else next.delete('dims')
      return next
    }, { replace: true })
  }

  const rows = useMemo(() => flattenCatalog(dimensions), [dimensions])
  const knownDimensionIds = useMemo(
    () => new Set(dimensions.map((dimension) => dimension.dimension_id)),
    [dimensions],
  )
  // Ignore ids from the URL that no longer exist.
  const activeDims = useMemo(
    () => dimensionFilter.filter((id) => knownDimensionIds.has(id)),
    [dimensionFilter, knownDimensionIds],
  )
  const filtered = useMemo(
    () => sortTests(filterTests(rows, { query, dimensionIds: activeDims }), sort),
    [rows, query, activeDims, sort],
  )
  const dimensionCounts = useMemo(() => countByDimension(rows, { query }), [rows, query])
  const groups = useMemo(
    // Without a search, dimensions with no visible test still get a (muted) group.
    () => (grouped
      ? groupByDimension(filtered, dimensions, { showEmpty: !query.trim(), dimensionIds: activeDims })
      : []),
    [grouped, filtered, dimensions, query, activeDims],
  )
  const visibleIds = filtered.map((test) => test.test_id)
  const hiddenSelected = [...selected].filter((id) => !visibleIds.includes(id)).length
  const filtersActive = Boolean(query.trim()) || activeDims.length > 0

  const changeQuery = (value) => {
    setQuery(value)
    writeUrl(value, activeDims)
  }

  const toggleDimension = (dimensionId) => {
    const next = activeDims.includes(dimensionId)
      ? activeDims.filter((id) => id !== dimensionId)
      : [...activeDims, dimensionId]
    setDimensionFilter(next)
    writeUrl(query, next)
  }

  const clearDimensions = () => {
    setDimensionFilter([])
    writeUrl(query, [])
  }

  const resetFilters = () => {
    setQuery('')
    setDimensionFilter([])
    writeUrl('', [])
  }

  const changeSort = (column) => {
    setSort((current) => (
      current.orderBy === column
        ? { orderBy: column, order: current.order === 'asc' ? 'desc' : 'asc' }
        : { orderBy: column, order: 'asc' }
    ))
  }

  const toggleCollapsed = (dimensionId) => {
    setCollapsed((current) => {
      const next = new Set(current)
      if (next.has(dimensionId)) next.delete(dimensionId)
      else next.add(dimensionId)
      return next
    })
  }

  const toggleTest = (testId) => setSelected((current) => toggleMany(current, [testId]))
  const toggleTests = (ids) => setSelected((current) => toggleMany(current, ids))

  const evaluateSelected = () => {
    // Keep the catalog order so the wizard lists them the same way.
    const ids = rows.filter((test) => selected.has(test.test_id)).map((test) => test.test_id)
    if (onEvaluateTests) onEvaluateTests(ids)
  }

  if (loading) {
    return (
      <Box sx={{ py: 4 }}>
        <CircularProgress size={28} aria-label="Loading test catalog" />
      </Box>
    )
  }

  if (error) {
    return (
      <Alert
        severity="error"
        action={(
          <Button color="inherit" size="small" onClick={() => setReloadToken((value) => value + 1)}>
            Retry
          </Button>
        )}
      >
        {error}
      </Alert>
    )
  }

  if (rows.length === 0) {
    return (
      <Paper variant="outlined" className="eval-empty">
        <Stack spacing={2} alignItems="center">
          <FactCheckOutlined sx={{ fontSize: 40, color: 'text.secondary' }} aria-hidden="true" />
          <Typography variant="h5" component="h2">No tests available</Typography>
          <Typography variant="body2" color="text.secondary">
            An administrator has not enabled any tests yet.
          </Typography>
        </Stack>
      </Paper>
    )
  }

  const headerState = selectionState(visibleIds, selected)
  const selectable = !readOnly
  const layout = { showKey, wide, grouped, selectable }
  const columnCount = 3 + Number(selectable) + Number(showKey) + Number(!grouped && wide) + (wide ? 2 : 0)
  const allCollapsed = groups.length > 0 && groups.every((group) => collapsed.has(group.dimension_id))

  return (
    <Box className="catalog">
      <div className="catalog-toolbar" role="search" aria-label="Filter tests">
        <TextField
          size="small"
          value={query}
          onChange={(event) => changeQuery(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Escape' && query) {
              event.preventDefault()
              changeQuery('')
            }
          }}
          placeholder="Search tests, sources, or what they measure"
          className="catalog-search"
          slotProps={{
            htmlInput: { 'aria-label': 'Search tests' },
            input: {
              startAdornment: (
                <InputAdornment position="start">
                  <SearchRounded fontSize="small" aria-hidden="true" />
                </InputAdornment>
              ),
              endAdornment: query ? (
                <InputAdornment position="end">
                  <IconButton size="small" edge="end" onClick={() => changeQuery('')} aria-label="Clear search">
                    <CloseRounded fontSize="small" />
                  </IconButton>
                </InputAdornment>
              ) : null,
            },
          }}
        />
        <FormControlLabel
          className="catalog-group-switch"
          control={(
            <Switch size="small" checked={grouped} onChange={(event) => setGrouped(event.target.checked)} />
          )}
          label="Group by dimension"
        />
        {selectable && onStartEvaluation && (
          <Button variant="contained" onClick={onStartEvaluation} className="catalog-new-button">
            New evaluation
          </Button>
        )}
      </div>

      <div className="catalog-dimension-chips" role="group" aria-label="Filter by dimension">
        <Chip
          size="small"
          label="All"
          clickable
          color={activeDims.length === 0 ? 'primary' : 'default'}
          variant={activeDims.length === 0 ? 'filled' : 'outlined'}
          onClick={clearDimensions}
          aria-pressed={activeDims.length === 0}
        />
        {dimensions.map((dimension) => {
          const active = activeDims.includes(dimension.dimension_id)
          const count = dimensionCounts.get(dimension.dimension_id) ?? 0
          return (
            <Chip
              key={dimension.dimension_id}
              size="small"
              clickable
              variant={active ? 'filled' : 'outlined'}
              onClick={() => toggleDimension(dimension.dimension_id)}
              aria-pressed={active}
              style={dimensionCssVars(dimension.key ?? dimension.name)}
              label={(
                <>
                  {dimension.name}
                  <span className="catalog-chip-count">{count}</span>
                </>
              )}
              className={`catalog-dimension-chip${count === 0 && !active ? ' catalog-chip-empty' : ''}`}
              title={isEmptyDimension(dimension) ? 'No tests available yet' : undefined}
            />
          )
        })}
      </div>

      <div className="catalog-summary">
        <Typography variant="body2" color="text.secondary" role="status" aria-live="polite">
          Showing <strong>{filtered.length}</strong> of {rows.length} {rows.length === 1 ? 'test' : 'tests'}
          <span className="catalog-summary-hint"> · Open a test to see what it measures and how it is scored.</span>
        </Typography>
        <Stack direction="row" spacing={0.5} sx={{ ml: 'auto' }}>
          {filtersActive && filtered.length > 0 && (
            <Button size="small" variant="text" color="inherit" onClick={resetFilters}>
              Reset filters
            </Button>
          )}
          {grouped && groups.length > 0 && (
            <>
              <Button
                size="small"
                variant="text"
                onClick={() => setCollapsed(new Set())}
                disabled={collapsed.size === 0}
              >
                Expand all
              </Button>
              <Button
                size="small"
                variant="text"
                onClick={() => setCollapsed(new Set(groups.map((group) => group.dimension_id)))}
                disabled={allCollapsed}
              >
                Collapse all
              </Button>
            </>
          )}
        </Stack>
      </div>

      {filtered.length === 0 && groups.length === 0 ? (
        <Paper variant="outlined" className="eval-empty catalog-no-matches">
          <Stack spacing={1.5} alignItems="center">
            <SearchRounded sx={{ fontSize: 36, color: 'text.secondary' }} aria-hidden="true" />
            <Typography fontWeight={600}>No tests match your filters.</Typography>
            <Button size="small" variant="outlined" color="inherit" onClick={resetFilters}>
              Reset filters
            </Button>
          </Stack>
        </Paper>
      ) : (
        <TableContainer component={Paper} variant="outlined" className="catalog-table-container">
          <Table size="small" stickyHeader className="catalog-table" aria-label="Test catalog">
            <TableHead>
              <TableRow>
                {selectable && (
                  <TableCell padding="checkbox">
                    <Checkbox
                      size="small"
                      checked={headerState === 'all'}
                      indeterminate={headerState === 'some'}
                      onChange={() => toggleTests(visibleIds)}
                      slotProps={{ input: { 'aria-label': 'Select all shown tests' } }}
                    />
                  </TableCell>
                )}
                {showKey && (
                  <SortableHead column="key" label="Key" sort={sort} onSort={changeSort} width={widths.key} />
                )}
                <SortableHead column="name" label="Test" sort={sort} onSort={changeSort} />
                {!grouped && wide && <TableCell sx={{ width: widths.dimension }}>Dimension</TableCell>}
                <SortableHead
                  column="items"
                  label="Items"
                  align="right"
                  sort={sort}
                  onSort={changeSort}
                  title="Items in full mode"
                  width={widths.items}
                />
                {wide && (
                  <TableCell align="right" sx={{ width: widths.quick }}>
                    <Tooltip title="Items in quick mode">
                      <span>Quick</span>
                    </Tooltip>
                  </TableCell>
                )}
                <SortableHead
                  column="time"
                  label="Est. time"
                  align="right"
                  sort={sort}
                  onSort={changeSort}
                  title={`Rough time for one model in quick mode (${REFERENCE_MODEL_LABEL}). The review step estimates it for the models you choose.`}
                  width={widths.time}
                />
                {wide && <TableCell sx={{ width: widths.source }}>Source</TableCell>}
              </TableRow>
            </TableHead>
            <TableBody>
              {grouped
                ? groups.map((group) => {
                  const ids = group.tests.map((test) => test.test_id)
                  const isCollapsed = collapsed.has(group.dimension_id)
                  return (
                    <GroupRows
                      key={group.dimension_id}
                      group={group}
                      columnCount={columnCount}
                      selectable={selectable}
                      collapsed={isCollapsed}
                      selectState={selectionState(ids, selected)}
                      onToggleCollapsed={() => toggleCollapsed(group.dimension_id)}
                      onToggleSelected={() => toggleTests(ids)}
                    >
                      {!isCollapsed && group.empty && (
                        <TableRow className="catalog-empty-group-row">
                          <TableCell colSpan={columnCount}>No tests available yet.</TableCell>
                        </TableRow>
                      )}
                      {!isCollapsed && group.tests.map((test) => (
                        <TestRow
                          key={test.test_id}
                          test={test}
                          layout={layout}
                          checked={selected.has(test.test_id)}
                          onToggle={() => toggleTest(test.test_id)}
                          onOpen={() => setDetailTestId(test.test_id)}
                        />
                      ))}
                    </GroupRows>
                  )
                })
                : filtered.map((test) => (
                  <TestRow
                    key={test.test_id}
                    test={test}
                    layout={layout}
                    checked={selected.has(test.test_id)}
                    onToggle={() => toggleTest(test.test_id)}
                    onOpen={() => setDetailTestId(test.test_id)}
                  />
                ))}
            </TableBody>
          </Table>
        </TableContainer>
      )}

      {selectable && selected.size > 0 && (
        <Paper className="catalog-action-bar" role="region" aria-label="Selected tests">
          <Typography variant="body2" sx={{ flexGrow: 1, minWidth: 0 }}>
            <strong>{selected.size}</strong> {selected.size === 1 ? 'test' : 'tests'} selected
            {hiddenSelected > 0 && (
              <Typography component="span" variant="body2" color="text.secondary">
                {' '}({hiddenSelected} hidden by filters)
              </Typography>
            )}
            {quickTimeLabel(rows, selected)}
          </Typography>
          <Button variant="text" color="inherit" size="small" onClick={() => setSelected(new Set())}>
            Clear selection
          </Button>
          <Tooltip title={selected.size > MAX_TESTS ? `An evaluation can include up to ${MAX_TESTS} tests.` : ''}>
            <span>
              <Button
                variant="contained"
                size="small"
                onClick={evaluateSelected}
                disabled={!onEvaluateTests || selected.size > MAX_TESTS}
              >
                Evaluate selected ({selected.size})
              </Button>
            </span>
          </Tooltip>
        </Paper>
      )}

      <TestDetailDrawer testId={detailTestId} onClose={() => setDetailTestId(null)} />
    </Box>
  )
}

function quickTimeLabel(rows, selected) {
  const seconds = totalQuickSeconds(rows.filter((test) => selected.has(test.test_id)))
  if (seconds === null) return null
  return (
    <Typography component="span" variant="body2" color="text.secondary" className="catalog-action-time">
      {' · '}{formatDuration(seconds)} per model in quick mode ({REFERENCE_MODEL_LABEL})
    </Typography>
  )
}

function SortableHead({ column, label, sort, onSort, align, title, width }) {
  const active = sort.orderBy === column
  const content = (
    <TableSortLabel
      active={active}
      direction={active ? sort.order : 'asc'}
      onClick={() => onSort(column)}
    >
      {label}
    </TableSortLabel>
  )
  return (
    <TableCell
      align={align}
      sortDirection={active ? sort.order : false}
      sx={width ? { width } : undefined}
    >
      {title ? <Tooltip title={title}>{content}</Tooltip> : content}
    </TableCell>
  )
}

function GroupRows({
  group,
  columnCount,
  selectable,
  collapsed,
  selectState,
  onToggleCollapsed,
  onToggleSelected,
  children,
}) {
  const headingId = `catalog-group-${group.dimension_id}`
  const descriptionId = group.description ? `${headingId}-description` : undefined
  return (
    <>
      <TableRow
        className={`catalog-group-row${group.empty ? ' is-empty' : ''}`}
        style={dimensionCssVars(group.key ?? group.name)}
      >
        {selectable && (
          <TableCell padding="checkbox">
            <Checkbox
              size="small"
              checked={selectState === 'all'}
              indeterminate={selectState === 'some'}
              onChange={onToggleSelected}
              disabled={group.empty}
              slotProps={{ input: { 'aria-label': `Select all tests in ${group.name}` } }}
            />
          </TableCell>
        )}
        <TableCell colSpan={selectable ? columnCount - 1 : columnCount} className="catalog-group-cell">
          <button
            type="button"
            className="catalog-group-toggle"
            onClick={onToggleCollapsed}
            aria-expanded={!collapsed}
            aria-describedby={descriptionId}
            id={headingId}
          >
            <ExpandMoreRounded
              fontSize="small"
              className={`catalog-group-chevron${collapsed ? ' is-collapsed' : ''}`}
              aria-hidden="true"
            />
            <span className="dim-dot" aria-hidden="true" />
            <span className="catalog-group-name">{group.name}</span>
            <span className="catalog-group-meta">
              {group.tests.length} {group.tests.length === 1 ? 'test' : 'tests'}
              {group.quickSeconds !== null && ` · ${formatDuration(group.quickSeconds)} quick`}
            </span>
          </button>
          {group.description && (
            <span id={descriptionId} className="catalog-group-description">{group.description}</span>
          )}
        </TableCell>
      </TableRow>
      {children}
    </>
  )
}

function TestRow({ test, layout, checked, onToggle, onOpen }) {
  const { showKey, wide, grouped, selectable } = layout
  const source = test.source ?? {}
  const seconds = quickSeconds(test)
  const items = fullItems(test)
  const shortSource = sourceLabel(source)
  return (
    <TableRow hover selected={selectable && checked} onClick={onOpen} className="catalog-row">
      {selectable && (
        <TableCell padding="checkbox" onClick={(event) => event.stopPropagation()}>
          <Checkbox
            size="small"
            checked={checked}
            onChange={onToggle}
            slotProps={{ input: { 'aria-label': `Select ${test.name}` } }}
          />
        </TableCell>
      )}
      {showKey && (
        <TableCell>
          <Tooltip title={test.version ? `${test.key} · v${test.version}` : test.key} placement="bottom-start">
            <span className="catalog-key">{test.key}</span>
          </Tooltip>
        </TableCell>
      )}
      <TableCell className="catalog-test-cell">
        <button
          type="button"
          className="catalog-test-name"
          onClick={(event) => {
            event.stopPropagation()
            onOpen()
          }}
          aria-label={`${test.name}: view details`}
        >
          {test.name}
        </button>
        {!showKey && <span className="catalog-key catalog-key-inline">{test.key}</span>}
        {test.description ? (
          <Tooltip
            title={test.description}
            placement="bottom-start"
            enterDelay={400}
            slotProps={{ tooltip: { sx: { maxWidth: 480 } } }}
          >
            <span className="catalog-test-description">{test.description}</span>
          </Tooltip>
        ) : (
          <span className="catalog-test-description is-empty">No description provided.</span>
        )}
      </TableCell>
      {!grouped && wide && (
        <TableCell>
          <span className="catalog-dimension-cell">
            <DimensionDot dimension={test.dimension_key ?? test.dimension_name} />
            <span className="catalog-ellipsis">{test.dimension_name}</span>
          </span>
        </TableCell>
      )}
      <TableCell align="right" className="eval-numeric">{items ?? '—'}</TableCell>
      {wide && (
        <TableCell align="right" className="eval-numeric">{test.quick_items ?? '—'}</TableCell>
      )}
      <TableCell align="right" className="eval-numeric eval-nowrap">
        {seconds === null ? '—' : formatDuration(seconds)}
      </TableCell>
      {wide && (
        <TableCell>
          {shortSource || source.license ? (
            <div className="catalog-source">
              {shortSource && (
                <Tooltip title={sourceTooltip(source)} placement="bottom-start">
                  <span className="catalog-ellipsis">{shortSource}</span>
                </Tooltip>
              )}
              {source.license && (
                <Chip size="small" variant="outlined" label={source.license} className="catalog-license" />
              )}
            </div>
          ) : (
            <span className="catalog-muted">—</span>
          )}
        </TableCell>
      )}
    </TableRow>
  )
}

export default TestCatalog
