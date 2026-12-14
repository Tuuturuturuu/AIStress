import { useCallback, useEffect, useState } from 'react'
import {
  Alert,
  Avatar,
  Box,
  Button,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  InputLabel,
  MenuItem,
  Select,
  Stack,
  Tab,
  Tabs,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  Typography,
  useMediaQuery,
} from '@mui/material'
import { useTheme } from '@mui/material/styles'
import AccessibilityNewRounded from '@mui/icons-material/AccessibilityNewRounded'
import ApartmentRounded from '@mui/icons-material/ApartmentRounded'
import KeyRounded from '@mui/icons-material/KeyRounded'
import PersonOutlineRounded from '@mui/icons-material/PersonOutlineRounded'
import PrivacyTipOutlined from '@mui/icons-material/PrivacyTipOutlined'
import { ToneChip } from './Accents.jsx'
import AppHeader from './AppHeader.jsx'
import ModelFamilyMark from './ModelFamilyMark.jsx'
import { apiUrl, request } from './api.js'
import { useAuth } from './useAuth.js'
import { useNavigate } from 'react-router-dom'
import './ProfilePage.css'

// Each section has a soft tone (accents.css) for its nav icon and panel header icon.
const profileSections = [
  { label: 'Account', Icon: PersonOutlineRounded, tone: 'info' },
  { label: 'Organization', Icon: ApartmentRounded, tone: 'teal' },
  { label: 'API configurations', Icon: KeyRounded, tone: 'violet' },
  { label: 'Accessibility', Icon: AccessibilityNewRounded, tone: 'success' },
  { label: 'Privacy data', Icon: PrivacyTipOutlined, tone: 'warning' },
]

const roleBadges = {
  USER: { label: 'User', tone: 'info' },
  MANAGER: { label: 'Manager', tone: 'teal' },
  ADMIN: { label: 'Admin', tone: 'violet' },
}

function RoleChip({ role }) {
  const badge = roleBadges[role] ?? { label: role, tone: 'neutral' }
  return <ToneChip tone={badge.tone} label={badge.label} />
}

const ollamaModelCategories = [
  'AUDIO',
  'VIDEO',
  'IMAGE',
  'CONVERSACIONAL',
  'OPEN_SOURCE',
  'ESPECIALIZADO_EN_RAZONAMIENTO',
]
const ollamaModelCapabilities = [
  'text',
  'image',
  'audio',
  'video',
  'tools',
  'embeddings',
  'reasoning',
]

