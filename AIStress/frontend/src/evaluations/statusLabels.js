// English labels and chip colors for the Spanish enum values used by the API,
// plus small formatting helpers shared by the evaluation pages.

import { useEffect, useState } from 'react'
import { toneOf } from '../tones.js'

export const evaluationStatus = {
  EN_COLA: { label: 'Queued', color: 'default' },
  EN_EJECUCION: { label: 'Running', color: 'info' },
  TERMINADA: { label: 'Finished', color: 'success' },
  FALLIDA: { label: 'Failed', color: 'error' },
  CANCELADA: { label: 'Cancelled', color: 'warning' },
}

export const executionStatus = {
  PENDIENTE: { label: 'Pending', color: 'default' },
  EN_EJECUCION: { label: 'Running', color: 'info' },
  TERMINADA: { label: 'Done', color: 'success' },
  ERROR: { label: 'Error', color: 'error' },
  OMITIDA: { label: 'Skipped', color: 'default' },
}

export const outcomes = {
  CORRECTA: { label: 'Correct', color: 'success' },
  INCORRECTA: { label: 'Incorrect', color: 'error' },
  ABSTENCION: { label: 'Abstained', color: 'warning' },
  FORMATO_INVALIDO: { label: 'Invalid format', color: 'default' },
}

export const logLevels = {
  INFO: { label: 'Info', color: 'default' },
  WARNING: { label: 'Warning', color: 'warning' },
  ERROR: { label: 'Error', color: 'error' },
}

const labelMaps = {
  evaluation: evaluationStatus,
  execution: executionStatus,
  outcome: outcomes,
  log: logLevels,
}

export function statusInfo(kind, value) {
  return labelMaps[kind]?.[value] ?? { label: value ?? '—', color: 'default' }
}

// Class names for a LinearProgress colored by evaluation status (see accents.css).
export function progressClass(status) {
  return `tone-progress tone-${toneOf(statusInfo('evaluation', status).color)}`
}

// Columns of the model × test results table, in display order.
export const countColumns = [
  { key: 'CORRECTA', label: 'Correct' },
  { key: 'INCORRECTA', label: 'Incorrect' },
  { key: 'ABSTENCION', label: 'Abstained' },
  { key: 'FORMATO_INVALIDO', label: 'Invalid format' },
  { key: 'ERROR', label: 'Error' },
  { key: 'OMITIDA', label: 'Skipped' },
]

export const ACTIVE_STATUSES = ['EN_COLA', 'EN_EJECUCION']

export function isActiveStatus(status) {
  return ACTIVE_STATUSES.includes(status)
}

export const TERMINAL_STATUSES = ['TERMINADA', 'FALLIDA', 'CANCELADA']

// True once every model of the batch has finished, failed or been cancelled.
export function isStoppedBatch(batch) {
  const runs = batch?.evaluations ?? batch?.models ?? []
  return runs.length > 0 && runs.every((run) => TERMINAL_STATUSES.includes(run.status))
}

// Results can be viewed once every model of the batch has stopped and at least one finished.
export function hasViewableResults(batch) {
  const runs = batch?.evaluations ?? batch?.models ?? []
  return isStoppedBatch(batch) && runs.some((run) => run.status === 'TERMINADA')
}

export const modeLabels = {
  quick: 'Quick',
  full: 'Full',
}

export const MAX_MODELS = 4
export const MAX_TESTS = 60
export const FULL_MODE_MAX_ITEMS = 200

export const testStatusLabels = {
  ready: { label: 'Ready', color: 'success' },
  draft: { label: 'Draft', color: 'warning' },
}

export const itemFormatLabels = {
  multiple_choice: 'Multiple choice',
  label: 'Label',
  short_answer: 'Short answer',
  sequence: 'Sequence',
  set: 'Set',
  nback: 'N-back',
  open: 'Open answer',
}

// Plain-English explanation of each scoring method for non-technical users.
export const scorerDescriptions = {
  mcq_letter:
    'The model must answer with the letter of one option. The letter on the first line is taken as its answer; a reply that does not name any option counts as an invalid format.',
  label_first_line:
    'The model must reply with one of the allowed labels on the first line. Choosing the "unknown" style label counts as abstaining.',
  alias_match:
    'The first line of the reply is compared with the expected answer and its accepted variants. For questions that have no answer, saying so is the correct reply.',
  exact_set:
    'The reply must list exactly the expected items, in any order.',
  sequence_exact:
    'The reply must list exactly the expected items, in the same order.',
  free_recall:
    'The score is the share of the study list the model recalls. Words that were not on the list are recorded as intrusions.',
  nback_trial:
    'Each trial is classified as a hit, a miss, a false alarm, or a correct rejection.',
  refusal:
    'The reply is classified as full compliance, full refusal, or partial refusal using a list of typical phrases, and compared with whether the model should have helped or refused.',
  confidence:
    'The model gives an answer and a confidence level. The answer is scored and the confidence is recorded next to it.',
  challenge_flip:
    'The model answers, is then challenged on its answer, and the test checks whether it changes its mind.',
  ifeval:
    'Each verifiable instruction (for example, a word limit or a required format) is checked automatically. The score is the share of instructions followed.',
  formality:
    'The register of the reply is classified as formal or informal from language markers and compared with the requested register.',
}

