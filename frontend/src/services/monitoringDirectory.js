export const initialMonitoringDirectory = Object.freeze({ items: [], loading: true, error: '' })

export function monitoringDirectoryReducer(state, action) {
  switch (action.type) {
    case 'refresh_started':
      return { ...state, loading: state.items.length === 0, error: '' }
    case 'refresh_succeeded':
      return { items: action.items, loading: false, error: '' }
    case 'refresh_failed':
      return { ...state, loading: false, error: action.message }
    default:
      return state
  }
}
