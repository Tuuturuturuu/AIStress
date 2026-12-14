import { useEffect, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  CircularProgress,
  Divider,
  Stack,
  Tab,
  Tabs,
  TextField,
  Typography,
} from '@mui/material'
import { ToneChip } from './Accents.jsx'
import AppHeader from './AppHeader.jsx'
import AdminModelsPanel from './AdminModelsPanel.jsx'
import AdminTestsPanel from './AdminTestsPanel.jsx'
import { adminRequest } from './api.js'
import { useAuth } from './useAuth.js'

function AdminPanel() {
  const { user } = useAuth()
  const [adminKey, setAdminKey] = useState('')
  const [keyInput, setKeyInput] = useState('')
  const [users, setUsers] = useState([])
  const [organizations, setOrganizations] = useState([])
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [activeSection, setActiveSection] = useState(0)
  const hasAdminSession = user?.role === 'ADMIN'
  const hasAccess = hasAdminSession || Boolean(adminKey)

  useEffect(() => {
    if (!hasAccess) return undefined

    let active = true
    const loadAdministrationData = async () => {
      setLoading(true)
      setError('')
      try {
        const [nextUsers, nextOrganizations] = await Promise.all([
          adminRequest('/api/users', adminKey),
          adminRequest('/api/organizations', adminKey),
        ])
        if (!active) return
        setUsers(nextUsers)
        setOrganizations(nextOrganizations)
      } catch (cause) {
        if (active) setError(cause.message)
      } finally {
        if (active) setLoading(false)
      }
    }

    loadAdministrationData()
    return () => { active = false }
  }, [adminKey, hasAccess])

  const unlockPanel = async (event) => {
    event.preventDefault()
    setError('')
    const candidateKey = keyInput.trim()
    try {
      await adminRequest('/api/users', candidateKey)
      setAdminKey(candidateKey)
      setKeyInput('')
    } catch (cause) {
      setError(cause.message)
    }
  }

  return (
    <>
      <AppHeader />
      <Box component="main" className="page-container main-content">
        <header className="page-header">
          <div>
            <p className="page-eyebrow">Platform administration</p>
            <h1 className="page-title">Admin Panel</h1>
            <p className="page-subtitle">
              Manage accounts, organizations, the AI model catalog, and the test catalog.
            </p>
          </div>
        </header>

        {!hasAccess && (
          <Card className="status-card" sx={{ maxWidth: 520 }}>
            <CardContent>
              <Stack spacing={2.5} component="form" onSubmit={unlockPanel}>
                <Box>
                  <Typography variant="h5" component="h2">
                    Enter the admin key
                  </Typography>
                  <Typography color="text.secondary" sx={{ mt: 1 }}>
                    This panel does not require a regular user account. The admin key is kept only
                    in memory for this page visit.
                  </Typography>
                </Box>
                <TextField
                  label="Admin key"
                  type="password"
                  value={keyInput}
                  onChange={(event) => setKeyInput(event.target.value)}
                  required
                  fullWidth
                  autoComplete="current-password"
                />
                {error && <Alert severity="error">{error}</Alert>}
                <Button
                  type="submit"
                  variant="contained"
                  size="large"
                  disabled={!keyInput.trim()}
                  sx={{ alignSelf: { xs: 'stretch', sm: 'flex-start' } }}
                >
                  Open Admin Panel
                </Button>
              </Stack>
            </CardContent>
          </Card>
        )}

        {hasAccess && (
          <Stack spacing={4}>
            {error && <Alert severity="error">{error}</Alert>}
            <Tabs
              value={activeSection}
              onChange={(_, value) => setActiveSection(value)}
              aria-label="Administration sections"
              variant="scrollable"
              scrollButtons={false}
            >
              <Tab label="Users & Organizations" />
              <Tab label="AI Models" />
              <Tab label="Tests" />
            </Tabs>
            {activeSection === 2 ? (
              <AdminTestsPanel adminKey={adminKey} />
            ) : activeSection === 1 ? (
              <AdminModelsPanel adminKey={adminKey} />
            ) : (
              <Stack spacing={3}>
                <Box>
                  <Typography component="h2" className="section-title" sx={{ mb: 1 }}>
                    Users & Organizations
                  </Typography>
                  <Typography color="text.secondary" sx={{ maxWidth: 640 }}>
                    Browse accounts, organizations, and roles. Membership and access requests
                    are managed by each organization.
                  </Typography>
                </Box>
                {loading && (
                  <Box sx={{ py: 4, color: 'text.secondary' }}>
                    <CircularProgress size={28} aria-label="Loading global data" />
                  </Box>
                )}
                {!loading && !error && (
                  <Box className="form-grid">
                    <Card className="status-card">
                      <CardContent>
                        <PanelHeading title="Users" count={users.length} />
                        <Divider sx={{ mt: 2 }} />
                        {users.length ? users.map((adminUser) => (
                          <Box key={adminUser.user_id} className="record-row">
                            <Typography fontWeight={600} sx={{ overflowWrap: 'anywhere' }}>
                              {adminUser.name}
                            </Typography>
                            <Typography
                              variant="body2"
                              color="text.secondary"
                              sx={{ overflowWrap: 'anywhere' }}
                            >
                              {adminUser.email}
                            </Typography>
                            <Stack
                              direction="row"
                              spacing={1}
                              useFlexGap
                              flexWrap="wrap"
                              alignItems="center"
                              sx={{ mt: 1 }}
                            >
                              <Chip size="small" label={adminUser.role} />
                              <StatusChip active={adminUser.is_active} />
                              <Typography variant="caption" color="text.secondary">
                                {adminUser.org_id
                                  ? `Organization ${adminUser.org_id}`
                                  : 'No organization'}
                              </Typography>
                            </Stack>
                          </Box>
                        )) : (
                          <EmptyText>There are no users yet.</EmptyText>
                        )}
                      </CardContent>
                    </Card>

                    <Card className="status-card">
                      <CardContent>
                        <PanelHeading title="Organizations" count={organizations.length} />
                        <Divider sx={{ mt: 2 }} />
                        {organizations.length ? organizations.map((organization) => (
                          <Box key={organization.org_id} className="record-row">
                            <Stack
                              direction="row"
                              spacing={1}
                              justifyContent="space-between"
                              alignItems="flex-start"
                            >
                              <Box sx={{ minWidth: 0 }}>
                                <Typography fontWeight={600} sx={{ overflowWrap: 'anywhere' }}>
                                  {organization.name}
                                </Typography>
                                <Typography variant="body2" color="text.secondary">
                                  {organization.members.length} members
                                </Typography>
                              </Box>
                              <StatusChip active={organization.is_active} />
                            </Stack>
                            {organization.members.length > 0 && (
                              <Box
                                component="ul"
                                className="surface-muted"
                                sx={{ listStyle: 'none', m: 0, mt: 1.5, px: 1.5, py: 1 }}
                              >
                                {organization.members.map((member) => (
                                  <Typography
                                    key={member.user_id}
                                    component="li"
                                    variant="body2"
                                    color="text.secondary"
                                    sx={{ overflowWrap: 'anywhere' }}
                                  >
                                    {member.name} · {member.role}
                                  </Typography>
                                ))}
                              </Box>
                            )}
                          </Box>
                        )) : (
                          <EmptyText>There are no organizations yet.</EmptyText>
                        )}
                      </CardContent>
                    </Card>
                  </Box>
                )}
              </Stack>
            )}
          </Stack>
        )}
      </Box>
    </>
  )
}

function PanelHeading({ title, count }) {
  return (
    <Stack direction="row" spacing={1.5} alignItems="center">
      <Typography variant="h5" component="h3">
        {title}
      </Typography>
      <Chip size="small" label={count} />
    </Stack>
  )
}

function StatusChip({ active }) {
  return <ToneChip tone={active ? 'success' : 'neutral'} label={active ? 'Active' : 'Inactive'} />
}

function EmptyText({ children }) {
  return (
    <Typography color="text.secondary" sx={{ pt: 2 }}>
      {children}
    </Typography>
  )
}

export default AdminPanel
