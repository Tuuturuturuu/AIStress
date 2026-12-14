import { Alert } from '@mui/material'

// Warning shown when the evaluation worker is not running, with the command that starts it.
// `message` is the first sentence; the start commands are the same everywhere.
function WorkerOfflineAlert({ message = 'The evaluation worker is not running.', sx }) {
  return (
    <Alert severity="warning" sx={sx}>
      {message} From the backend folder, start it with{' '}
      <code>{'.venv\\Scripts\\python -m app.worker'}</code> (Windows) or{' '}
      <code>.venv/bin/python -m app.worker</code> (macOS/Linux).
    </Alert>
  )
}

export default WorkerOfflineAlert