function ProfilePage() {
  const { user, signIn } = useAuth()
  const navigate = useNavigate()
  const [activeTab, setActiveTab] = useState(0)
  const [name, setName] = useState(user?.name ?? '')
  const [email, setEmail] = useState(user?.email ?? '')
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [passwordConfirmation, setPasswordConfirmation] = useState('')
  const [accountMessage, setAccountMessage] = useState(null)
  const [accountBusy, setAccountBusy] = useState(false)
  const [deactivationOpen, setDeactivationOpen] = useState(false)
  const [deactivationPassword, setDeactivationPassword] = useState('')
  const [deactivationError, setDeactivationError] = useState('')

  const [organization, setOrganization] = useState(null)
  const [organizationRequests, setOrganizationRequests] = useState([])
  const [organizationError, setOrganizationError] = useState('')
  const [organizationMessage, setOrganizationMessage] = useState('')
  const [organizationLoading, setOrganizationLoading] = useState(false)
  const [organizationBusy, setOrganizationBusy] = useState(false)
  const [searchText, setSearchText] = useState('')
  const [searchPerformed, setSearchPerformed] = useState(false)
  const [searchResults, setSearchResults] = useState([])
  const [organizationName, setOrganizationName] = useState('')
  const [organizationDescription, setOrganizationDescription] = useState('')
  const [organizationAddress, setOrganizationAddress] = useState('')
  const [organizationLogo, setOrganizationLogo] = useState(null)

  const deactivateAccount = async () => {
    setAccountBusy(true)
    setDeactivationError('')
    try {
      await request('/api/profile/account', {
        method: 'DELETE',
        body: JSON.stringify({ current_password: deactivationPassword }),
      })
      signIn(null)
      navigate('/welcome', { replace: true })
    } catch (cause) {
      setDeactivationError(cause.message)
    } finally {
      setAccountBusy(false)
    }
  }

  const loadOrganization = useCallback(async () => {
    setOrganizationLoading(true)
    setOrganizationError('')
    try {
      const [nextOrganization, nextRequests] = await Promise.all([
        request('/api/profile/organization'),
        request('/api/profile/organization/requests'),
      ])
      setOrganization(nextOrganization)
      setOrganizationRequests(nextRequests)
    } catch (cause) {
      setOrganizationError(cause.message)
    } finally {
      setOrganizationLoading(false)
    }
  }, [])

  const saveAccount = async (event) => {
    event.preventDefault()
    setAccountMessage(null)
    if (newPassword && newPassword !== passwordConfirmation) {
      setAccountMessage({
        severity: 'error',
        text: 'Password confirmation does not match.',
      })
      return
    }
    if (newPassword && newPassword.length < 8) {
      setAccountMessage({
        severity: 'error',
        text: 'The new password must be at least 8 characters long.',
      })
      return
    }

    setAccountBusy(true)
    try {
      const updatedUser = await request('/api/profile/account', {
        method: 'PUT',
        body: JSON.stringify({
          name,
          email,
          ...(newPassword && {
            current_password: currentPassword,
            new_password: newPassword,
            new_password_confirmation: passwordConfirmation,
          }),
        }),
      })
      signIn(updatedUser)
      setCurrentPassword('')
      setNewPassword('')
      setPasswordConfirmation('')
      setAccountMessage({ severity: 'success', text: 'Your account details have been updated.' })
    } catch (cause) {
      setAccountMessage({ severity: 'error', text: cause.message })
    } finally {
      setAccountBusy(false)
    }
  }

  const searchOrganizations = async (event) => {
    event.preventDefault()
    setOrganizationError('')
    setOrganizationMessage('')
    try {
      const results = await request(
        `/api/profile/organization/search?q=${encodeURIComponent(searchText.trim())}`,
      )
      setSearchResults(results)
      setSearchPerformed(true)
    } catch (cause) {
      setOrganizationError(cause.message)
    }
  }

  const requestMembership = async (organizationId) => {
    setOrganizationBusy(true)
    setOrganizationError('')
    setOrganizationMessage('')
    try {
      const createdRequest = await request(
        `/api/profile/organization/requests/${organizationId}`,
        { method: 'POST' },
      )
      setOrganizationRequests((previous) => [createdRequest, ...previous])
      setOrganizationMessage('Request sent. A manager must approve it before you can join.')
    } catch (cause) {
      setOrganizationError(cause.message)
    } finally {
      setOrganizationBusy(false)
    }
  }

  const createOrganization = async (event) => {
    event.preventDefault()
    setOrganizationBusy(true)
    setOrganizationError('')
    setOrganizationMessage('')
    const formData = new FormData()
    formData.set('name', organizationName)
    formData.set('description', organizationDescription)
    formData.set('address', organizationAddress)
    if (organizationLogo) formData.set('logo', organizationLogo)

    try {
      const createdOrganization = await request('/api/profile/organization', {
        method: 'POST',
        body: formData,
      })
      setOrganization(createdOrganization)
      setOrganizationName('')
      setOrganizationDescription('')
      setOrganizationAddress('')
      setOrganizationLogo(null)
      signIn(await request('/api/auth/me'))
      setOrganizationMessage('Organization created. You are now a manager.')
    } catch (cause) {
      setOrganizationError(cause.message)
    } finally {
      setOrganizationBusy(false)
    }
  }

  const decideRequest = async (requestId, decision) => {
    setOrganizationBusy(true)
    setOrganizationError('')
    setOrganizationMessage('')
    try {
      await request(`/api/profile/organization/requests/${requestId}/decision`, {
        method: 'POST',
        body: JSON.stringify({ status: decision }),
      })
      await loadOrganization()
      setOrganizationMessage(
        decision === 'APPROVED' ? 'Request approved.' : 'Request rejected.',
      )
    } catch (cause) {
      setOrganizationError(cause.message)
    } finally {
      setOrganizationBusy(false)
    }
  }

  const promoteMember = async (memberId, currentPassword) => {
    setOrganizationBusy(true)
    setOrganizationError('')
    setOrganizationMessage('')
    try {
      await request(`/api/profile/organization/members/${memberId}/manager`, {
        method: 'POST',
        body: JSON.stringify({ current_password: currentPassword }),
      })
      await loadOrganization()
      setOrganizationMessage('The member is now an organization manager.')
      return true
    } catch (cause) {
      setOrganizationError(cause.message)
      throw cause
    } finally {
      setOrganizationBusy(false)
    }
  }

  const demoteMember = async (memberId, currentPassword) => {
    setOrganizationBusy(true)
    setOrganizationError('')
    setOrganizationMessage('')
    try {
      await request(`/api/profile/organization/members/${memberId}/user`, {
        method: 'POST',
        body: JSON.stringify({ current_password: currentPassword }),
      })
      await loadOrganization()
      setOrganizationMessage('The member is now a user.')
      return true
    } catch (cause) {
      setOrganizationError(cause.message)
      throw cause
    } finally {
      setOrganizationBusy(false)
    }
  }

  const removeMember = async (memberId, currentPassword) => {
    setOrganizationBusy(true)
    setOrganizationError('')
    setOrganizationMessage('')
    try {
      await request(`/api/profile/organization/members/${memberId}`, {
        method: 'DELETE',
        body: JSON.stringify({ current_password: currentPassword }),
      })
      await loadOrganization()
      setOrganizationMessage('The user was removed from the organization.')
      return true
    } catch (cause) {
      setOrganizationError(cause.message)
      throw cause
    } finally {
      setOrganizationBusy(false)
    }
  }

  const deactivateOrganization = async (currentPassword) => {
    setOrganizationBusy(true)
    setOrganizationError('')
    setOrganizationMessage('')
    try {
      await request('/api/profile/organization', {
        method: 'DELETE',
        body: JSON.stringify({ current_password: currentPassword }),
      })
      setOrganization(null)
      signIn(await request('/api/auth/me'))
      setOrganizationRequests(await request('/api/profile/organization/requests'))
      setOrganizationMessage('Organization deactivated. Its members are no longer affiliated.')
      return true
    } catch (cause) {
      setOrganizationError(cause.message)
      throw cause
    } finally {
      setOrganizationBusy(false)
    }
  }

  const theme = useTheme()
  const compactNav = useMediaQuery(theme.breakpoints.down('md'))

  return (
    <>
      <AppHeader />
      <Box component="main" className="page-container main-content profile-page">
        <header className="page-header">
          <div>
            <h1 className="page-title">Profile</h1>
            <p className="page-subtitle">
              Manage your account details, organization membership, and model access.
            </p>
          </div>
        </header>
        <Box className="profile-layout">
          <Tabs
            orientation={compactNav ? 'horizontal' : 'vertical'}
            variant="scrollable"
            scrollButtons="auto"
            value={activeTab}
            onChange={(_, value) => {
              setActiveTab(value)
              if (value === 1) loadOrganization()
            }}
            aria-label="Profile sections"
            className={compactNav ? 'profile-nav' : 'profile-nav profile-nav--vertical'}
          >
            {profileSections.map(({ label, Icon, tone }) => (
              <Tab
                key={label}
                label={label}
                icon={<Icon fontSize="small" className="profile-nav-icon" />}
                iconPosition="start"
                className={`profile-nav-tab tone-${tone}`}
              />
            ))}
          </Tabs>
          <Box className="profile-panel" role="tabpanel">
            {activeTab === 0 && (
              <Stack spacing={3}>
                <PanelHeader
                  title="Account"
                  description="Your personal details and sign-in credentials."
                />
                <Box className="profile-identity">
                  <Avatar className="profile-avatar profile-avatar--initials">{user?.name?.[0]}</Avatar>
                  <Box className="profile-identity-text">
                    <Typography fontWeight={700} noWrap>{user?.name}</Typography>
                    <Typography variant="body2" color="text.secondary" noWrap>
                      {user?.email}
                    </Typography>
                  </Box>
                  <RoleChip role={user?.role} />
                </Box>
                {accountMessage && (
                  <Alert severity={accountMessage.severity}>{accountMessage.text}</Alert>
                )}
                <Panel component="form" onSubmit={saveAccount}>
                  <PanelBlock
                    title="Personal details"
                    description="The name and email address associated with your account."
                  >
                    <Box className="form-grid">
                      <TextField
                        label="Name"
                        value={name}
                        onChange={(event) => setName(event.target.value)}
                        required
                        fullWidth
                        inputProps={{ maxLength: 120 }}
                      />
                      <TextField
                        label="Email"
                        type="email"
                        value={email}
                        onChange={(event) => setEmail(event.target.value)}
                        required
                        fullWidth
                      />
                    </Box>
                  </PanelBlock>
                  <PanelBlock
                    title="Change password"
                    description="Leave these fields empty to keep your current password."
                  >
                    <Stack spacing={3}>
                      <TextField
                        label="Current password"
                        type="password"
                        value={currentPassword}
                        onChange={(event) => setCurrentPassword(event.target.value)}
                        autoComplete="current-password"
                        required={Boolean(newPassword)}
                        fullWidth
                      />
                      <Box className="form-grid profile-form-grid-top">
                        <TextField
                          label="New password"
                          type="password"
                          value={newPassword}
                          onChange={(event) => setNewPassword(event.target.value)}
                          autoComplete="new-password"
                          inputProps={{ minLength: 8, maxLength: 128 }}
                          helperText="Use between 8 and 128 characters."
                          fullWidth
                        />
                        <TextField
                          label="Confirm new password"
                          type="password"
                          value={passwordConfirmation}
                          onChange={(event) => setPasswordConfirmation(event.target.value)}
                          autoComplete="new-password"
                          required={Boolean(newPassword)}
                          inputProps={{ minLength: 8, maxLength: 128 }}
                          fullWidth
                        />
                      </Box>
                    </Stack>
                  </PanelBlock>
                  <PanelFooter>
                    <Button type="submit" variant="contained" disabled={accountBusy}>
                      {accountBusy ? <CircularProgress size={22} /> : 'Save changes'}
                    </Button>
                  </PanelFooter>
                </Panel>
                <Panel>
                  <PanelBlock
                    title="Deactivate account"
                    description="Your account will be deactivated and you will be signed out. This action preserves your account history."
                    action={(
                      <Button
                        type="button"
                        color="error"
                        variant="outlined"
                        onClick={() => {
                          setDeactivationPassword('')
                          setDeactivationError('')
                          setDeactivationOpen(true)
                        }}
                      >
                        Deactivate my account
                      </Button>
                    )}
                  />
                </Panel>
              </Stack>
            )}

            {activeTab === 1 && (
              <Stack spacing={3}>
                <PanelHeader
                  title="Organization"
                  description="Work with your team by joining an existing organization or creating your own."
                />
                {organizationError && <Alert severity="error">{organizationError}</Alert>}
                {organizationMessage && <Alert severity="success">{organizationMessage}</Alert>}
                {organizationLoading && (
                  <Box className="profile-loading">
                    <CircularProgress size={28} aria-label="Loading organization" />
                  </Box>
                )}
                {!organizationLoading && organization && (
                  <OrganizationDetails
                    organization={organization}
                    busy={organizationBusy}
                    onDecide={decideRequest}
                    onPromote={promoteMember}
                    onDemote={demoteMember}
                    onDeactivate={deactivateOrganization}
                    onRemoveMember={removeMember}
                    userId={user?.user_id}
                  />
                )}
                {!organizationLoading && !organization && user?.role === 'ADMIN' && (
                  <Alert severity="info">
                    ADMIN accounts are global and cannot belong to organizations.
                  </Alert>
                )}
                {!organizationLoading && !organization && user?.role !== 'ADMIN' && (
                  <OrganizationOptions
                    busy={organizationBusy}
                    name={organizationName}
                    description={organizationDescription}
                    address={organizationAddress}
                    logo={organizationLogo}
                    searchText={searchText}
                    searchPerformed={searchPerformed}
                    results={searchResults}
                    requests={organizationRequests}
                    onNameChange={setOrganizationName}
                    onDescriptionChange={setOrganizationDescription}
                    onAddressChange={setOrganizationAddress}
                    onLogoChange={(event) => setOrganizationLogo(event.target.files?.[0] ?? null)}
                    onSearchTextChange={(value) => {
                      setSearchText(value)
                      setSearchPerformed(false)
                      setSearchResults([])
                    }}
                    onCreate={createOrganization}
                    onSearch={searchOrganizations}
                    onRequest={requestMembership}
                  />
                )}
              </Stack>
            )}

            {activeTab === 2 && <APIConfigurationsPanel user={user} />}
            {activeTab === 3 && <EmptyPanel title="Accessibility" />}
            {activeTab === 4 && <EmptyPanel title="Privacy data" />}
          </Box>
        </Box>
      </Box>
      <Dialog
        open={deactivationOpen}
        onClose={() => {
          if (!accountBusy) setDeactivationOpen(false)
        }}
        aria-labelledby="deactivate-account-title"
      >
        <DialogTitle id="deactivate-account-title">Deactivate your account?</DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ pt: 1 }}>
            <Typography color="text.secondary">
              Your organization membership will be removed. If you are its only active manager,
              first promote another manager or deactivate the organization.
            </Typography>
            {deactivationError && <Alert severity="error">{deactivationError}</Alert>}
            <TextField
              label="Current password"
              type="password"
              value={deactivationPassword}
              onChange={(event) => setDeactivationPassword(event.target.value)}
              autoComplete="current-password"
              required
              fullWidth
            />
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button color="inherit" onClick={() => setDeactivationOpen(false)} disabled={accountBusy}>
            Cancel
          </Button>
          <Button
            color="error"
            variant="contained"
            onClick={deactivateAccount}
            disabled={accountBusy || !deactivationPassword}
          >
            {accountBusy ? <CircularProgress size={22} /> : 'Deactivate account'}
          </Button>
        </DialogActions>
      </Dialog>
    </>
  )
}

