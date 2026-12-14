import { createTheme, responsiveFontSizes } from '@mui/material/styles'

// Design tokens. Keep in sync with the CSS custom properties in index.css.
export const tokens = {
  black: '#000000',
  white: '#ffffff',
  text: '#000000',
  textMuted: '#5e5e5e',
  textSubtle: '#8a8a8a',
  border: '#e5e5e5',
  borderStrong: '#cbcbcb',
  surface: '#ffffff',
  surfaceMuted: '#f6f6f6',
  surfaceHover: '#eeeeee',
  accent: '#276ef1',
  // Accent tints (new): soft background, outline, and a darker accent for small text.
  accentSoft: '#f0f5fe',
  accentBorder: '#bed4fb',
  accentText: '#1d5bd0',
  success: '#05944f',
  warning: '#b26b00',
  danger: '#d6201b',
  radius: 8,
  fontFamily:
    '"Inter", system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif',
}

const floatingShadow = '0 8px 24px rgba(0, 0, 0, 0.08), 0 1px 2px rgba(0, 0, 0, 0.04)'
// Flat surfaces: no shadow for low elevations, one soft shadow for floating layers
// (menus, popovers, dialogs, temporary drawers).
const shadows = Array.from({ length: 25 }, (_, index) => (index < 5 ? 'none' : floatingShadow))

