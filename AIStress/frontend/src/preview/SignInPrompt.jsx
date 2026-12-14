import LockOutlined from '@mui/icons-material/LockOutlined'
import { Link as RouterLink } from 'react-router-dom'
import './preview.css'

// Low-key log-in hint for logged-out visitors. Sits in the page header corner so the
// page content (catalog, sample analysis) stays the first thing people see.
function SignInPrompt({ message }) {
  return (
    <aside className="signin-hint" aria-label="Log in or sign up">
      <LockOutlined className="signin-hint-icon" aria-hidden="true" />
      <p className="signin-hint-text">{message}</p>
      <span className="signin-hint-actions">
        <RouterLink to="/login" className="signin-hint-link">Log in</RouterLink>
        <span aria-hidden="true">·</span>
        <RouterLink to="/sign-in" className="signin-hint-link">Sign up</RouterLink>
      </span>
    </aside>
  )
}

export default SignInPrompt
