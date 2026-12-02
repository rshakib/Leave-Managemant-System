// Global popup notification bus so Axios interceptors and UI components can
// surface blocking "OK" dialogs (error, success, warning, info) anywhere in the app.

const listeners = new Set()

let lastShownKey = ''
let lastShownAt = 0

function emitPopup(payload) {
  if (!payload.message) return

  const now = Date.now()
  const key = `${payload.variant}::${payload.title}::${payload.message}`
  if (key === lastShownKey && now - lastShownAt < 500) {
    return
  }
  lastShownKey = key
  lastShownAt = now

  for (const listener of listeners) {
    listener(payload)
  }
}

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
          variant: 'error',
          title: options.title || 'Something Went Wrong',
          message: input,
          status: options.status ?? null,
        }
      : {
          variant: input?.variant || 'error',
          title: input?.title || 'Something Went Wrong',
          message: input?.message || 'An unexpected error occurred.',
          status: input?.status ?? null,
        }

  emitPopup(payload)
}

export function showNoticePopup(message, options = {}) {
  if (!message) return
  const variant = options.variant || 'success'
  const defaultTitle =
    variant === 'warning'
      ? 'Notice'
      : variant === 'info'
        ? 'Information'
        : 'Success'
  emitPopup({
    variant,
    title: options.title || defaultTitle,
    message,
    status: null,
  })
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