function OrganizationOptions({
  busy,
  name,
  description,
  address,
  logo,
  searchText,
  searchPerformed,
  results,
  requests,
  onNameChange,
  onDescriptionChange,
  onAddressChange,
  onLogoChange,
  onSearchTextChange,
  onCreate,
  onSearch,
  onRequest,
}) {
  const [activeOptionTab, setActiveOptionTab] = useState(0)

  return (
    <Stack spacing={3}>
      <Tabs
        value={activeOptionTab}
        onChange={(_, value) => setActiveOptionTab(value)}
        variant="scrollable"
        scrollButtons="auto"
        aria-label="Organization options"
        className="organization-option-tabs"
      >
        <Tab label="Request access" />
        <Tab label="Create organization" />
      </Tabs>
      <Box className="organization-option-content" role="tabpanel">
        {activeOptionTab === 0 && (
          <Stack spacing={3}>
            <Panel component="form" onSubmit={onSearch}>
              <PanelBlock
                title="Request access"
                description="Search for an organization. One of its managers must approve your request."
              >
                <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5}>
                  <TextField
                    label="Organization name"
                    value={searchText}
                    onChange={(event) => onSearchTextChange(event.target.value)}
                    inputProps={{ minLength: 2, maxLength: 160 }}
                    required
                    fullWidth
                  />
                  <Button
                    type="submit"
                    variant="outlined"
                    disabled={busy}
                    sx={{ flexShrink: 0 }}
                  >
                    Search organizations
                  </Button>
                </Stack>
              </PanelBlock>
              {(results.length > 0 || searchPerformed) && (
                <PanelBlock>
                  {results.length > 0 && (
                    <Box className="profile-list">
                      {results.map((organization) => {
                        const pending = requests.some(
                          (joinRequest) => joinRequest.organization_id === organization.org_id
                            && joinRequest.status === 'PENDING',
                        )
                        return (
                          <Box key={organization.org_id} className="profile-row">
                            <Box className="profile-row-main">
                              {organization.logo_url && (
                                <Avatar
                                  src={apiUrl(organization.logo_url)}
                                  alt={`${organization.name} logo`}
                                />
                              )}
                              <Box className="profile-row-text">
                                <Typography fontWeight={600}>{organization.name}</Typography>
                                <Typography variant="body2" color="text.secondary">
                                  {organization.description} · {organization.address}
                                </Typography>
                              </Box>
                            </Box>
                            <Button
                              size="small"
                              variant="outlined"
                              onClick={() => onRequest(organization.org_id)}
                              disabled={busy || pending}
                            >
                              {pending ? 'Pending' : 'Request to join'}
                            </Button>
                          </Box>
                        )
                      })}
                    </Box>
                  )}
                  {searchPerformed && results.length === 0 && (
                    <Typography color="text.secondary">
                      No matching organizations were found in the app.
                    </Typography>
                  )}
                </PanelBlock>
              )}
            </Panel>
            {requests.length > 0 && (
              <Panel>
                <PanelBlock title="My requests">
                  <Box className="profile-list">
                    {requests.map((joinRequest) => (
                      <Box key={joinRequest.request_id} className="profile-row">
                        <Typography fontWeight={600} className="profile-row-text">
                          {joinRequest.organization_name}
                        </Typography>
                        <ToneChip
                          tone={requestStatusTone(joinRequest.status)}
                          label={requestStatusLabel(joinRequest.status)}
                        />
                      </Box>
                    ))}
                  </Box>
                </PanelBlock>
              </Panel>
            )}
          </Stack>
        )}
        {activeOptionTab === 1 && (
          <Panel component="form" onSubmit={onCreate}>
            <PanelBlock
              title="Create an organization"
              description="You will become the first manager of the new organization."
            >
              <Stack spacing={3}>
                <TextField
                  label="Name"
                  value={name}
                  onChange={(event) => onNameChange(event.target.value)}
                  required
                  fullWidth
                  inputProps={{ maxLength: 160 }}
                />
                <TextField
                  label="Description"
                  value={description}
                  onChange={(event) => onDescriptionChange(event.target.value)}
                  required
                  fullWidth
                  multiline
                  minRows={3}
                />
                <TextField
                  label="Address"
                  value={address}
                  onChange={(event) => onAddressChange(event.target.value)}
                  required
                  fullWidth
                />
                <Box className="profile-file-field">
                  <Button variant="outlined" color="inherit" component="label">
                    {logo ? `Logo: ${logo.name}` : 'Choose logo (optional)'}
                    <input
                      hidden
                      type="file"
                      accept="image/png,image/jpeg,image/webp"
                      onChange={onLogoChange}
                    />
                  </Button>
                  <Typography variant="caption" color="text.secondary">
                    PNG, JPEG, or WebP; up to 5 MiB.
                  </Typography>
                </Box>
              </Stack>
            </PanelBlock>
            <PanelFooter>
              <Button type="submit" variant="contained" disabled={busy}>
                Create organization
              </Button>
            </PanelFooter>
          </Panel>
        )}
      </Box>
    </Stack>
  )
}

