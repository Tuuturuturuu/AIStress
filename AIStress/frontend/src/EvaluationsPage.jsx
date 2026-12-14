import { useState } from 'react'
import { Alert, Box, Button, CircularProgress, Tab, Tabs, Typography } from '@mui/material'
import { useSearchParams } from 'react-router-dom'
import AppHeader from './AppHeader.jsx'
import EvaluationHistory from './evaluations/EvaluationHistory.jsx'
import NewEvaluationWizard from './evaluations/NewEvaluationWizard.jsx'
import TestCatalog from './evaluations/TestCatalog.jsx'
import { formatIdList, parseIdList } from './evaluations/catalogTable.js'
import SignInPrompt from './preview/SignInPrompt.jsx'
import { useAuth } from './useAuth.js'
import './evaluations/evaluations.css'

const tabs = [
  { value: 'catalog', label: 'Test catalog' },
  { value: 'new', label: 'New evaluation' },
  { value: 'history', label: 'History' },
]

function PageHeader({ aside = null }) {
  return (
    <header className="page-header">
      <div>
        <h1 className="page-title">Evaluations</h1>
        <p className="page-subtitle">
          Explore the available tests, run them against your models, and review past runs.
        </p>
      </div>
      {aside}
    </header>
  )
}

function EvaluationsPage() {
  const { user, loading, error, refreshUser } = useAuth()

  if (loading) {
    return (
      <>
        <AppHeader />
        <Box component="main" className="page-container main-content">
          <PageHeader />
          <CircularProgress size={28} aria-label="Checking session" />
        </Box>
      </>
    )
  }
  return user ? <EvaluationsWorkspace /> : <EvaluationsGuestPreview error={error} onRetry={refreshUser} />
}

// Logged-out visitors: the read-only test catalog, with a low-key log-in hint in the header.
function EvaluationsGuestPreview({ error, onRetry }) {
  return (
    <>
      <AppHeader />
      <Box component="main" className="page-container main-content">
        <PageHeader
          aside={<SignInPrompt message="Log in to run these tests on your models." />}
        />

        {error && (
          <Alert
            severity="error"
            sx={{ mb: 3 }}
            action={<Button color="inherit" size="small" onClick={onRetry}>Retry</Button>}
          >
            Could not verify your session: {error}
          </Alert>
        )}

        <div className="preview-section-heading">
          <Typography variant="h5" component="h2">Test catalog</Typography>
          <Typography variant="body2" color="text.secondary">
            Browse the tests available today. Log in to select tests and run them.
          </Typography>
        </div>
        <TestCatalog readOnly />
      </Box>
    </>
  )
}

function EvaluationsWorkspace() {
  const [searchParams, setSearchParams] = useSearchParams()
  const requestedTab = searchParams.get('tab')
  const tab = tabs.some((item) => item.value === requestedTab) ? requestedTab : 'catalog'
  // Read once: the wizard keeps its own selection while the user switches tabs.
  const [initialModelId] = useState(() => searchParams.get('model'))
  // Tests preselected from the catalog (or from ?tests=1,2,3 on first load). The wizard stays
  // mounted, so each new request bumps `token` and the wizard applies it once.
  const [testPreselect, setTestPreselect] = useState(() => {
    const ids = parseIdList(searchParams.get('tests'))
    return { ids, token: ids.length ? 1 : 0 }
  })

  const selectTab = (value) => {
    setSearchParams({ tab: value }, { replace: true })
  }

  const evaluateTests = (ids) => {
    if (ids.length === 0) return
    setTestPreselect((current) => ({ ids, token: current.token + 1 }))
    setSearchParams({ tab: 'new', tests: formatIdList(ids) }, { replace: true })
  }

  return (
    <>
      <AppHeader />
      <Box component="main" className="page-container main-content">
        <PageHeader />

        <Tabs
          value={tab}
          onChange={(_, value) => selectTab(value)}
          aria-label="Evaluation sections"
          variant="scrollable"
          scrollButtons={false}
          className="eval-tabs"
        >
          {tabs.map((item) => (
            <Tab
              key={item.value}
              value={item.value}
              label={item.label}
              id={`evaluations-tab-${item.value}`}
              aria-controls={`evaluations-panel-${item.value}`}
            />
          ))}
        </Tabs>

        {tab === 'catalog' && (
          <TabPanel value="catalog">
            <TestCatalog onStartEvaluation={() => selectTab('new')} onEvaluateTests={evaluateTests} />
          </TabPanel>
        )}
        {/* Kept mounted so the wizard selection survives switching tabs. */}
        <TabPanel value="new" hidden={tab !== 'new'}>
          <NewEvaluationWizard initialModelId={initialModelId} testPreselect={testPreselect} />
        </TabPanel>
        {tab === 'history' && (
          <TabPanel value="history">
            <EvaluationHistory onStartEvaluation={() => selectTab('new')} />
          </TabPanel>
        )}
      </Box>
    </>
  )
}

function TabPanel({ value, hidden = false, children }) {
  return (
    <div
      role="tabpanel"
      id={`evaluations-panel-${value}`}
      aria-labelledby={`evaluations-tab-${value}`}
      hidden={hidden}
    >
      {children}
    </div>
  )
}

export default EvaluationsPage
