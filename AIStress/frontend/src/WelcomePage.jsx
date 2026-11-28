import { Box, Button, CircularProgress, Typography } from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import ArrowForwardIcon from '@mui/icons-material/ArrowForward'
import AssessmentOutlinedIcon from '@mui/icons-material/AssessmentOutlined'
import PsychologyOutlinedIcon from '@mui/icons-material/PsychologyOutlined'
import ShieldOutlinedIcon from '@mui/icons-material/ShieldOutlined'
import AppHeader from './AppHeader.jsx'
import { useAuth } from './useAuth.js'
import './AuthPages.css'

const features = [
  {
    title: 'Comparable evaluations',
    description: 'Organize tests and compare responses from different models in one place.',
    icon: AssessmentOutlinedIcon,
  },
  {
    title: 'Analysis dimensions',
    description: 'Explore bias, hallucinations, memory, attention, and linguistic robustness.',
    icon: PsychologyOutlinedIcon,
  },
  {
    title: 'Clear results',
    description: 'Review scores and responses to understand how each model behaves.',
    icon: ShieldOutlinedIcon,
  },
]

function WelcomePage() {
  const { user, loading } = useAuth()

  return (
    <>
      <AppHeader />
      <Box component="main" className="page-container">
        <Box component="section" className="welcome-hero" aria-labelledby="welcome-title">
          <p className="page-eyebrow welcome-eyebrow">Responsible AI evaluation</p>
          <Typography id="welcome-title" variant="h1" className="welcome-title">
            Understand how AI models respond.
          </Typography>
          <Typography className="welcome-subtitle">
            AIStress brings tests, dimensions, and results together so you can explore model
            behavior clearly and consistently.
          </Typography>

          <Box className="welcome-actions">
            <Button
              component={RouterLink}
              to="/models"
              variant="contained"
              size="large"
              endIcon={<ArrowForwardIcon />}
            >
              Browse models
            </Button>
            {loading ? (
              <Box className="welcome-actions-loading">
                <CircularProgress size={20} aria-label="Checking session" />
              </Box>
            ) : user ? (
              <Button
                component={RouterLink}
                to="/profile"
                variant="outlined"
                color="inherit"
                size="large"
              >
                Go to profile
              </Button>
            ) : (
              <Button
                component={RouterLink}
                to="/sign-in"
                variant="outlined"
                color="inherit"
                size="large"
              >
                Sign up
              </Button>
            )}
          </Box>
        </Box>

        <Box component="section" className="welcome-features" aria-labelledby="features-title">
          <Typography
            id="features-title"
            variant="h3"
            component="h2"
            className="welcome-features-heading"
          >
            Everything you need to evaluate models with confidence.
          </Typography>
          <Box component="ul" className="feature-grid">
            {features.map(({ title, description, icon: Icon }) => (
              <Box component="li" key={title} className="feature-item">
                <span className="feature-icon" aria-hidden="true">
                  <Icon />
                </span>
                <Typography variant="h5" component="h3" className="feature-title">
                  {title}
                </Typography>
                <Typography className="feature-text">{description}</Typography>
              </Box>
            ))}
          </Box>
        </Box>
      </Box>
    </>
  )
}

export default WelcomePage
