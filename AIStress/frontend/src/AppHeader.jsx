import { useId, useState } from 'react'
import { Link as RouterLink, NavLink, useLocation, useNavigate } from 'react-router-dom'
import {
  Alert,
  AppBar,
  Avatar,
  Box,
  Button,
  Divider,
  IconButton,
  ListItemIcon,
  Menu,
  MenuItem,
  Toolbar,
  Tooltip,
  Typography,
} from '@mui/material'
import MenuIcon from '@mui/icons-material/Menu'
import CloseIcon from '@mui/icons-material/Close'
import PersonOutlineIcon from '@mui/icons-material/PersonOutlined'
import LogoutIcon from '@mui/icons-material/Logout'
import AdminPanelSettingsOutlinedIcon from '@mui/icons-material/AdminPanelSettingsOutlined'
import { AccountIcon } from './AppIcons.jsx'
import RunningIndicator from './RunningIndicator.jsx'
import { useAuth } from './useAuth.js'
import './AppHeader.css'

const NAV_LINKS = [
  { to: '/models', label: 'Browse models' },
  { to: '/evaluations', label: 'Evaluations' },
  { to: '/results', label: 'Results' },
]

const STATUS_COPY = {
  checking: 'Connecting to the service…',
  offline: 'Service disconnected. Some features may be unavailable.',
}

function statusMessage(apiStatus) {
  if (!apiStatus || apiStatus === 'online') return ''
  return STATUS_COPY[apiStatus] ?? STATUS_COPY.offline
}

function isActivePath(pathname, to) {
  return pathname === to || pathname.startsWith(`${to}/`)
}

