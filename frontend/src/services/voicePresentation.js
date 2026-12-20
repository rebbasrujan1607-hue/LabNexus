const MUTATING_VOICE_INTENTS = new Set(['REPORT_FAULT', 'LOG_REPAIR'])

export function isVoiceMutationIntent(result, intent) {
  return (!result?.guidance || result.guidance.record_action_requested === true)
    && result?.response_kind === 'action'
    && MUTATING_VOICE_INTENTS.has(intent)
    && result.intents?.includes(intent) === true
}

export function shouldShowVoiceInformationalResponse(result) {
  return ['greeting', 'help', 'unsupported', 'unsafe_action'].includes(result?.response_kind)
}

export function shouldShowComputerClarification(result) {
  return result?.response_kind === 'clarification'
    && result.intents?.some((intent) => ['REPORT_FAULT', 'LOG_REPAIR', 'CHECK_PC_STATUS'].includes(intent))
    && !result.requested_computer_code
    && result.computer_candidates?.length === 0
}

export function hasReadOnlyGuidance(result) {
  return Boolean(result?.guidance && !result.guidance.record_action_requested)
}

export function formatGuidanceObservation(observation) {
  const value = observation.measured_value == null ? '' : ` · ${observation.measured_value}`
  return `${observation.check_name.replaceAll('_', ' ')} · ${observation.result} · ${observation.freshness} · ${observation.checked_at}${value}`
}

const CHECK_LABELS = {
  mysql_installed: 'MySQL Installation', mysql_service_running: 'MySQL Service',
  mysql_connection: 'MySQL Connection', mysql_query_execution: 'MySQL Query Execution',
  java_installed: 'Java Installation', java_compiler_available: 'Java Compiler',
  java_program_execution: 'Java Program Execution', python_installed: 'Python Installation',
  python_program_execution: 'Python Program Execution', jupyter_installed: 'Jupyter Installation',
  numpy_installed: 'NumPy Installation', pandas_installed: 'Pandas Installation',
  sklearn_installed: 'Scikit-learn Installation', nodejs_installed: 'Node.js Installation',
  network_connected: 'Network Connectivity', cpu_usage: 'CPU Usage', ram_usage: 'RAM Usage',
  disk_space: 'Storage Usage', browser_available: 'Browser Availability',
}

export function guidanceCheckLabel(name) {
  return CHECK_LABELS[name] || String(name || 'Check').replaceAll('_', ' ').replace(/\b\w/g, (c) => c.toUpperCase())
}

export function formatGuidanceTime(value, timeZone) {
  if (!value) return 'Not available'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return 'Not available'
  const parts = new Intl.DateTimeFormat('en-GB', {
    day: '2-digit', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit',
    hour12: true, timeZoneName: 'short', ...(timeZone ? { timeZone } : {}),
  }).formatToParts(date)
  const part = (type) => parts.find((p) => p.type === type)?.value || ''
  return `${part('day')} ${part('month')} ${part('year')}, ${part('hour')}:${part('minute')} ${part('dayPeriod').toUpperCase()} ${part('timeZoneName')}`
}
