// A tiny app-wide signal: "the user's evaluations changed" (one was launched, cancelled or
// just finished). The header's running indicator listens for it to refresh right away
// instead of waiting for its next poll.
const EVALUATIONS_CHANGED = 'aistress:evaluations-changed'

export function notifyEvaluationsChanged() {
  window.dispatchEvent(new Event(EVALUATIONS_CHANGED))
}

export function onEvaluationsChanged(listener) {
  window.addEventListener(EVALUATIONS_CHANGED, listener)
  return () => window.removeEventListener(EVALUATIONS_CHANGED, listener)
}