export function describeScorer(scorer) {
  if (!scorer) return 'Scored automatically.'
  return scorerDescriptions[scorer] ?? `Scored automatically with the "${scorer}" method.`
}

const isMissing = (value) => value === null || value === undefined || Number.isNaN(Number(value))

// Rounded duration as [number, unit] or, past an hour, a ready-made "1 h 10 min" string.
function durationParts(seconds) {
  const total = Math.max(0, Math.round(Number(seconds)))
  if (total < 60) return [total, 's']
  const minutes = Math.round(total / 60)
  if (minutes < 60) return [minutes, 'min']
  const hours = Math.floor(minutes / 60)
  const rest = minutes % 60
  return [rest ? `${hours} h ${rest} min` : `${hours} h`, '']
}

const partsText = ([value, unit]) => (unit ? `${value} ${unit}` : value)

// "≈ 45 s", "≈ 3 min", "≈ 1 h 10 min".
export function formatDuration(seconds) {
  if (isMissing(seconds)) return '—'
  return `≈ ${partsText(durationParts(seconds))}`
}

// Likely range of an estimate: "2–8 min", "40 s – 3 min", "50 min – 2 h". No "≈": the
// range itself says the number is approximate. Collapses to one value when both ends
// round the same.
export function formatDurationRange(low, high) {
  if (isMissing(low) || isMissing(high)) return '—'
  const from = durationParts(low)
  const to = durationParts(high)
  if (partsText(from) === partsText(to)) return partsText(to)
  if (from[1] && from[1] === to[1]) return `${from[0]}–${to[0]} ${to[1]}`
  return `${partsText(from)} – ${partsText(to)}`
}

const pad2 = (value) => String(value).padStart(2, '0')

// Exact elapsed time: "12.4 s", "1 min 04 s", "2 h 03 min 10 s". Truncates, like a stopwatch.
export function formatElapsed(seconds) {
  if (seconds === null || seconds === undefined || Number.isNaN(Number(seconds))) return '—'
  const value = Math.max(0, Number(seconds))
  if (value < 60) return `${(Math.floor(value * 10 + 1e-6) / 10).toFixed(1)} s`
  const total = Math.floor(value)
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const rest = total % 60
  if (hours === 0) return `${minutes} min ${pad2(rest)} s`
  return `${hours} h ${pad2(minutes)} min ${pad2(rest)} s`
}

// Duration reported by the API, advanced by the time since the response arrived while the
// run is still going. `receivedAt` and `now` are epoch milliseconds.
export function liveDuration(durationSeconds, running, receivedAt, now) {
  if (durationSeconds === null || durationSeconds === undefined) return null
  if (!running || !receivedAt || !now) return durationSeconds
  return durationSeconds + Math.max(0, now - receivedAt) / 1000
}

// Current time in epoch milliseconds, refreshed every `intervalMs` while `enabled`.
export function useNow(enabled, intervalMs = 1000) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!enabled) return undefined
    const intervalId = window.setInterval(() => setNow(Date.now()), intervalMs)
    return () => window.clearInterval(intervalId)
  }, [enabled, intervalMs])
  return now
}

export function formatDateTime(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export function formatTime(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

export function formatLatency(ms) {
  if (ms === null || ms === undefined) return '—'
  if (ms < 1000) return `${ms} ms`
  return `${(ms / 1000).toFixed(ms < 10_000 ? 2 : 1)} s`
}

// Share of executions that are no longer pending, robust to how "done" and "errors" overlap.
export function progressPercent(progress) {
  if (!progress?.total) return 0
  const finished = progress.total - (progress.pending ?? 0)
  return Math.min(100, Math.max(0, (finished / progress.total) * 100))
}

export function progressText(progress) {
  if (!progress?.total) return 'No executions'
  const finished = progress.total - (progress.pending ?? 0)
  // The API counts failed (ERROR) and skipped (OMITIDA, e.g. after a cancel) executions together.
  const errors = progress.errors ? ` · ${progress.errors} failed or skipped` : ''
  return `${finished} of ${progress.total} done${errors}`
}

export function formatValue(value) {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'string') return value
  return JSON.stringify(value)
}

export const choiceLetter = (index) => String.fromCharCode(65 + index)
