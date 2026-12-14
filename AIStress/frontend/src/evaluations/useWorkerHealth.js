import { useCallback, useEffect, useState } from 'react'
import { request } from '../api.js'
import { usePolling } from './usePolling.js'

// Whether the evaluation worker is running (`true`/`false`), or `null` while unknown.
// Checks once when enabled, then every `intervalMs` while the tab is visible.
export function useWorkerHealth({ enabled, intervalMs = 10000 }) {
  const [alive, setAlive] = useState(null)

  const check = useCallback(async () => {
    try {
      const health = await request('/api/worker/health')
      setAlive(Boolean(health?.alive))
    } catch {
      setAlive(null)
    }
  }, [])

  useEffect(() => {
    if (!enabled) return undefined
    const timeoutId = window.setTimeout(check, 0)
    return () => window.clearTimeout(timeoutId)
  }, [enabled, check])

  usePolling(check, { enabled, intervalMs })
  return enabled ? alive : null
}
