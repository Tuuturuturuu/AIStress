// Formats of the raw data export of a batch (GET /api/evaluations/{batch_id}/export):
// every prompt, response and score of the run. Shared by ExportMenu.jsx (Evaluations page)
// and the Download menu of the Results page.

export const RAW_EXPORT_FORMATS = [
  { value: 'jsonl', label: 'JSON Lines', hint: 'One JSON object per response (.jsonl)' },
  { value: 'csv', label: 'CSV', hint: 'UTF-8 table for pandas, R or Excel (.csv)' },
  { value: 'xlsx', label: 'Excel (.xlsx)', hint: 'Responses, run settings and logs' },
]

export function rawExportPath(batchId, format) {
  return `/api/evaluations/${batchId}/export?format=${format}`
}