function OrganizationDetails({
  organization,
  busy,
  onDecide,
  onPromote,
  onDemote,
  onDeactivate,
  onRemoveMember,
  userId,
}) {
  const [pendingAction, setPendingAction] = useState(null)
  const [actionPassword, setActionPassword] = useState('')
  const [actionError, setActionError] = useState('')
  const isManager = organization.members.some(
    (member) => member.user_id === userId && member.role === 'MANAGER',
  )

  const requestSensitiveAction = (action) => {
    setPendingAction(action)
    setActionPassword('')
    setActionError('')
  }

  const confirmSensitiveAction = async () => {
    if (!pendingAction || !actionPassword) return
    setActionError('')
    try {
      if (pendingAction.type === 'promote') {
        await onPromote(pendingAction.memberId, actionPassword)
      } else if (pendingAction.type === 'demote') {
        await onDemote(pendingAction.memberId, actionPassword)
      } else if (pendingAction.type === 'remove') {
        await onRemoveMember(pendingAction.memberId, actionPassword)
      } else {
        await onDeactivate(actionPassword)
      }
      setPendingAction(null)
    } catch (cause) {
      setActionError(cause.message)
    }
  }

  return (
    <Stack spacing={3}>
      <Panel>
        <PanelBlock>
          <Box className="profile-identity">
            {organization.logo_url && (
              <Avatar
                src={apiUrl(organization.logo_url)}
                alt={`${organization.name} logo`}
                className="profile-avatar"
              />
            )}
            <Box className="profile-identity-text">
              <Typography variant="h5" component="h3">{organization.name}</Typography>
              <Typography color="text.secondary">{organization.address}</Typography>
            </Box>
          </Box>
          {organization.description && (
            <Typography className="profile-description">{organization.description}</Typography>
          )}
        </PanelBlock>
        <PanelBlock title={`Members (${organization.members.length})`}>
          <Box className="profile-list">
            {organization.members.map((member) => (
              <Box key={member.user_id} className="profile-row">
                <Box className="profile-row-text">
                  <Typography fontWeight={600}>{member.name}</Typography>
                  <Typography variant="body2" color="text.secondary">{member.email}</Typography>
                </Box>
                <Box className="profile-row-actions">
                  <RoleChip role={member.role === 'MANAGER' ? 'MANAGER' : 'USER'} />
                  {isManager && member.role === 'USER' && (
                    <Button
                      size="small"
                      variant="outlined"
                      disabled={busy}
                      onClick={() => requestSensitiveAction({
                        type: 'promote',
                        memberId: member.user_id,
                        memberName: member.name,
                      })}
                    >
                      Make manager
                    </Button>
                  )}
                  {isManager && member.role === 'MANAGER' && member.user_id !== userId && (
                    <Button
                      size="small"
                      variant="outlined"
                      color="inherit"
                      disabled={busy}
                      onClick={() => requestSensitiveAction({
                        type: 'demote',
                        memberId: member.user_id,
                        memberName: member.name,
                      })}
                    >
                      Remove manager role
                    </Button>
                  )}
                  {isManager && member.role === 'USER' && (
                    <Button
                      size="small"
                      variant="outlined"
                      color="error"
                      disabled={busy}
                      onClick={() => requestSensitiveAction({
                        type: 'remove',
                        memberId: member.user_id,
                        memberName: member.name,
                      })}
                    >
                      Remove from organization
                    </Button>
                  )}
                </Box>
              </Box>
            ))}
          </Box>
        </PanelBlock>
      </Panel>

      {isManager && (
        <>
          <Panel>
            <PanelBlock
              title={`Pending requests (${organization.pending_requests.length})`}
              description="People who asked to join this organization."
            >
              {organization.pending_requests.length === 0 && (
                <Typography color="text.secondary">There are no pending requests.</Typography>
              )}
              {organization.pending_requests.length > 0 && (
                <Box className="profile-list">
                  {organization.pending_requests.map((joinRequest) => (
                    <Box key={joinRequest.request_id} className="profile-row">
                      <Box className="profile-row-text">
                        <Typography fontWeight={600}>{joinRequest.user.name}</Typography>
                        <Typography variant="body2" color="text.secondary">
                          {joinRequest.user.email}
                        </Typography>
                      </Box>
                      <Box className="profile-row-actions">
                        <Button
                          size="small"
                          variant="outlined"
                          color="inherit"
                          disabled={busy}
                          onClick={() => onDecide(joinRequest.request_id, 'REJECTED')}
                        >
                          Reject
                        </Button>
                        <Button
                          size="small"
                          variant="contained"
                          disabled={busy}
                          onClick={() => onDecide(joinRequest.request_id, 'APPROVED')}
                        >
                          Approve
                        </Button>
                      </Box>
                    </Box>
                  ))}
                </Box>
              )}
            </PanelBlock>
          </Panel>
          <Panel>
            <PanelBlock
              title="Deactivate organization"
              description="All members will be detached, managers will become users, and pending requests will be cancelled. Configurations and history will be kept."
              action={(
                <Button
                  color="error"
                  variant="outlined"
                  disabled={busy}
                  onClick={() => requestSensitiveAction({ type: 'deactivate-organization' })}
                >
                  Deactivate organization
                </Button>
              )}
            />
          </Panel>
        </>
      )}
      <Dialog
        open={pendingAction !== null}
        onClose={() => {
          if (!busy) setPendingAction(null)
        }}
        aria-labelledby="organization-confirm-title"
      >
        <DialogTitle id="organization-confirm-title">
          {pendingAction?.type === 'promote' && `Make ${pendingAction.memberName} a manager?`}
          {pendingAction?.type === 'demote' && `Remove manager role from ${pendingAction.memberName}?`}
          {pendingAction?.type === 'remove' && `Remove ${pendingAction.memberName} from the organization?`}
          {pendingAction?.type === 'deactivate-organization'
            && `Deactivate ${organization.name}?`}
        </DialogTitle>
        <DialogContent>
          <Stack spacing={2} sx={{ pt: 1 }}>
            <Typography color="text.secondary">
              {pendingAction?.type === 'deactivate-organization'
                ? 'Members will be detached, managers will become users, and pending requests will be cancelled. Configurations and history will be preserved.'
                : 'Confirm this change by entering your current password.'}
            </Typography>
            {actionError && <Alert severity="error">{actionError}</Alert>}
            <TextField
              label="Your current password"
              type="password"
              value={actionPassword}
              onChange={(event) => setActionPassword(event.target.value)}
              autoComplete="current-password"
              required
              fullWidth
            />
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button color="inherit" onClick={() => setPendingAction(null)} disabled={busy}>
            Cancel
          </Button>
          <Button
            color={pendingAction?.type === 'deactivate-organization'
              || pendingAction?.type === 'remove' ? 'error' : 'primary'}
            variant="contained"
            disabled={busy || !actionPassword}
            onClick={confirmSensitiveAction}
          >
            {busy ? <CircularProgress size={22} /> : 'Confirm'}
          </Button>
        </DialogActions>
      </Dialog>
    </Stack>
  )
}

