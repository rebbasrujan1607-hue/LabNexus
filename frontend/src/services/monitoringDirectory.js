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
    case 'refresh_succeeded': {
      const existing = new Map(state.items.map(item => [item.computer_id, item]))
      const items = action.items.map(item => {
        const prior = existing.get(item.computer_id)
        return prior && JSON.stringify(prior) === JSON.stringify(item) ? prior : item
      })
      if (!state.loading && !state.error && items.length === state.items.length && items.every((item, index) => item === state.items[index])) return state
      return { items, loading: false, error: '' }
    }
    case 'refresh_failed':
      return { ...state, ...(action.clear ? { items: [] } : {}), loading: false, error: action.message }
    default:
      return state
  }
}


// Pause cloud polling while the tab is hidden. Refresh immediately on return;
// an in-flight request is never overlapped by the next quiet poll.
export function pollVisible(callback, interval, doc = document, clock = window) {
  let running = false
  let stopped = false
  const tick = async () => {
    if (stopped || doc.hidden || running) return
    running = true
    try { await callback() } finally { running = false }
  }
  const timer = clock.setInterval(tick, interval)
  doc.addEventListener('visibilitychange', tick)
  return () => {
    stopped = true
    clock.clearInterval(timer)
    doc.removeEventListener('visibilitychange', tick)
  }
}