let theme = createTheme({
  palette: {
    mode: 'light',
    primary: { main: tokens.black, light: '#333333', dark: tokens.black, contrastText: tokens.white },
    secondary: { main: '#545454', light: '#757575', dark: '#333333', contrastText: tokens.white },
    info: { main: tokens.accent, contrastText: tokens.white },
    success: { main: tokens.success, contrastText: tokens.white },
    warning: { main: tokens.warning, contrastText: tokens.white },
    error: { main: tokens.danger, contrastText: tokens.white },
    text: { primary: tokens.text, secondary: tokens.textMuted, disabled: '#afafaf' },
    divider: tokens.border,
    background: { default: tokens.white, paper: tokens.white },
    grey: {
      50: '#fafafa',
      100: '#f6f6f6',
      200: '#eeeeee',
      300: '#e5e5e5',
      400: '#cbcbcb',
      500: '#afafaf',
      600: '#8a8a8a',
      700: '#5e5e5e',
      800: '#333333',
      900: '#141414',
    },
    action: {
      hover: 'rgba(0, 0, 0, 0.04)',
      selected: 'rgba(0, 0, 0, 0.06)',
      focus: 'rgba(0, 0, 0, 0.12)',
    },
  },
  shape: { borderRadius: tokens.radius },
  shadows,
  typography: {
    fontFamily: tokens.fontFamily,
    fontWeightRegular: 400,
    fontWeightMedium: 500,
    fontWeightBold: 700,
    h1: { fontSize: '3.25rem', fontWeight: 800, lineHeight: 1.08, letterSpacing: '-0.035em' },
    h2: { fontSize: '2.5rem', fontWeight: 800, lineHeight: 1.12, letterSpacing: '-0.03em' },
    h3: { fontSize: '2rem', fontWeight: 700, lineHeight: 1.18, letterSpacing: '-0.025em' },
    h4: { fontSize: '1.5rem', fontWeight: 700, lineHeight: 1.25, letterSpacing: '-0.02em' },
    h5: { fontSize: '1.25rem', fontWeight: 700, lineHeight: 1.3, letterSpacing: '-0.015em' },
    h6: { fontSize: '1.0625rem', fontWeight: 600, lineHeight: 1.4, letterSpacing: '-0.01em' },
    subtitle1: { fontSize: '1rem', fontWeight: 500, lineHeight: 1.5 },
    subtitle2: { fontSize: '0.875rem', fontWeight: 600, lineHeight: 1.5 },
    body1: { fontSize: '1rem', lineHeight: 1.6 },
    body2: { fontSize: '0.875rem', lineHeight: 1.55 },
    button: { fontWeight: 600, textTransform: 'none', letterSpacing: 0 },
    caption: { fontSize: '0.75rem', lineHeight: 1.5, color: tokens.textMuted },
    overline: { fontSize: '0.75rem', fontWeight: 600, lineHeight: 1.6, letterSpacing: '0.08em' },
  },
  components: {
    MuiCssBaseline: {
      styleOverrides: {
        body: { backgroundColor: tokens.white, color: tokens.text },
      },
    },
    MuiAppBar: {
      defaultProps: { elevation: 0, color: 'inherit', position: 'static' },
      styleOverrides: {
        root: {
          backgroundColor: tokens.white,
          color: tokens.text,
          borderBottom: `1px solid ${tokens.border}`,
          boxShadow: 'none',
        },
      },
    },
    MuiToolbar: {
      styleOverrides: { root: { minHeight: 64 } },
    },
    MuiButtonBase: {
      defaultProps: { disableRipple: true },
      styleOverrides: {
        root: {
          '&.Mui-focusVisible': { outline: `2px solid ${tokens.accent}`, outlineOffset: 2 },
        },
      },
    },
    MuiButton: {
      defaultProps: { disableElevation: true },
      styleOverrides: {
        root: {
          borderRadius: tokens.radius,
          fontWeight: 600,
          textTransform: 'none',
          boxShadow: 'none',
          padding: '9px 18px',
          lineHeight: 1.4,
          transition: 'background-color 120ms ease, border-color 120ms ease, color 120ms ease',
          '&:hover': { boxShadow: 'none' },
        },
        sizeSmall: { padding: '5px 12px', fontSize: '0.8125rem' },
        sizeLarge: { padding: '12px 24px', fontSize: '1rem' },
        contained: {
          '&.Mui-disabled': { backgroundColor: tokens.surfaceHover, color: '#afafaf' },
        },
        containedPrimary: {
          backgroundColor: tokens.black,
          color: tokens.white,
          '&:hover': { backgroundColor: '#333333' },
        },
        outlined: {
          borderWidth: 1,
          '&:hover': { borderWidth: 1 },
        },
        outlinedPrimary: {
          borderColor: tokens.black,
          color: tokens.black,
          '&:hover': { borderColor: tokens.black, backgroundColor: tokens.surfaceMuted },
        },
        outlinedInherit: {
          borderColor: tokens.borderStrong,
          '&:hover': { borderColor: tokens.black, backgroundColor: tokens.surfaceMuted },
        },
        text: {
          padding: '9px 12px',
          '&:hover': { backgroundColor: tokens.surfaceMuted },
        },
        textPrimary: { color: tokens.black },
      },
    },
    MuiIconButton: {
      styleOverrides: {
        root: { '&:hover': { backgroundColor: tokens.surfaceMuted } },
      },
    },
    MuiPaper: {
      defaultProps: { elevation: 0 },
      styleOverrides: {
        root: { backgroundImage: 'none' },
        rounded: { borderRadius: tokens.radius },
        outlined: { borderColor: tokens.border },
      },
    },
    MuiCard: {
      defaultProps: { elevation: 0 },
      styleOverrides: {
        root: {
          border: `1px solid ${tokens.border}`,
          borderRadius: tokens.radius,
          boxShadow: 'none',
          backgroundImage: 'none',
        },
      },
    },
    MuiCardContent: {
      styleOverrides: {
        root: { padding: 24, '&:last-child': { paddingBottom: 24 } },
      },
    },
    MuiChip: {
      styleOverrides: {
        root: { borderRadius: 6, fontWeight: 500, fontSize: '0.8125rem' },
        sizeSmall: { height: 24, fontSize: '0.75rem' },
        filled: {
          '&.MuiChip-colorDefault': { backgroundColor: tokens.surfaceMuted, color: tokens.text },
        },
        outlined: {
          '&.MuiChip-colorDefault': { borderColor: tokens.border, color: tokens.text },
        },
      },
    },
    MuiOutlinedInput: {
      styleOverrides: {
        root: {
          borderRadius: tokens.radius,
          backgroundColor: tokens.white,
          '& .MuiOutlinedInput-notchedOutline': { borderColor: tokens.borderStrong },
          '&:hover .MuiOutlinedInput-notchedOutline': { borderColor: tokens.black },
          '&.Mui-focused .MuiOutlinedInput-notchedOutline': {
            borderColor: tokens.accent,
            borderWidth: 2,
          },
          '&.Mui-error .MuiOutlinedInput-notchedOutline': { borderColor: tokens.danger },
        },
      },
    },
    MuiInputLabel: {
      styleOverrides: {
        root: { color: tokens.textMuted, '&.Mui-focused': { color: tokens.accentText } },
      },
    },
    MuiFormHelperText: {
      styleOverrides: { root: { marginLeft: 0 } },
    },
    MuiTableContainer: {
      styleOverrides: { root: { borderRadius: tokens.radius } },
    },
    MuiTableCell: {
      styleOverrides: {
        root: { borderBottom: `1px solid ${tokens.border}`, padding: '14px 16px' },
        head: {
          fontSize: '0.75rem',
          fontWeight: 600,
          color: tokens.textMuted,
          textTransform: 'uppercase',
          letterSpacing: '0.06em',
          whiteSpace: 'nowrap',
        },
      },
    },
    MuiTableRow: {
      styleOverrides: {
        root: { '&:last-child td': { borderBottom: 0 } },
        hover: { '&:hover': { backgroundColor: '#fafafa' } },
      },
    },
    MuiTabs: {
      styleOverrides: {
        root: { minHeight: 44, borderBottom: `1px solid ${tokens.border}` },
        indicator: { height: 2, backgroundColor: tokens.accent },
      },
    },
    MuiTab: {
      styleOverrides: {
        root: {
          minHeight: 44,
          minWidth: 0,
          padding: '10px 16px',
          textTransform: 'none',
          fontWeight: 600,
          fontSize: '0.9375rem',
          color: tokens.textMuted,
          '&.Mui-selected': { color: tokens.black },
          '&:hover': { color: tokens.black },
        },
      },
    },
    // Selection controls use the accent, so checked state reads the same on every page.
    MuiCheckbox: {
      defaultProps: { color: 'info' },
    },
    MuiRadio: {
      defaultProps: { color: 'info' },
    },
    MuiSwitch: {
      defaultProps: { color: 'info' },
    },
    MuiStepIcon: {
      styleOverrides: {
        root: {
          '&.Mui-active': { color: tokens.accent },
          '&.Mui-completed': { color: tokens.accent },
        },
      },
    },
    MuiMenu: {
      styleOverrides: {
        paper: {
          marginTop: 6,
          minWidth: 200,
          border: `1px solid ${tokens.border}`,
          borderRadius: tokens.radius,
        },
        list: { padding: 6 },
      },
    },
    MuiPopover: {
      styleOverrides: {
        paper: { border: `1px solid ${tokens.border}` },
      },
    },
    MuiMenuItem: {
      styleOverrides: {
        root: {
          borderRadius: 6,
          minHeight: 40,
          fontSize: '0.9375rem',
          '&:hover': { backgroundColor: tokens.surfaceMuted },
          '&.Mui-selected': { backgroundColor: tokens.surfaceHover, fontWeight: 600 },
          '&.Mui-selected:hover': { backgroundColor: tokens.surfaceHover },
        },
      },
    },
    MuiDialog: {
      styleOverrides: {
        paper: { borderRadius: 12, border: `1px solid ${tokens.border}` },
      },
    },
    MuiDialogTitle: {
      styleOverrides: { root: { fontWeight: 700, letterSpacing: '-0.015em' } },
    },
    MuiDrawer: {
      styleOverrides: {
        paper: { borderColor: tokens.border },
      },
    },
    MuiAlert: {
      styleOverrides: {
        root: { borderRadius: tokens.radius, alignItems: 'center' },
      },
    },
    MuiDivider: {
      styleOverrides: { root: { borderColor: tokens.border } },
    },
    MuiAvatar: {
      styleOverrides: {
        colorDefault: { backgroundColor: tokens.black, color: tokens.white, fontWeight: 600 },
      },
    },
    MuiTooltip: {
      styleOverrides: {
        tooltip: {
          backgroundColor: tokens.black,
          fontSize: '0.75rem',
          fontWeight: 500,
          borderRadius: 6,
          padding: '6px 10px',
        },
        arrow: { color: tokens.black },
      },
    },
    MuiLink: {
      defaultProps: { underline: 'hover', color: 'inherit' },
      styleOverrides: { root: { fontWeight: 500 } },
    },
    MuiCircularProgress: {
      defaultProps: { color: 'inherit' },
    },
    MuiContainer: {
      styleOverrides: {
        root: {
          paddingLeft: 16,
          paddingRight: 16,
          '@media (min-width: 600px)': { paddingLeft: 24, paddingRight: 24 },
        },
      },
    },
  },
})

theme = responsiveFontSizes(theme, { factor: 2.2 })

export default theme
