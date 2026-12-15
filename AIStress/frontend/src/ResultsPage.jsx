// Results page. Two routes (see App.jsx):
//
//   /results            the history of evaluations that can be analyzed
//                       (results/ResultsList.jsx; logged out: one sample evaluation)
//   /results/:batchId   the results of one evaluation in tabs, with a Download menu
//                       (results/ResultsDetail.jsx; logged out: results/GuestResults.jsx)
//
// This file only picks which of them to show; everything else is in results/
// (see results/README.md).

import { Box, CircularProgress } from '@mui/material'
import { useParams } from 'react-router-dom'
import AppHeader from './AppHeader.jsx'
import SignInPrompt from './preview/SignInPrompt.jsx'
import { GuestResultsDetail, GuestResultsList } from './results/GuestResults.jsx'
import ResultsDetail from './results/ResultsDetail.jsx'
import ResultsList from './results/ResultsList.jsx'
import { useAuth } from './useAuth.js'
import './preview/preview.css'
import './results/results.css'

function ResultsPage() {
  const { user, loading } = useAuth()
  const { batchId } = useParams()

  return (
    <>
      <AppHeader />
      <Box component="main" className="page-container main-content">
        {batchId ? (
          // The evaluation header (EvaluationHeader.jsx) holds the page title here.
          loading ? <CircularProgress size={28} aria-label="Checking session" />
            : user ? <ResultsDetail batchId={batchId} />
              : <GuestResultsDetail batchId={batchId} />
        ) : (
          <>
            <header className="page-header">
              <div>
                <h1 className="page-title">Results</h1>
                <p className="page-subtitle">
                  Your analyzed evaluations. Open one to see a score per cognitive dimension, key
                  findings, core metrics with confidence intervals, and downloads.
                </p>
              </div>
              {!loading && !user && <SignInPrompt message="Log in to analyze your own results." />}
            </header>
            {loading ? <CircularProgress size={28} aria-label="Checking session" />
              : user ? <ResultsList />
                : <GuestResultsList />}
          </>
        )}
      </Box>
    </>
  )
}

export default ResultsPage
