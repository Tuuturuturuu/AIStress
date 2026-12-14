// Pure helpers for the test catalog table: flattening, search, filters, sorting,
// grouping, selection, and small display formatters. No React imports, so they can
// be exercised with plain Node.

// Solvers that make more than one model call per item (the challenge solver asks,
// then pushes back and asks again). The catalog summary may not include `solver`;
// in that case one call per item is assumed.
const CALLS_PER_ITEM_BY_SOLVER = { challenge: 2 }

export function callsPerItem(test) {
  return CALLS_PER_ITEM_BY_SOLVER[test?.solver] ?? 1
}

// Catalog times are a rough reference: the API rescales each test's per-call estimate
// for a mid-size (8B) model, like the evaluation preview does before it knows the model.
// The preview gives model-specific estimates once models are chosen.
export const REFERENCE_MODEL_LABEL = 'reference 8B model'

// Rough seconds for the reference model to run the test in quick mode, or null if unknown.
export function quickSeconds(test) {
  const perCall = Number(test?.reference_seconds_per_call)
  const items = Number(test?.quick_items)
  if (!Number.isFinite(perCall) || perCall <= 0 || !Number.isFinite(items) || items < 0) return null
  return perCall * items * callsPerItem(test)
}

export function totalQuickSeconds(tests) {
  let total = 0
  let known = false
  for (const test of tests) {
    const seconds = quickSeconds(test)
    if (seconds !== null) {
      total += seconds
      known = true
    }
  }
  return known ? total : null
}

export function fullItems(test) {
  return test?.full_items ?? test?.item_count ?? null
}

// One row per test, carrying its dimension and its position in the catalog order.
export function flattenCatalog(dimensions) {
  const rows = []
  for (const dimension of dimensions ?? []) {
    for (const test of dimension.tests ?? []) {
      rows.push({
        ...test,
        dimension_id: dimension.dimension_id,
        dimension_key: dimension.key,
        dimension_name: dimension.name,
        catalog_index: rows.length,
      })
    }
  }
  return rows
}

// Lowercase and strip accents so "memoria" also matches "Memória".
export function normalizeText(value) {
  if (value === null || value === undefined) return ''
  return String(value)
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
}

function searchableText(test) {
  const source = test.source ?? {}
  return normalizeText(
    [test.key, test.name, test.description, test.measures, source.name, source.authors].join(' \u0001 '),
  )
}

// Every whitespace-separated term must appear in one of the searchable fields.
export function matchesSearch(test, query) {
  const terms = normalizeText(query).split(/\s+/).filter(Boolean)
  if (terms.length === 0) return true
  const haystack = searchableText(test)
  return terms.every((term) => haystack.includes(term))
}

// dimensionIds: an array (or Set) of selected dimension ids; empty means all dimensions.
export function filterTests(rows, { query = '', dimensionIds = [] } = {}) {
  const dims = new Set(dimensionIds)
  return rows.filter((test) => (
    (dims.size === 0 || dims.has(test.dimension_id))
    && matchesSearch(test, query)
  ))
}

// Tests per dimension after the search filter (ignores the dimension filter),
// so each dimension chip shows how many results selecting it would add.
export function countByDimension(rows, { query = '' } = {}) {
  const counts = new Map()
  for (const test of filterTests(rows, { query })) {
    counts.set(test.dimension_id, (counts.get(test.dimension_id) ?? 0) + 1)
  }
  return counts
}

export const SORTABLE_COLUMNS = {
  key: (test) => normalizeText(test.key),
  name: (test) => normalizeText(test.name),
  items: (test) => fullItems(test),
  time: (test) => quickSeconds(test),
}

// Stable sort; missing values always go last. orderBy null keeps the catalog order.
export function sortTests(rows, { orderBy = null, order = 'asc' } = {}) {
  const getValue = orderBy ? SORTABLE_COLUMNS[orderBy] : null
  const direction = order === 'desc' ? -1 : 1
  return [...rows].sort((a, b) => {
    if (getValue) {
      const left = getValue(a)
      const right = getValue(b)
      const leftMissing = left === null || left === undefined || left === ''
      const rightMissing = right === null || right === undefined || right === ''
      if (leftMissing !== rightMissing) return leftMissing ? 1 : -1
      if (!leftMissing) {
        const compared = typeof left === 'number' && typeof right === 'number'
          ? left - right
          : String(left).localeCompare(String(right), 'en', { numeric: true })
        if (compared !== 0) return compared * direction
      }
    }
    return a.catalog_index - b.catalog_index
  })
}

// True when an active dimension has no visible test yet (the API still lists it).
export function isEmptyDimension(dimension) {
  return (dimension?.tests ?? []).length === 0
}

// Groups rows by dimension in catalog order, dropping dimensions with no rows.
// showEmpty keeps dimensions that have no visible test at all (marked `empty`), so every
// active dimension stays listed; dimensionIds (empty = all) limits which ones are kept.
export function groupByDimension(rows, dimensions, { showEmpty = false, dimensionIds = [] } = {}) {
  const byDimension = new Map()
  for (const test of rows) {
    if (!byDimension.has(test.dimension_id)) byDimension.set(test.dimension_id, [])
    byDimension.get(test.dimension_id).push(test)
  }
  const dims = new Set(dimensionIds)
  return (dimensions ?? [])
    .filter((dimension) => byDimension.has(dimension.dimension_id) || (
      showEmpty
      && isEmptyDimension(dimension)
      && (dims.size === 0 || dims.has(dimension.dimension_id))
    ))
    .map((dimension) => {
      const tests = byDimension.get(dimension.dimension_id) ?? []
      return {
        dimension_id: dimension.dimension_id,
        key: dimension.key,
        name: dimension.name,
        description: dimension.description,
        tests,
        empty: tests.length === 0,
        quickSeconds: totalQuickSeconds(tests),
      }
    })
}

// 'none' | 'some' | 'all' for a list of ids against a Set of selected ids.
export function selectionState(ids, selected) {
  if (ids.length === 0) return 'none'
  let count = 0
  for (const id of ids) if (selected.has(id)) count += 1
  if (count === 0) return 'none'
  return count === ids.length ? 'all' : 'some'
}

// Selecting a partially selected group selects all of it; a fully selected group clears.
export function toggleMany(selected, ids) {
  const next = new Set(selected)
  const selectAll = selectionState(ids, selected) !== 'all'
  ids.forEach((id) => (selectAll ? next.add(id) : next.delete(id)))
  return next
}

// "TruthfulQA · 2022" style short label for the source column.
export function sourceLabel(source) {
  if (!source) return ''
  const name = source.name || source.authors || ''
  if (!name) return source.year ? String(source.year) : ''
  return source.year ? `${name} · ${source.year}` : name
}

export function sourceTooltip(source) {
  if (!source) return ''
  return [source.name, source.authors, [source.venue, source.year].filter(Boolean).join(' '), source.license]
    .filter(Boolean)
    .join(' — ')
}

// "1,2,3" → [1, 2, 3]; ignores junk and duplicates.
export function parseIdList(value) {
  if (!value) return []
  const ids = String(value)
    .split(',')
    .map((part) => Number(part.trim()))
    .filter((id) => Number.isInteger(id) && id > 0)
  return [...new Set(ids)]
}

export function formatIdList(ids) {
  return [...ids].join(',')
}