function APIConfigurationsPanel({ user }) {
  const canManage = user?.role === 'MANAGER'
    || (user?.role === 'USER' && user.org_id === null)
  const [catalog, setCatalog] = useState({ models: [], configurations: [] })
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [selectedModel, setSelectedModel] = useState('')
  const [editingConfiguration, setEditingConfiguration] = useState(null)
  const [credentialsJson, setCredentialsJson] = useState('')
  const [endpoint, setEndpoint] = useState('')
  const [temperature, setTemperature] = useState('')
  const [maxTokens, setMaxTokens] = useState('')
  const [ollamaModels, setOllamaModels] = useState([])
  const [ollamaUrl, setOllamaUrl] = useState('')
  const [discoveredOllamaModels, setDiscoveredOllamaModels] = useState([])
  const [discoveryOpen, setDiscoveryOpen] = useState(false)
  const [ollamaEditModel, setOllamaEditModel] = useState(null)
  const [ollamaEditForm, setOllamaEditForm] = useState(emptyOllamaModelForm())
  const [activeConfigurationTab, setActiveConfigurationTab] = useState(0)

  const loadConfigurations = useCallback(async () => {
    setError('')
    const [configurationCatalog, managedModels] = await Promise.all([
      request('/api/profile/api-configurations'),
      request('/api/profile/ollama/models'),
    ])
    setCatalog(configurationCatalog)
    setOllamaModels(managedModels)
  }, [])

  useEffect(() => {
    if (user?.role === 'ADMIN') return undefined
    let active = true
    Promise.all([
      request('/api/profile/api-configurations'),
      request('/api/profile/ollama/models'),
    ])
      .then(([response, managedModels]) => {
        if (!active) return
        setCatalog(response)
        setOllamaModels(managedModels)
      })
      .catch((cause) => {
        if (active) setError(cause.message)
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [user?.user_id, user?.role])

  const resetForm = () => {
    setSelectedModel('')
    setEditingConfiguration(null)
    setCredentialsJson('')
    setEndpoint('')
    setTemperature('')
    setMaxTokens('')
  }

  const beginEdit = (configuration) => {
    setEditingConfiguration(configuration)
    setSelectedModel(String(configuration.model_id))
    setCredentialsJson('')
    setEndpoint(configuration.endpoint ?? '')
    setTemperature(configuration.temperature ?? '')
    setMaxTokens(configuration.max_tokens ?? '')
    setError('')
    setMessage('')
    setActiveConfigurationTab(0)
  }

  const discoverOllamaModels = async (event) => {
    event.preventDefault()
    setBusy(true)
    setError('')
    setMessage('')
    try {
      const result = await request('/api/profile/ollama/discover', {
        method: 'POST',
        body: JSON.stringify({ base_url: ollamaUrl }),
      })
      setDiscoveredOllamaModels(result)
      setDiscoveryOpen(true)
      if (result.length === 0) setMessage('No models were found at this Ollama address.')
    } catch (cause) {
      setError(cause.message)
    } finally {
      setBusy(false)
    }
  }

  const registerDiscoveredOllamaModel = async (model) => {
    setBusy(true)
    setError('')
    setMessage('')
    try {
      await request('/api/profile/ollama/models', {
        method: 'POST',
        body: JSON.stringify({
          name: model.name,
          description: `${model.name} served by Ollama.`,
          base_url: ollamaUrl,
        }),
      })
      await loadConfigurations()
      setMessage(`${model.name} is now available in the model catalog.`)
    } catch (cause) {
      setError(cause.message)
    } finally {
      setBusy(false)
    }
  }

  const toggleOllamaModel = async (model) => {
    setBusy(true)
    setError('')
    setMessage('')
    try {
      await request(`/api/profile/ollama/models/${model.model_id}`, {
        method: 'PATCH',
        body: JSON.stringify({ is_active: !model.is_active }),
      })
      await loadConfigurations()
      setMessage(model.is_active ? 'Ollama model deactivated.' : 'Ollama model activated.')
    } catch (cause) {
      setError(cause.message)
    } finally {
      setBusy(false)
    }
  }

  const beginEditOllamaModel = (model) => {
    setOllamaEditModel(model)
    setOllamaEditForm({
      name: model.name,
      version: model.version ?? '',
      provider: model.provider ?? '',
      category: model.category ?? 'CONVERSACIONAL',
      country: model.country ?? '',
      year: model.year == null ? '' : String(model.year),
      parameter_size: model.parameter_size ?? '',
      description: model.description ?? '',
      capabilities: model.capabilities ?? [],
    })
  }

  const saveOllamaModel = async (event) => {
    event.preventDefault()
    if (!ollamaEditModel) return
    setBusy(true)
    setError('')
    try {
      await request(`/api/profile/ollama/models/${ollamaEditModel.model_id}`, {
        method: 'PATCH',
        body: JSON.stringify({
          ...ollamaEditForm,
          country: ollamaEditForm.country.trim() || null,
          year: ollamaEditForm.year === '' ? null : Number(ollamaEditForm.year),
          parameter_size: ollamaEditForm.parameter_size.trim() || null,
        }),
      })
      setOllamaEditModel(null)
      await loadConfigurations()
      setMessage('Ollama model updated.')
    } catch (cause) {
      setError(cause.message)
    } finally {
      setBusy(false)
    }
  }

  const submitConfiguration = async (event) => {
    event.preventDefault()
    setBusy(true)
    setError('')
    setMessage('')
    if (
      (editingConfiguration?.runtime ?? selectedModelDetails?.runtime) === 'OLLAMA'
    ) {
      setError('Ollama models do not require API configurations.')
      setBusy(false)
      return
    }
    let credentials
    if (credentialsJson.trim()) {
      try {
        credentials = JSON.parse(credentialsJson)
      } catch {
        setError('Credentials must be valid JSON.')
        setBusy(false)
        return
      }
      if (
        credentials === null
        || Array.isArray(credentials)
        || typeof credentials !== 'object'
        || Object.keys(credentials).length === 0
      ) {
        setError('Credentials must be a non-empty JSON object.')
        setBusy(false)
        return
      }
    } else if (
      !editingConfiguration
      && selectedModelDetails?.runtime !== 'OLLAMA'
    ) {
      setError('Enter the credentials as a JSON object.')
      setBusy(false)
      return
    }

    const payload = {
      ...(credentials && { credentials }),
      ...(selectedModelDetails?.runtime !== 'OLLAMA' && {
        endpoint: endpoint.trim() || null,
      }),
      temperature: temperature === '' ? null : Number(temperature),
      max_tokens: maxTokens === '' ? null : Number(maxTokens),
    }
    try {
      const modelId = editingConfiguration?.model_id ?? Number(selectedModel)
      await request(`/api/profile/api-configurations/${modelId}`, {
        method: editingConfiguration ? 'PUT' : 'POST',
        body: JSON.stringify(payload),
      })
      await loadConfigurations()
      resetForm()
      setMessage('API configuration saved.')
    } catch (cause) {
      setError(cause.message)
    } finally {
      setBusy(false)
    }
  }

  const configuredModelIds = new Set(
    catalog.configurations.map((configuration) => configuration.model_id),
  )
  const unconfiguredModels = catalog.models.filter(
    (model) => model.runtime !== 'OLLAMA' && !configuredModelIds.has(model.model_id),
  )
  const unconfiguredExternalModels = unconfiguredModels
  const selectedModelDetails = catalog.models.find(
    (model) => model.model_id === Number(selectedModel),
  )
  const configurationRuntime = editingConfiguration?.runtime
    ?? selectedModelDetails?.runtime
  const catalogEmpty = catalog.models.length === 0 && ollamaModels.length === 0
  const showConfigurationForm = canManage
    && (unconfiguredExternalModels.length > 0 || Boolean(editingConfiguration))

  const panelHeader = (
    <PanelHeader
      title="API configurations"
      description="Connect your Ollama servers and manage credentials for external model providers."
    />
  )

  if (user?.role === 'ADMIN') {
    return (
      <Stack spacing={3}>
        {panelHeader}
        <Alert severity="info">API configurations are not available to ADMIN accounts.</Alert>
      </Stack>
    )
  }

  return (
    <Stack spacing={3}>
      {panelHeader}
      {user?.role === 'USER' && user.org_id !== null && (
        <Alert severity="info">
          You can view the models configured by your organization managers. Only managers can add
          or edit organization configurations.
        </Alert>
      )}
      {error && <Alert severity="error">{error}</Alert>}
      {message && <Alert severity="success">{message}</Alert>}
      {loading && (
        <Box className="profile-loading">
          <CircularProgress size={28} aria-label="Loading API configurations" />
        </Box>
      )}
      {!loading && catalogEmpty && (
        <Alert severity="info">
          No active models are available in the catalog yet.
        </Alert>
      )}
      {!loading && (
        <Stack spacing={3}>
          <Tabs
            value={activeConfigurationTab}
            onChange={(_, value) => setActiveConfigurationTab(value)}
            variant="scrollable"
            scrollButtons="auto"
            aria-label="API configuration types"
            className="organization-option-tabs"
          >
            <Tab
              label="External models"
              id="api-configuration-tab-external"
              aria-controls="api-configuration-panel-external"
            />
            <Tab
              label="Local models (Ollama)"
              id="api-configuration-tab-local"
              aria-controls="api-configuration-panel-local"
            />
          </Tabs>
          {activeConfigurationTab === 0 && (
            <Stack
              spacing={3}
              className="organization-option-content"
              role="tabpanel"
              id="api-configuration-panel-external"
              aria-labelledby="api-configuration-tab-external"
            >
              {catalog.configurations.length > 0 && (
                <Panel>
                  <PanelBlock title={`Configured models (${catalog.configurations.length})`}>
                    <Box className="profile-list">
                      {catalog.configurations.map((configuration) => (
                        <Box key={configuration.model_id} className="profile-row">
                          <Box className="profile-row-main profile-row-main--top">
                            <ModelFamilyMark model={configuration} />
                            <Box className="profile-row-text">
                              <Typography fontWeight={600}>{configuration.model_name}</Typography>
                              <Typography variant="body2" color="text.secondary">
                                {configuration.provider}
                              </Typography>
                              {canManage && (
                                <Typography variant="caption" color="text.secondary" component="p">
                                  Credentials are encrypted and never returned to the browser.
                                </Typography>
                              )}
                            </Box>
                          </Box>
                          {canManage && (
                            <Button
                              size="small"
                              variant="outlined"
                              disabled={busy}
                              onClick={() => beginEdit(configuration)}
                            >
                              Edit configuration
                            </Button>
                          )}
                        </Box>
                      ))}
                    </Box>
                  </PanelBlock>
                </Panel>
              )}
              {showConfigurationForm && (
                <Panel component="form" onSubmit={submitConfiguration}>
                  <PanelBlock
                    title={editingConfiguration ? 'Edit configuration' : 'Add a model configuration'}
                    description={editingConfiguration
                      ? `${editingConfiguration.provider} — ${editingConfiguration.model_name}`
                      : 'Store the credentials needed to call an external model provider.'}
                  >
                    <Stack spacing={3}>
                      {!editingConfiguration && (
                        <TextField
                          select
                          label="Model"
                          value={selectedModel}
                          onChange={(event) => setSelectedModel(event.target.value)}
                          required
                          fullWidth
                          disabled={unconfiguredModels.length === 0 || busy}
                        >
                          {unconfiguredExternalModels.map((model) => (
                            <MenuItem key={model.model_id} value={String(model.model_id)}>
                              {model.name} {model.version} -- {model.provider}
                            </MenuItem>
                          ))}
                        </TextField>
                      )}
                      {configurationRuntime !== 'OLLAMA' && (
                        <>
                          <TextField
                            label="Credentials (JSON)"
                            value={credentialsJson}
                            onChange={(event) => setCredentialsJson(event.target.value)}
                            placeholder={editingConfiguration
                              ? 'Leave blank to keep the saved credentials'
                              : '{"api_key":"your-key"}'}
                            helperText="Credentials are encrypted before being stored. Provider-specific forms will be added later."
                            multiline
                            minRows={3}
                            required={!editingConfiguration}
                            disabled={busy}
                            fullWidth
                          />
                          <TextField
                            label="Endpoint (optional)"
                            value={endpoint}
                            onChange={(event) => setEndpoint(event.target.value)}
                            disabled={busy}
                            fullWidth
                          />
                        </>
                      )}
                      {configurationRuntime !== 'OLLAMA' && (
                        <Box className="form-grid">
                          <TextField
                            label="Temperature (optional)"
                            type="number"
                            value={temperature}
                            onChange={(event) => setTemperature(event.target.value)}
                            inputProps={{ min: 0, max: 9.9999, step: 0.1 }}
                            disabled={busy}
                            fullWidth
                          />
                          <TextField
                            label="Maximum tokens (optional)"
                            type="number"
                            value={maxTokens}
                            onChange={(event) => setMaxTokens(event.target.value)}
                            inputProps={{ min: 1, step: 1 }}
                            disabled={busy}
                            fullWidth
                          />
                        </Box>
                      )}
                      {unconfiguredExternalModels.length === 0 && !editingConfiguration && (
                        <Typography color="text.secondary">
                          All external models already have a configuration. Ollama models do not require one.
                        </Typography>
                      )}
                    </Stack>
                  </PanelBlock>
                  {(configurationRuntime !== 'OLLAMA' || editingConfiguration) && (
                    <PanelFooter>
                      {editingConfiguration && (
                        <Button
                          type="button"
                          variant="outlined"
                          color="inherit"
                          disabled={busy}
                          onClick={resetForm}
                        >
                          Cancel
                        </Button>
                      )}
                      {configurationRuntime !== 'OLLAMA' && (
                        <Button
                          type="submit"
                          variant="contained"
                          disabled={busy || (!editingConfiguration && !selectedModel)}
                        >
                          {busy ? <CircularProgress size={22} /> : 'Save configuration'}
                        </Button>
                      )}
                    </PanelFooter>
                  )}
                </Panel>
              )}
              {!catalogEmpty && !showConfigurationForm && catalog.configurations.length === 0 && (
                <Alert severity="info">
                  {canManage
                    ? 'No external models are available in the catalog yet.'
                    : 'Your organization has not configured any external models yet.'}
                </Alert>
              )}
            </Stack>
          )}
          {activeConfigurationTab === 1 && (
            <Stack
              spacing={3}
              className="organization-option-content"
              role="tabpanel"
              id="api-configuration-panel-local"
              aria-labelledby="api-configuration-tab-local"
            >
              {canManage && (
                <Panel component="form" onSubmit={discoverOllamaModels}>
                  <PanelBlock
                    title="Discover models from your Ollama server"
                    description="Enter the local or private-network URL of your Ollama server. Models you add will belong to your account or organization."
                  >
                    <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5}>
                      <TextField
                        label="Ollama server URL"
                        placeholder="http://192.168.1.20:11434"
                        type="url"
                        value={ollamaUrl}
                        onChange={(event) => {
                          setOllamaUrl(event.target.value)
                          setDiscoveryOpen(false)
                        }}
                        required
                        fullWidth
                        disabled={busy}
                      />
                      <Button
                        type="submit"
                        variant="contained"
                        disabled={busy || !ollamaUrl.trim()}
                        sx={{ minWidth: { sm: 190 }, flexShrink: 0 }}
                      >
                        {busy ? <CircularProgress size={22} /> : 'Discover models'}
                      </Button>
                    </Stack>
                  </PanelBlock>
                </Panel>
              )}
              {ollamaModels.length > 0 && (
                <Panel>
                  <PanelBlock
                    title={`Ollama models (${ollamaModels.length})`}
                    description="These models are managed by Ollama and do not need API credentials."
                  />
                  <TableContainer className="profile-table">
                    <Table size="small" aria-label="Ollama models managed by this account">
                      <TableHead>
                        <TableRow>
                          <TableCell>Model</TableCell>
                          <TableCell>Provider</TableCell>
                          <TableCell>Server</TableCell>
                          <TableCell>Status</TableCell>
                          {canManage && <TableCell align="right">Actions</TableCell>}
                        </TableRow>
                      </TableHead>
                      <TableBody>
                        {ollamaModels.map((model) => (
                          <TableRow key={model.model_id}>
                            <TableCell>
                              <Box className="profile-model-cell">
                                <ModelFamilyMark model={model} size="sm" />
                                <Box className="profile-row-text">
                                  <Typography fontWeight={600}>{model.name}</Typography>
                                  <Typography variant="caption" color="text.secondary">
                                    {[model.parameter_size, model.model_format, model.quantization]
                                      .filter(Boolean)
                                      .join(' · ') || model.runtime_model_name}
                                  </Typography>
                                </Box>
                              </Box>
                            </TableCell>
                            <TableCell>{model.provider}</TableCell>
                            <TableCell sx={{ maxWidth: 240, overflowWrap: 'anywhere' }}>
                              {model.ollama_base_url}
                            </TableCell>
                            <TableCell>
                              <ToneChip
                                tone={model.is_active ? 'success' : 'neutral'}
                                label={model.is_active ? 'Active' : 'Inactive'}
                              />
                            </TableCell>
                            {canManage && (
                              <TableCell align="right">
                                <Stack
                                  direction={{ xs: 'column', sm: 'row' }}
                                  spacing={1}
                                  justifyContent="flex-end"
                                >
                                  <Button
                                    size="small"
                                    variant="outlined"
                                    color="inherit"
                                    disabled={busy}
                                    onClick={() => beginEditOllamaModel(model)}
                                  >
                                    Edit
                                  </Button>
                                  <Button
                                    size="small"
                                    variant="outlined"
                                    color={model.is_active ? 'error' : 'primary'}
                                    disabled={busy}
                                    onClick={() => toggleOllamaModel(model)}
                                  >
                                    {model.is_active ? 'Deactivate' : 'Activate'}
                                  </Button>
                                </Stack>
                              </TableCell>
                            )}
                          </TableRow>
                        ))}
                      </TableBody>
                    </Table>
                  </TableContainer>
                </Panel>
              )}
              {!catalogEmpty && !canManage && ollamaModels.length === 0 && (
                <Alert severity="info">
                  Your organization has not added any Ollama models yet.
                </Alert>
              )}
            </Stack>
          )}
        </Stack>
      )}
      <Dialog
        open={discoveryOpen}
        onClose={() => {
          if (!busy) setDiscoveryOpen(false)
        }}
        fullWidth
        maxWidth="md"
      >
        <DialogTitle>Ollama models detected</DialogTitle>
        <DialogContent>
          {discoveredOllamaModels.length === 0 ? (
            <Alert severity="info">
              No models were found at this Ollama address.
            </Alert>
          ) : (
            <Box className="profile-list">
              {discoveredOllamaModels.map((model) => {
                const registeredModel = ollamaModels.find(
                  (entry) => entry.runtime_model_name?.toLowerCase() === model.name.toLowerCase()
                    && entry.ollama_base_url === ollamaUrl.trim().replace(/\/+$/, ''),
                )
                return (
                  <Box key={model.name} className="profile-row">
                    <Box className="profile-row-main">
                      <ModelFamilyMark model={model} />
                      <Box className="profile-row-text">
                        <Typography fontWeight={600}>{model.name}</Typography>
                        <Typography variant="body2" color="text.secondary">
                          {[model.family, model.parameter_size, model.model_format, model.quantization]
                            .filter(Boolean)
                            .join(' · ') || 'No additional metadata'}
                        </Typography>
                      </Box>
                    </Box>
                    {registeredModel?.is_active ? (
                      <ToneChip tone="success" label="Already added" />
                    ) : (
                      <Button
                        size="small"
                        variant="outlined"
                        disabled={busy}
                        onClick={() => registerDiscoveredOllamaModel(model)}
                      >
                        {registeredModel ? 'Reactivate' : 'Add model'}
                      </Button>
                    )}
                  </Box>
                )
              })}
            </Box>
          )}
        </DialogContent>
        <DialogActions>
          <Button color="inherit" onClick={() => setDiscoveryOpen(false)} disabled={busy}>
            Close
          </Button>
        </DialogActions>
      </Dialog>
      <Dialog
        open={Boolean(ollamaEditModel)}
        onClose={() => {
          if (!busy) setOllamaEditModel(null)
        }}
        fullWidth
        maxWidth="sm"
      >
        <Box component="form" onSubmit={saveOllamaModel}>
          <DialogTitle>Edit Ollama model</DialogTitle>
          <DialogContent>
            <Stack spacing={2} sx={{ pt: 1 }}>
              <TextField
                label="Model name"
                value={ollamaEditForm.name}
                onChange={(event) => setOllamaEditForm({
                  ...ollamaEditForm,
                  name: event.target.value,
                })}
                required
                fullWidth
              />
              <TextField
                label="Version"
                value={ollamaEditForm.version}
                onChange={(event) => setOllamaEditForm({
                  ...ollamaEditForm,
                  version: event.target.value,
                })}
                required
                fullWidth
              />
              <TextField
                label="Provider"
                value={ollamaEditForm.provider}
                onChange={(event) => setOllamaEditForm({
                  ...ollamaEditForm,
                  provider: event.target.value,
                })}
                required
                fullWidth
              />
              <TextField
                select
                label="Category"
                value={ollamaEditForm.category}
                onChange={(event) => setOllamaEditForm({
                  ...ollamaEditForm,
                  category: event.target.value,
                })}
                required
                fullWidth
              >
                {ollamaModelCategories.map((category) => (
                  <MenuItem key={category} value={category}>{category}</MenuItem>
                ))}
              </TextField>
              <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
                <TextField
                  label="Country of origin (optional)"
                  value={ollamaEditForm.country}
                  onChange={(event) => setOllamaEditForm({
                    ...ollamaEditForm,
                    country: event.target.value,
                  })}
                  inputProps={{ maxLength: 120 }}
                  fullWidth
                />
                <TextField
                  label="Year (optional)"
                  type="number"
                  value={ollamaEditForm.year}
                  onChange={(event) => setOllamaEditForm({
                    ...ollamaEditForm,
                    year: event.target.value,
                  })}
                  inputProps={{ min: 1950, max: new Date().getFullYear() + 1, step: 1 }}
                  fullWidth
                />
              </Stack>
              <TextField
                label="Parameter size (optional)"
                value={ollamaEditForm.parameter_size}
                onChange={(event) => setOllamaEditForm({
                  ...ollamaEditForm,
                  parameter_size: event.target.value,
                })}
                inputProps={{ maxLength: 80 }}
                fullWidth
              />
              <TextField
                label="Description"
                value={ollamaEditForm.description}
                onChange={(event) => setOllamaEditForm({
                  ...ollamaEditForm,
                  description: event.target.value,
                })}
                multiline
                minRows={3}
                inputProps={{ maxLength: 2000 }}
                fullWidth
              />
              <FormControl fullWidth>
                <InputLabel id="ollama-model-capabilities-label">Capabilities</InputLabel>
                <Select
                  labelId="ollama-model-capabilities-label"
                  multiple
                  label="Capabilities"
                  value={ollamaEditForm.capabilities}
                  onChange={(event) => setOllamaEditForm({
                    ...ollamaEditForm,
                    capabilities: event.target.value,
                  })}
                  renderValue={(selected) => selected.join(', ')}
                >
                  {ollamaModelCapabilities.map((capability) => (
                    <MenuItem key={capability} value={capability}>{capability}</MenuItem>
                  ))}
                </Select>
              </FormControl>
            </Stack>
          </DialogContent>
          <DialogActions>
            <Button color="inherit" onClick={() => setOllamaEditModel(null)} disabled={busy}>
              Cancel
            </Button>
            <Button type="submit" variant="contained" disabled={busy || !ollamaEditForm.name.trim()}>
              Save model
            </Button>
          </DialogActions>
        </Box>
      </Dialog>
    </Stack>
  )
}

function requestStatusTone(status) {
  if (status === 'APPROVED') return 'success'
  if (status === 'REJECTED') return 'danger'
  return 'neutral'
}

function requestStatusLabel(status) {
  if (status === 'APPROVED') return 'Approved'
  if (status === 'REJECTED') return 'Rejected'
  if (status === 'CANCELLED') return 'Cancelled after joining another organization'
  return 'Pending'
}

function emptyOllamaModelForm() {
  return {
    name: '',
    version: '',
    provider: '',
    category: 'CONVERSACIONAL',
    country: '',
    year: '',
    parameter_size: '',
    description: '',
    capabilities: [],
  }
}

// Section title with a small tinted icon tile in the section's tone.
function PanelHeader({ title, description }) {
  const section = profileSections.find((item) => item.label === title)
  const Icon = section?.Icon
  return (
    <div className={`profile-panel-header${section ? ` tone-${section.tone}` : ''}`}>
      {Icon && (
        <span className="profile-section-icon" aria-hidden="true">
          <Icon fontSize="small" />
        </span>
      )}
      <div className="profile-panel-header-text">
        <h2 className="section-title">{title}</h2>
        {description && <p className="muted">{description}</p>}
      </div>
    </div>
  )
}

function Panel({ component = 'section', children, ...props }) {
  return (
    <Box component={component} className="profile-card" {...props}>
      {children}
    </Box>
  )
}

function PanelBlock({ title, description, action, children }) {
  const hasHeader = Boolean(title || description || action)
  return (
    <div className="profile-card-block">
      {hasHeader && (
        <div className={children ? 'profile-card-header' : 'profile-card-header profile-card-header--solo'}>
          <div className="profile-card-heading">
            {title && <h3 className="profile-card-title">{title}</h3>}
            {description && <p className="profile-card-description">{description}</p>}
          </div>
          {action && <div className="profile-card-action">{action}</div>}
        </div>
      )}
      {children}
    </div>
  )
}

function PanelFooter({ children }) {
  return <div className="profile-card-footer">{children}</div>
}

function EmptyPanel({ title }) {
  return (
    <Stack spacing={3}>
      <PanelHeader title={title} />
      <Panel>
        <div className="profile-card-block profile-empty-panel">
          <Typography color="text.secondary">
            There are no settings in this section yet.
          </Typography>
        </div>
      </Panel>
    </Stack>
  )
}

export default ProfilePage
