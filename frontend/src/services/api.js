const API_BASE_URL = import.meta.env?.VITE_API_BASE_URL || ''
let cloudCsrf = null
let cloudMode = import.meta.env?.VITE_CLOUD_MODE === 'true'
export const isCloudMode = () => cloudMode


export async function requestJson(path, { method = 'GET', body, actorId, accessToken, studentAccess, signal } = {}) {
  if (cloudMode && API_BASE_URL && typeof window !== 'undefined' &&
      new URL(API_BASE_URL, window.location.href).origin !== window.location.origin) {
    throw new Error('Cloud Mode requires a same-origin API.')
  }
  const headers = { Accept: 'application/json' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (actorId && !cloudMode) headers['X-Demo-Actor-Id'] = String(actorId)
  if (studentAccess) headers['X-LabNexus-Student-Access'] = studentAccess
  if (cloudCsrf && !['GET', 'HEAD', 'OPTIONS'].includes(method.toUpperCase())) headers['X-CSRF-Token'] = cloudCsrf
  if (accessToken && !cloudMode) headers.Authorization = `Bearer ${accessToken}`

  let response
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
      credentials: 'same-origin',
    })
  } catch (error) {
    throw new Error(error instanceof Error ? error.message : 'Network request failed.')
  }

  let payload
  try {
    payload = await response.json()
  } catch {
    throw new Error('The backend did not return valid JSON.')
  }

  if (!response.ok) {
    if (response.status === 401 && !studentAccess) cloudCsrf = null
    if (response.status === 401 && !studentAccess && !path.startsWith('/api/staff/session') && (!path.startsWith('/api/monitoring/') || payload?.error?.message === 'Staff sign-in required.') && typeof window !== 'undefined') {
      window.dispatchEvent(new Event('labnexus:staff-expired'))
    }
    const message = payload?.error?.message || payload?.detail?.message || payload?.detail || `The API returned HTTP ${response.status}.`
    const error = new Error(String(message))
    error.status = response.status
    error.payload = payload
    throw error
  }
  if (payload?.runtime_mode === 'cloud') {
    cloudMode = true
    if (path.startsWith('/api/staff/session') && payload.csrf_token) cloudCsrf = payload.csrf_token
  }
  if (path.startsWith('/api/staff/session') && method === 'DELETE') cloudCsrf = null
  return payload
}

export async function getHealth() {
  try {
    const payload = await requestJson('/api/health')
    if (payload?.status === 'healthy' && payload?.database === 'connected') {
      return {
        state: 'connected',
        label: 'Backend connected',
        detail: `Database connected · API ${payload.version ?? 'version unavailable'}`,
        ...(payload.runtime_mode === 'cloud' ? { runtimeMode: 'cloud', cloudAgentEnabled: payload.cloud_agent_enabled === true } : {}),
      }
    }
    if (payload?.database === 'unavailable' || payload?.status === 'degraded') {
      return { state: 'database-unavailable', label: 'Database unavailable', detail: 'The API is responding, but its database check failed.' }
    }
    return { state: 'unexpected', label: 'Unexpected backend response', detail: 'The API returned an unrecognized health status.' }
  } catch (error) {
    if (error.message === 'The backend did not return valid JSON.') {
      return { state: 'unexpected', label: 'Unexpected backend response', detail: error.message }
    }
    if (error.payload?.database === 'unavailable' || error.payload?.status === 'degraded') {
      return { state: 'database-unavailable', label: 'Database unavailable', detail: 'The API is responding, but its database check failed.' }
    }
    if (error.status) {
      return { state: 'unexpected', label: 'Unexpected backend response', detail: `The API returned HTTP ${error.status} with an unrecognized health status.` }
    }
    return {
      state: 'unavailable',
      label: 'Backend unavailable',
      detail: error instanceof Error ? error.message : 'Network request failed.',
    }
  }
}

