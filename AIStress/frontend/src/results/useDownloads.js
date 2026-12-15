// Download logic of the Results page (the "Download" menu of the evaluation header).
// Same requests and file names as before (they used to live in ExportPanel.jsx):
//
//   report   (CU 6.3)  PDF or Excel report built by the backend: …/analysis/report
//   analysis (CU 5.8)  every metric, finding and comparison: …/analysis/export (JSON, CSV, XML)
//   raw      (CU 6.4)  every prompt, response and score: /api/evaluations/{id}/export
//
// `busy` names the file being prepared (to show a spinner), `error` the last failure.

import { useState } from 'react'
import { downloadFile } from '../api.js'
import { rawExportPath } from '../evaluations/exportFormats.js'
import { analysisExportPath, analysisReportPath } from './analysisApi.js'

export function useDownloads(batchId) {
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')

  const run = async (id, path, fallbackName, failure) => {
    setBusy(id)
    setError('')
    try {
      // The server sends the real file name (Content-Disposition); this is the fallback.
      await downloadFile(path, fallbackName)
    } catch (cause) {
      setError(cause.message || failure)
    } finally {
      setBusy('')
    }
  }

  const short = String(batchId).slice(0, 8)

  // format: 'pdf' | 'xlsx'. The report takes a few seconds for a full run.
  const downloadReport = (format) => {
    const date = new Date().toISOString().slice(0, 10)
    return run(
      `report-${format}`,
      analysisReportPath(batchId, format),
      `aistress-report-${short}-${date}.${format}`,
      'The report could not be downloaded.',
    )
  }

  // format: 'json' | 'csv' | 'xml'; table (CSV only): 'metrics' | 'findings' | 'comparisons'.
  const downloadAnalysis = (format, table) => run(
    `analysis-${format}${table ? `-${table}` : ''}`,
    analysisExportPath(batchId, format, table),
    `aistress-${short}-${format === 'csv' ? table : 'analysis'}.${format}`,
    'The export could not be downloaded.',
  )

  // format: 'jsonl' | 'csv' | 'xlsx'.
  const downloadRaw = (format) => run(
    `raw-${format}`,
    rawExportPath(batchId, format),
    `aistress_${batchId}.${format}`,
    'The export could not be downloaded.',
  )

  return { busy, error, clearError: () => setError(''), downloadReport, downloadAnalysis, downloadRaw }
}
