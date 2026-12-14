const API_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'

export function apiUrl(path) {
  return new URL(path, API_URL).toString()
}

export class ApiError extends Error {
  constructor(message, status) {
    super(message)
    this.status = status
  }
}

// FastAPI validation errors (422) return a list of {loc, msg}; turn them into readable text.
function errorDetail(detail) {
  if (typeof detail === 'string' && detail) return detail
  if (Array.isArray(detail) && detail.length > 0) {
    return detail
      .map((item) => (typeof item === 'string' ? item : item?.msg))
      // Pydantic prefixes messages raised by custom validators with "Value error, ".
      .map((message) => (typeof message === 'string' ? message.replace(/^Value error, /, '') : message))
      .filter(Boolean)
      .join(' ') || 'The request could not be completed.'
  }
  return 'The request could not be completed.'
}

export async function request(path, options = {}) {
  const isFormData = options.body instanceof FormData
  const response = await fetch(`${API_URL}${path}`, {
    ...options,
    credentials: 'include',
    headers: {
      ...(!isFormData && { 'Content-Type': 'application/json' }),
      ...options.headers,
    },
  })
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    throw new ApiError(errorDetail(data.detail), response.status)
  }
  return data
}

export function adminRequest(path, adminKey, options = {}) {
  return request(path, {
    ...options,
    headers: {
      ...options.headers,
      ...(adminKey ? { 'X-Admin-Key': adminKey } : {}),
    },
  })
}