export const getVoiceStatus = () => requestJson('/api/voice/status')
export const interpretVoiceText = (payload) => requestJson('/api/voice/interpret', { method: 'POST', body: payload })
export const searchSolutions = (payload) => requestJson('/api/solutions/search', { method: 'POST', body: payload })
export const createVoiceFault = (actorId, payload) => requestJson('/api/faults', { method: 'POST', actorId, body: payload })
export const createVoiceRepair = (actorId, payload) => requestJson('/api/repairs', { method: 'POST', actorId, body: payload })
export const verifyVoiceRepair = (actorId, repairId, payload) => requestJson(`/api/repairs/${repairId}/verify`, { method: 'POST', actorId, body: payload })
export const getRegisteredMonitoringDevices = ({ signal, computerId } = {}) => requestJson(
  `/api/monitoring/devices${computerId == null ? '' : `?computer_id=${encodeURIComponent(computerId)}`}`, { signal })
export const getMonitoringLabs = ({ signal } = {}) => requestJson('/api/monitoring/labs', { signal })
export const getEligibleMonitoringComputers = ({ signal } = {}) => requestJson('/api/monitoring/eligible-computers', { signal })
async function requestMonitoringPackage(path, body) {
  if (cloudMode && API_BASE_URL && typeof window !== 'undefined' &&
      new URL(API_BASE_URL, window.location.href).origin !== window.location.origin) {
    throw new Error('Cloud Mode requires a same-origin API.')
  }
  const headers = { Accept: 'application/zip', 'Content-Type': 'application/json' }
  if (cloudMode && cloudCsrf) headers['X-CSRF-Token'] = cloudCsrf
  let response
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method: 'POST',
      headers,
      ...(cloudMode ? { redirect: 'error', cache: 'no-store' } : {}),
      credentials: 'same-origin',
      body: JSON.stringify(body),
    })
  } catch (error) {
    throw new Error(error instanceof Error ? error.message : 'Could not connect to the local monitoring service.')
  }
  if (!response.ok) {
    let payload = {}
    try { payload = await response.json() } catch { /* retain safe generic response */ }
    const failure = new Error(String(payload?.detail?.message || payload?.error?.message || payload?.detail || `The API returned HTTP ${response.status}.`))
    failure.status = response.status
    if (cloudMode && response.status === 401) {
      cloudCsrf = null
      if (typeof window !== 'undefined') window.dispatchEvent(new Event('labnexus:staff-expired'))
    }
    throw failure
  }
  return { blob: await response.blob(), computerId: response.headers.get('X-LabNexus-Computer-Id'), serverUrl: response.headers.get('X-LabNexus-Server-URL') }
}
export const provisionMonitoringDevice = (payload) => requestMonitoringPackage('/api/monitoring/devices', payload)
export const downloadMonitoringSetup = (computerId, confirm = true) => requestMonitoringPackage(`/api/monitoring/devices/${computerId}/setup`, { confirm })
export const rotateMonitoringDevice = (computerId) => requestMonitoringPackage(`/api/monitoring/devices/${computerId}/rotate`, { confirm: true })
export const revokeMonitoringDevice = (computerId) => requestJson(`/api/monitoring/devices/${computerId}/revoke`, { method: 'POST', body: { confirm: true } })
export const deleteMonitoringDevice = (computerId) => requestJson(`/api/monitoring/devices/${computerId}`, { method: 'DELETE', body: { confirm: true } })
export const updateMonitoringDevice = (computerId, body) => requestJson(`/api/monitoring/devices/${computerId}`, { method: 'PATCH', body })
export const createMonitoringSession = (operatorToken, { signal } = {}) => requestJson('/api/monitoring/session', { method: 'POST', body: { operator_token: operatorToken }, signal })
export const getMonitoringSession = ({ signal } = {}) => requestJson('/api/monitoring/session', { signal })
export const deleteMonitoringSession = () => requestJson('/api/monitoring/session', { method: 'DELETE' })
export const getMonitoringStatus = (accessToken, computerId, { signal } = {}) => {
  const query = computerId === undefined || computerId === null ? '' : `?computer_id=${encodeURIComponent(computerId)}`
  return requestJson(`/api/monitoring/status${query}`, { accessToken, signal })
}
export const checkExamReadiness = (payload) => requestJson('/api/exam-readiness/check', { method: 'POST', body: payload })
export const getAnalytics = (params = {}) => {
  const query = new URLSearchParams(Object.entries(params).filter(([, value]) => value !== undefined && value !== null && value !== ''))
  return requestJson(`/api/analytics${query.size ? `?${query}` : ''}`)
}
export const getComputerQrCode = (computerId) => requestJson(`/api/computers/${computerId}/qr-code`)
