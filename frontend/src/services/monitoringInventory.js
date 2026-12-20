export const processKey = value => String(value || '').toLowerCase().replace(/\.exe$/, '').trim()

export function installedNotRunning(software, activity, activityState, allowLegacyMatching = true) {
  const running = new Set(activity.map(item => processKey(item.name)))
  return software.filter(item => {
    if (item.source !== 'installed' || !item.process_key) return false
    if (item.running_state) return item.running_state === 'not_running'
    return allowLegacyMatching && activityState === 'available' && !running.has(processKey(item.process_key))
  })
}
