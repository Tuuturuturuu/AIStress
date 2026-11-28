import { useState } from 'react'
import { Link as RouterLink, Navigate, useLocation, useNavigate } from 'react-router-dom'
import { Alert, Box, Button, CircularProgress, TextField, Typography } from '@mui/material'
import { ApiError, request } from './api.js'
import AppHeader from './AppHeader.jsx'
import { useAuth } from './useAuth.js'
import './AuthPages.css'

function LoginPage() {
  const { user, loading, signIn } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  if (user) return <Navigate to="/welcome" replace />

  const submitLogin = async (event) => {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      const authenticatedUser = await request('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ email, password }),
      })
      signIn(authenticatedUser)
      navigate('/welcome', { replace: true })
    } catch (cause) {
      setError(
        cause instanceof ApiError && cause.status === 401
          ? 'The email or password is incorrect.'
          : cause.message,
      )
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <AppHeader />
      <Box component="main" className="page-container auth-main">
        <Box className="auth-panel">
          <Box className="auth-header">
            <Typography variant="h3" component="h1" className="auth-title">
              Log in
            </Typography>
            <Typography className="auth-subtitle">
              Welcome back. Enter your details to continue.
            </Typography>
          </Box>
          <Box component="form" onSubmit={submitLogin} className="auth-form">
            {location.state?.registrationSuccess && (
              <Alert severity="success">Account created. You can now log in.</Alert>
            )}
            {location.state?.registrationLoginError && (
              <Alert severity="warning">
                Automatic login failed: {location.state.registrationLoginError}
              </Alert>
            )}
            {error && <Alert severity="error">{error}</Alert>}
            <TextField
              label="Email"
              type="email"
              autoComplete="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              required
              fullWidth
            />
            <TextField
              label="Password"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              required
              fullWidth
            />
            <Button
              type="submit"
              variant="contained"
              size="large"
              fullWidth
              disabled={busy || loading}
              className="auth-submit"
            >
              {busy ? (
                <CircularProgress size={22} color="inherit" aria-label="Logging in" />
              ) : (
                'Log in'
              )}
            </Button>
          </Box>
          <Typography variant="body2" className="auth-footer">
            Don&apos;t have an account?
            <RouterLink to="/sign-in">Sign up</RouterLink>
          </Typography>
        </Box>
      </Box>
    </>
  )
}

export default LoginPage
