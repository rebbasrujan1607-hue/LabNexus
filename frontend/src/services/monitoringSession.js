export const initialMonitoringSession = Object.freeze({
  token: '',
  computer: null,
  authenticated: false,
  sessionChecked: false,
  loading: false,
  error: '',
})

const AUTH_FAILURES = new Set([401, 403, 503])

export function monitoringSessionReducer(state, action) {
  switch (action.type) {
    case 'token_changed':
      return { ...state, token: action.token }
    case 'session_check_started':
      return { ...state, sessionChecked: false, loading: true, error: '' }
    case 'session_checked':
      return { ...state, authenticated: action.authenticated, sessionChecked: true, loading: false, error: '' }
    case 'details_loading':
      return { ...state, loading: true, error: '' }
    case 'session_check_failed':
      return { ...state, authenticated: false, sessionChecked: true, loading: false, computer: null, error: action.message }
    case 'configure_started':
      return { ...state, loading: true, error: '' }
    case 'session_authenticated':
      return { ...state, token: '', authenticated: true, sessionChecked: true, loading: true, error: '' }
    case 'configure_succeeded':
      return { ...state, token: '', computer: action.computer, authenticated: true, sessionChecked: true, loading: false, error: '' }
    case 'configure_failed':
      return { ...state, computer: null, loading: false, error: action.message }
    case 'refresh_succeeded':
      if (state.authenticated && state.sessionChecked && !state.loading && !state.error && !state.token && JSON.stringify(state.computer) === JSON.stringify(action.computer)) return state
      return { ...state, computer: action.computer, authenticated: true, sessionChecked: true, loading: false, error: '' }
    case 'refresh_failed':
      if (action.clear) return { ...state, computer: null, loading: false, error: action.message }
      if (AUTH_FAILURES.has(action.status)) {
        return { ...state, token: '', computer: null, authenticated: false, sessionChecked: true, loading: false, error: `${action.message} Authenticate again to reopen diagnostics.` }
      }
      return { ...state, loading: false, error: `${action.message} Previously loaded readings are retained as last retrieved.` }
    case 'device_changed':
      return { ...state, token: '', computer: null, loading: false, error: '' }
    case 'session_closed':
    case 'session_expired':
      return { ...initialMonitoringSession, sessionChecked: true }
    default:
      return state
  }
}
