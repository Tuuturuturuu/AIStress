import { useEffect, useRef } from 'react'

// Calls `callback` every `intervalMs` while `enabled` is true. Polling pauses while the
// browser tab is hidden and refreshes immediately when it becomes visible again.
export function usePolling(callback, { enabled, intervalMs }) {
  const callbackRef = useRef(callback)

  useEffect(() => {
    callbackRef.current = callback
  })

  useEffect(() => {
    if (!enabled) return undefined

    let stopped = false
    let running = false
    let timeoutId = null

    const schedule = () => {
      window.clearTimeout(timeoutId)
      if (!stopped && !document.hidden) timeoutId = window.setTimeout(tick, intervalMs)
    }

    async function tick() {
      if (stopped || running) return
      running = true
      try {
        await callbackRef.current()
      } catch {
        // Errors are reported by the callback itself; keep polling.
      } finally {
        running = false
      }
      schedule()
    }

    const onVisibilityChange = () => {
      if (document.hidden) window.clearTimeout(timeoutId)
      else tick()
    }

    schedule()
    document.addEventListener('visibilitychange', onVisibilityChange)
    return () => {
      stopped = true
      window.clearTimeout(timeoutId)
      document.removeEventListener('visibilitychange', onVisibilityChange)
    }
  }, [enabled, intervalMs])
}