function AppHeader({ apiStatus }) {
  const { user, signOut } = useAuth()
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const [error, setError] = useState('')
  const [profileAnchor, setProfileAnchor] = useState(null)
  const [navAnchor, setNavAnchor] = useState(null)
  const profileMenuId = useId()
  const profileButtonId = useId()
  const navMenuId = useId()
  const navButtonId = useId()

  const profileOpen = Boolean(profileAnchor)
  const navOpen = Boolean(navAnchor)
  const status = statusMessage(apiStatus)
  const displayName = user?.name || user?.username || ''
  const initial = (displayName || user?.email || '').trim().charAt(0).toUpperCase()

  const closeProfile = () => setProfileAnchor(null)
  const closeNav = () => setNavAnchor(null)

  const logout = async () => {
    closeProfile()
    setError('')
    try {
      await signOut()
      navigate('/welcome', { replace: true })
    } catch (cause) {
      setError(cause.message)
    }
  }

  return (
    <>
      {error && (
        <Alert severity="error" onClose={() => setError('')} sx={{ borderRadius: 0 }}>
          {error}
        </Alert>
      )}
      <AppBar position="sticky" className="app-header">
        <Toolbar disableGutters className="toolbar page-container">
          <Box className="app-header-start">
            <Typography component={RouterLink} to="/welcome" className="app-header-wordmark">
              AIStress
            </Typography>
            <Box component="nav" aria-label="Main" className="app-header-nav">
              {NAV_LINKS.map((link) => (
                <NavLink key={link.to} to={link.to} className="app-header-link">
                  {link.label}
                </NavLink>
              ))}
            </Box>
          </Box>

          <Box className="app-header-end">
            {!user && (
              <>
                <Button
                  component={RouterLink}
                  to="/login"
                  color="inherit"
                  className="app-header-login"
                >
                  Log in
                </Button>
                <Button component={RouterLink} to="/sign-in" variant="contained">
                  Sign up
                </Button>
              </>
            )}

            {user && <RunningIndicator key={user.user_id} userId={user.user_id} />}

            {user && (
              <Tooltip title="Account">
                <IconButton
                  id={profileButtonId}
                  onClick={(event) => setProfileAnchor(event.currentTarget)}
                  aria-label="Open account menu"
                  aria-controls={profileOpen ? profileMenuId : undefined}
                  aria-haspopup="true"
                  aria-expanded={profileOpen ? 'true' : undefined}
                  className="app-header-avatar-button"
                  size="small"
                >
                  <Avatar className="app-header-avatar">
                    {initial || <AccountIcon fontSize="small" />}
                  </Avatar>
                </IconButton>
              </Tooltip>
            )}

            <IconButton
              id={navButtonId}
              onClick={(event) => setNavAnchor(navOpen ? null : event.currentTarget)}
              aria-label={navOpen ? 'Close navigation menu' : 'Open navigation menu'}
              aria-controls={navOpen ? navMenuId : undefined}
              aria-haspopup="true"
              aria-expanded={navOpen ? 'true' : undefined}
              className="app-header-menu-button"
              color="inherit"
            >
              {navOpen ? <CloseIcon /> : <MenuIcon />}
            </IconButton>
          </Box>
        </Toolbar>

        {status && apiStatus !== 'checking' && (
          <Box role="status" className="app-header-status">
            <span className="app-header-status-dot" aria-hidden="true" />
            {status}
          </Box>
        )}
      </AppBar>

      {user && (
        <Menu
          id={profileMenuId}
          anchorEl={profileAnchor}
          open={profileOpen}
          onClose={closeProfile}
          variant="menu"
          anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
          transformOrigin={{ vertical: 'top', horizontal: 'right' }}
          slotProps={{
            list: { 'aria-labelledby': profileButtonId },
            paper: { sx: { minWidth: 240, maxWidth: 'calc(100vw - 32px)' } },
          }}
        >
          {(displayName || user.email) && (
            <Box component="li" role="presentation" className="app-header-menu-identity">
              {displayName && (
                <Typography fontWeight={600} noWrap>
                  {displayName}
                </Typography>
              )}
              {user.email && (
                <Typography variant="body2" color="text.secondary" noWrap>
                  {user.email}
                </Typography>
              )}
              {status && (
                <Typography variant="caption" className="app-header-menu-status">
                  {status}
                </Typography>
              )}
            </Box>
          )}
          {(displayName || user.email) && <Divider component="li" sx={{ my: 0.75 }} />}
          <MenuItem component={RouterLink} to="/profile" onClick={closeProfile}>
            <ListItemIcon>
              <PersonOutlineIcon fontSize="small" />
            </ListItemIcon>
            Go to profile
          </MenuItem>
          {user.role === 'ADMIN' && (
            <MenuItem component={RouterLink} to="/admin-panel" onClick={closeProfile}>
              <ListItemIcon>
                <AdminPanelSettingsOutlinedIcon fontSize="small" />
              </ListItemIcon>
              Admin panel
            </MenuItem>
          )}
          <MenuItem onClick={logout}>
            <ListItemIcon>
              <LogoutIcon fontSize="small" />
            </ListItemIcon>
            Log out
          </MenuItem>
        </Menu>
      )}

      <Menu
        id={navMenuId}
        anchorEl={navAnchor}
        open={navOpen}
        onClose={closeNav}
        variant="menu"
        anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
        transformOrigin={{ vertical: 'top', horizontal: 'right' }}
        slotProps={{
          list: { 'aria-labelledby': navButtonId },
          paper: { sx: { minWidth: 220, maxWidth: 'calc(100vw - 32px)' } },
        }}
      >
        {NAV_LINKS.map((link) => {
          const active = isActivePath(pathname, link.to)
          return (
            <MenuItem
              key={link.to}
              component={RouterLink}
              to={link.to}
              onClick={closeNav}
              selected={active}
              aria-current={active ? 'page' : undefined}
            >
              {link.label}
            </MenuItem>
          )
        })}
        {!user && <Divider component="li" sx={{ my: 0.75 }} />}
        {!user && (
          <MenuItem component={RouterLink} to="/login" onClick={closeNav}>
            Log in
          </MenuItem>
        )}
      </Menu>
    </>
  )
}

export default AppHeader
