import { Box, Button, Paper, Stack, Typography } from '@mui/material'
import InsightsOutlined from '@mui/icons-material/InsightsOutlined'
import { Link as RouterLink } from 'react-router-dom'
import AppHeader from './AppHeader.jsx'

function ResultsPage() {
  return (
    <>
      <AppHeader />
      <Box component="main" className="page-container main-content">
        <header className="page-header">
          <div>
            <h1 className="page-title">Results</h1>
            <p className="page-subtitle">Review scores and metrics from completed evaluations.</p>
          </div>
        </header>

        <Paper variant="outlined" sx={{ px: { xs: 3, md: 6 }, py: { xs: 6, md: 10 } }}>
          <Stack spacing={2} alignItems="center" textAlign="center">
            <InsightsOutlined sx={{ fontSize: 40, color: 'text.secondary' }} aria-hidden="true" />
            <Typography variant="h5" component="h2">
              No results yet
            </Typography>
            <Typography variant="body2" color="text.secondary">
              This section is coming soon.
            </Typography>
            <Button component={RouterLink} to="/models" variant="contained" sx={{ mt: 1 }}>
              Browse models
            </Button>
          </Stack>
        </Paper>
      </Box>
    </>
  )
}

export default ResultsPage
