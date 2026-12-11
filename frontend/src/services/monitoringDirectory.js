export const initialMonitoringDirectory = Object.freeze({ items: [], loading: true, error: '' })

export function sortMonitoringDevices(items, order = 'date-newest') {
  const direction = order === 'date-oldest' || order === 'name-az' ? 1 : -1
  return [...items].sort((left, right) => {
    if (order === 'name-az' || order === 'name-za') {
      const byName = (left.display_name || left.pc_code || '').localeCompare(right.display_name || right.pc_code || '', undefined, { sensitivity: 'base' })
      return (order === 'name-za' ? -byName : byName) || String(left.pc_code).localeCompare(String(right.pc_code), undefined, { sensitivity: 'base' })
    }
    const leftDate = Date.parse(left.created_at || '') || 0
    const rightDate = Date.parse(right.created_at || '') || 0
    return (leftDate - rightDate) * direction || Number(left.computer_id) - Number(right.computer_id)
  })
}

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
