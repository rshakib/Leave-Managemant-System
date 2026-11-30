// Global error popup event bus so Axios interceptors and UI components can
// surface blocking "OK" error dialogs anywhere in the app without circular imports.

const listeners = new Set()

let lastShownKey = ''
let lastShownAt = 0

export function subscribeErrorPopup(listener) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export function showErrorPopup(input, options = {}) {
  const payload =
    typeof input === 'string'
      ? {
          title: options.title || 'Something Went Wrong',
          message: input,
          status: options.status ?? null,
        }
      : {
          title: input?.title || 'Something Went Wrong',
          message: input?.message || 'An unexpected error occurred.',
          status: input?.status ?? null,
        }

  if (!payload.message) return

  // Deduplicate identical consecutive errors within 500ms (e.g. parallel mount fetches
  // or interceptor + catch handler firing for the same failure).
  const now = Date.now()
  const key = `${payload.title}::${payload.message}`
  if (key === lastShownKey && now - lastShownAt < 500) {
    return
  }
  lastShownKey = key
  lastShownAt = now

  for (const listener of listeners) {
    listener(payload)
  }
}

export function titleForHttpStatus(status) {
  if (!status) return 'Connection Error'
  if (status === 400 || status === 422) return 'Invalid Request'
  if (status === 401) return 'Authentication Failed'
  if (status === 403) return 'Access Denied'
  if (status === 404) return 'Not Found'
  if (status === 409) return 'Conflict Detected'
  if (status === 429) return 'Too Many Requests'
  if (status >= 500) return 'Server Error'
  return 'Request Failed'
}
