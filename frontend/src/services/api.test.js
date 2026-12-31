import test from 'node:test'
import assert from 'node:assert/strict'
import { checkExamReadiness, createMonitoringSession, createVoiceFault, createVoiceRepair, deleteMonitoringDevice, deleteMonitoringSession, downloadMonitoringSetup, getAnalytics, getComputerQrCode, getEligibleMonitoringComputers, getHealth, getMonitoringLabs, getMonitoringSession, getMonitoringStatus, getRegisteredMonitoringDevices, getVoiceStatus, interpretVoiceText, provisionMonitoringDevice, requestJson, revokeMonitoringDevice, searchSolutions, updateMonitoringDevice, verifyVoiceRepair } from './api.js'

function mockFetch(t, implementation) {
  const originalFetch = globalThis.fetch
  globalThis.fetch = implementation
  t.after(() => { globalThis.fetch = originalFetch })
}

test('requestJson sends JSON and the selected demo actor header', async (t) => {
  mockFetch(t, async (_url, options) => {
    assert.equal(options.method, 'POST')
    assert.equal(options.headers['Content-Type'], 'application/json')
    assert.equal(options.headers['X-Demo-Actor-Id'], '7')
    assert.deepEqual(JSON.parse(options.body), { title: 'Reported symptom' })
    return new Response(JSON.stringify({ id: 3 }), { status: 201, headers: { 'Content-Type': 'application/json' } })
  })
  assert.deepEqual(await requestJson('/api/faults', { method: 'POST', actorId: 7, body: { title: 'Reported symptom' } }), { id: 3 })
})

test('requestJson exposes the API error message without leaking response internals', async (t) => {
  mockFetch(t, async () => new Response(JSON.stringify({ error: { code: 'forbidden', message: 'Choose an authorized demo actor.' } }), { status: 403 }))
  await assert.rejects(requestJson('/api/faults'), /Choose an authorized demo actor/)
})

test('requestJson reports malformed backend responses', async (t) => {
  mockFetch(t, async () => new Response('not json', { status: 502 }))
  await assert.rejects(requestJson('/api/dashboard'), /did not return valid JSON/)
})

test('getHealth distinguishes healthy API and database failure states', async (t) => {
  mockFetch(t, async () => new Response(JSON.stringify({ status: 'healthy', application: 'LabNexus', version: '0.1.0', database: 'connected' }), { status: 200 }))
  assert.equal((await getHealth()).state, 'connected')

  mockFetch(t, async () => new Response(JSON.stringify({ status: 'degraded', database: 'unavailable' }), { status: 503 }))
  assert.equal((await getHealth()).state, 'database-unavailable')
})

test('voice status and interpretation use the backend and preserve input source', async (t) => {
  mockFetch(t, async (url, options) => {
    assert.equal(url, '/api/voice/status')
    assert.equal(options.method, 'GET')
    return new Response(JSON.stringify({ provider: 'local_rules', configured: false, wispr_flow: 'external_dictation_only' }), { status: 200 })
  })
  assert.equal((await getVoiceStatus()).wispr_flow, 'external_dictation_only')

  const payload = { text: 'PC-23 status enti?', input_method: 'wispr_flow_dictation' }
  mockFetch(t, async (url, options) => {
    assert.equal(url, '/api/voice/interpret')
    assert.equal(options.method, 'POST')
    assert.equal(options.headers['X-Demo-Actor-Id'], undefined)
    assert.deepEqual(JSON.parse(options.body), payload)
    return new Response(JSON.stringify({ source: 'local_rules', intents: ['CHECK_PC_STATUS'] }), { status: 200 })
  })
  assert.equal((await interpretVoiceText(payload)).source, 'local_rules')
})

test('voice mutation wrappers preserve demo actor and distinct verification confirmation', async (t) => {
  const expected = [
    ['/api/faults', { title: 'MySQL reported issue' }],
    ['/api/repairs', { fault_id: 4, repair_description: 'Restarted service' }],
    ['/api/repairs/11/verify', { outcome: 'verified', verification_details: 'Connection worked', confirmed: true }],
  ]
  mockFetch(t, async (url, options) => {
    const [expectedUrl, body] = expected.shift()
    assert.equal(url, expectedUrl)
    assert.equal(options.method, 'POST')
    assert.equal(options.headers['X-Demo-Actor-Id'], '7')
    assert.deepEqual(JSON.parse(options.body), body)
    return new Response(JSON.stringify({ id: 11, verification_status: 'verified' }), { status: 201 })
  })
  await createVoiceFault(7, { title: 'MySQL reported issue' })
  await createVoiceRepair(7, { fault_id: 4, repair_description: 'Restarted service' })
  await verifyVoiceRepair(7, 11, { outcome: 'verified', verification_details: 'Connection worked', confirmed: true })
  assert.equal(expected.length, 0)
})

test('solution search uses the read-only retrieval endpoint without a demo actor header', async (t) => {
  const payload = { query: 'MySQL service not starting', application: 'MySQL', computer_id: 23, limit: 5 }
  mockFetch(t, async (url, options) => {
    assert.equal(url, '/api/solutions/search')
    assert.equal(options.method, 'POST')
    assert.equal(options.headers['X-Demo-Actor-Id'], undefined)
    assert.deepEqual(JSON.parse(options.body), payload)
    return new Response(JSON.stringify({ items: [], total: 0, limit: 5, demo_data: true }), { status: 200 })
  })
  assert.equal((await searchSolutions(payload)).demo_data, true)
})

test('monitoring status uses only the in-memory operator bearer credential', async (t) => {
  mockFetch(t, async (url, options) => {
    assert.equal(url, '/api/monitoring/status')
    assert.equal(options.method, 'GET')
    assert.equal(options.headers.Authorization, 'Bearer operator-test-token')
    assert.equal(options.headers['X-Demo-Actor-Id'], undefined)
    return new Response(JSON.stringify({ items: [], total: 0, generated_at: '2026-11-30T00:00:00Z' }), { status: 200 })
  })
  assert.equal((await getMonitoringStatus('operator-test-token')).total, 0)
})

test('monitoring browser sessions use same-origin cookies without exposing session values to JavaScript', async (t) => {
  const expected = [
    ['/api/monitoring/session', 'POST', { operator_token: 'one-time-operator-token' }],
    ['/api/monitoring/session', 'GET', undefined],
    ['/api/monitoring/session', 'DELETE', undefined],
  ]
  mockFetch(t, async (url, options) => {
    const [expectedUrl, method, body] = expected.shift()
    assert.equal(url, expectedUrl)
    assert.equal(options.method, method)
    assert.equal(options.credentials, 'same-origin')
    assert.equal(options.headers.Authorization, undefined)
    if (body) assert.deepEqual(JSON.parse(options.body), body)
    else assert.equal(options.body, undefined)
    return new Response(JSON.stringify({ authenticated: method !== 'DELETE', expires_at: method === 'POST' ? '2026-12-08T00:00:00Z' : null }), { status: 200 })
  })
  assert.equal((await createMonitoringSession('one-time-operator-token')).authenticated, true)
  assert.equal((await getMonitoringSession()).authenticated, true)
  assert.equal((await deleteMonitoringSession()).authenticated, false)
  assert.equal(expected.length, 0)
})

test('persistent-session diagnostic request carries no bearer token and includes the selected device id', async (t) => {
  mockFetch(t, async (url, options) => {
    assert.equal(url, '/api/monitoring/status?computer_id=44')
    assert.equal(options.headers.Authorization, undefined)
    assert.equal(options.credentials, 'same-origin')
    return new Response(JSON.stringify({ items: [{ computer_id: 44 }], total: 1 }), { status: 200 })
  })
  assert.equal((await getMonitoringStatus(undefined, 44)).items[0].computer_id, 44)
})

test('registered monitoring directory uses its minimal unauthenticated local endpoint', async (t) => {
  mockFetch(t, async (url, options) => {
    assert.equal(url, '/api/monitoring/devices')
    assert.equal(options.method, 'GET')
    assert.equal(options.headers.Authorization, undefined)
    return new Response(JSON.stringify({ items: [{ computer_id: 4, pc_code: 'DEV-MAC-01', connection_status: 'offline' }], total: 1 }), { status: 200 })
  })
  assert.equal((await getRegisteredMonitoringDevices()).items[0].pc_code, 'DEV-MAC-01')
})

test('device management reads real registration choices with same-origin cookies', async (t) => {
  const expected = ['/api/monitoring/labs', '/api/monitoring/eligible-computers']
  mockFetch(t, async (url, options) => {
    assert.equal(url, expected.shift())
    assert.equal(options.method, 'GET')
    assert.equal(options.credentials, 'same-origin')
    assert.equal(options.headers.Authorization, undefined)
    return new Response(JSON.stringify({ items: [] }), { status: 200 })
  })
  await getMonitoringLabs()
  await getEligibleMonitoringComputers()
  assert.equal(expected.length, 0)
})

test('registration and setup use same-origin session cookies and return an opaque archive', async (t) => {
  const payload = { lab_id: 8, pc_code: 'PILOT-02', display_name: 'Pilot two', operating_system: 'macOS' }
  mockFetch(t, async (url, options) => {
    assert.equal(url, '/api/monitoring/devices')
    assert.equal(options.method, 'POST')
    assert.equal(options.credentials, 'same-origin')
    assert.equal(options.headers.Accept, 'application/zip')
    assert.equal(options.headers.Authorization, undefined)
    assert.deepEqual(JSON.parse(options.body), payload)
    return new Response(new Blob(['private-setup-archive']), { status: 201, headers: { 'X-LabNexus-Computer-Id': '71', 'X-LabNexus-Server-URL': 'https://192.168.1.20:8000' } })
  })
  const result = await provisionMonitoringDevice(payload)
  assert.equal(result.computerId, '71')
  assert.equal(result.serverUrl, 'https://192.168.1.20:8000')
  assert.equal(await result.blob.text(), 'private-setup-archive')
})

test('device revocation is an explicit same-origin confirmation request', async (t) => {
  mockFetch(t, async (url, options) => {
    assert.equal(url, '/api/monitoring/devices/71/revoke')
    assert.equal(options.method, 'POST')
    assert.equal(options.credentials, 'same-origin')
    assert.deepEqual(JSON.parse(options.body), { confirm: true })
    return new Response(JSON.stringify({ credential_status: 'deactivated' }), { status: 200 })
  })
  assert.equal((await revokeMonitoringDevice(71)).credential_status, 'deactivated')
})

test('device deletion uses the authenticated same-origin DELETE endpoint', async (t) => {
  mockFetch(t, async (url, options) => {
    assert.equal(url, '/api/monitoring/devices/71')
    assert.equal(options.method, 'DELETE')
    assert.equal(options.credentials, 'same-origin')
    assert.equal(options.headers.Authorization, undefined)
    assert.deepEqual(JSON.parse(options.body), { confirm: true })
    return new Response(JSON.stringify({ computer_id: 71, deleted: true }), { status: 200 })
  })
  assert.deepEqual(await deleteMonitoringDevice(71), { computer_id: 71, deleted: true })
})

test('replacement setup and metadata edits use protected same-origin endpoints', async (t) => {
  const expected = [
    ['/api/monitoring/devices/71/setup', 'POST', { confirm: true }],
    ['/api/monitoring/devices/71', 'PATCH', { display_name: 'Bench 2', operating_system: 'macOS 15', description: 'Room 2' }],
  ]
  mockFetch(t, async (url, options) => {
    const [expectedUrl, method, body] = expected.shift()
    assert.equal(url, expectedUrl)
    assert.equal(options.method, method)
    assert.equal(options.credentials, 'same-origin')
    assert.deepEqual(JSON.parse(options.body), body)
    return method === 'POST'
      ? new Response(new Blob(['replacement-package']), { status: 200 })
      : new Response(JSON.stringify({ computer_id: 71, display_name: 'Bench 2' }), { status: 200 })
  })
  const setup = await downloadMonitoringSetup(71, true)
  assert.equal(await setup.blob.text(), 'replacement-package')
  assert.equal((await updateMonitoringDevice(71, { display_name: 'Bench 2', operating_system: 'macOS 15', description: 'Room 2' })).display_name, 'Bench 2')
  assert.equal(expected.length, 0)
})

test('device-specific monitoring request sends the selected internal id and in-memory operator token', async (t) => {
  const controller = new AbortController()
  mockFetch(t, async (url, options) => {
    assert.equal(url, '/api/monitoring/status?computer_id=44')
    assert.equal(options.headers.Authorization, 'Bearer operator-session-token')
    assert.equal(options.signal, controller.signal)
    return new Response(JSON.stringify({ items: [{ computer_id: 44, diagnostics: [] }], total: 1 }), { status: 200 })
  })
  const response = await getMonitoringStatus('operator-session-token', 44, { signal: controller.signal })
  assert.equal(response.items[0].computer_id, 44)
})

test('readiness wrapper posts only the selected profile and lab', async (t) => {
  const payload = { profile_id: 1, lab_id: 2 }
  mockFetch(t, async (url, options) => {
    assert.equal(url, '/api/exam-readiness/check')
    assert.equal(options.method, 'POST')
    assert.deepEqual(JSON.parse(options.body), payload)
    return new Response(JSON.stringify({ summary: { readiness_percentage: 25 }, is_demo: true }), { status: 200 })
  })
  assert.equal((await checkExamReadiness(payload)).summary.readiness_percentage, 25)
})

test('analytics wrapper serializes the selected period and laboratory filters', async (t) => {
  mockFetch(t, async (url) => {
    assert.equal(url, '/api/analytics?lab_id=3&period=7d')
    return new Response(JSON.stringify({ data_scope: 'demo', faults: { total_reported_in_period: 4 } }), { status: 200 })
  })
  assert.equal((await getAnalytics({ lab_id: 3, period: '7d', unused: '' })).faults.total_reported_in_period, 4)
})

test('computer QR wrapper requests the QR for the selected registered id', async (t) => {
  mockFetch(t, async (url) => {
    assert.equal(url, '/api/computers/23/qr-code')
    return new Response(JSON.stringify({ computer_id: 23, destination_url: 'http://localhost:5173/computers/23' }), { status: 200 })
  })
  assert.equal((await getComputerQrCode(23)).computer_id, 23)
})

test('cloud staff session keeps CSRF in memory, omits demo actors and clears it on logout', async (t) => {
  const cloud = await import('./api.js?cloud-isolation-test')
  const seen = []
  mockFetch(t, async (url, options) => {
    seen.push(options.headers)
    const data = url === '/api/staff/session' && options.method === 'POST'
      ? { runtime_mode: 'cloud', csrf_token: 'synthetic-csrf-token' } : { ok: true }
    return new Response(JSON.stringify(data), { status: 200 })
  })
  await cloud.requestJson('/api/staff/session', { method: 'POST', body: {} })
  await cloud.requestJson('/api/faults', { method: 'POST', actorId: 9, body: {} })
  assert.equal(seen[1]['X-CSRF-Token'], 'synthetic-csrf-token')
  assert.equal(seen[1]['X-Demo-Actor-Id'], undefined)
  await cloud.requestJson('/api/staff/session', { method: 'DELETE' })
  await cloud.requestJson('/api/complaints', { method: 'POST', studentAccess: 'synthetic-test-code', body: {} })
  assert.equal(seen[3]['X-CSRF-Token'], undefined)
  assert.equal(seen[3]['X-LabNexus-Student-Access'], 'synthetic-test-code')
})

test('cloud provisioning and rotation require the staff CSRF token and private ZIP transport', async (t) => {
  const cloud = await import('./api.js?cloud-agent-test')
  let call = 0
  mockFetch(t, async (url, options) => {
    call++
    if (call === 1) {
      assert.equal(url, '/api/health')
      return new Response(JSON.stringify({ status: 'healthy', database: 'connected', runtime_mode: 'cloud', cloud_agent_enabled: true }), { status: 200 })
    }
    if (call === 2) return new Response(JSON.stringify({ runtime_mode: 'cloud', csrf_token: 'synthetic-csrf' }), { status: 200 })
    assert.equal(options.headers['X-CSRF-Token'], 'synthetic-csrf')
    assert.equal(options.headers.Authorization, undefined)
    assert.equal(options.cache, 'no-store')
    assert.equal(options.redirect, 'error')
    assert.equal(options.credentials, 'same-origin')
    assert.equal(url, call === 3 ? '/api/monitoring/devices' : '/api/monitoring/devices/1/rotate')
    if (call === 4) assert.deepEqual(JSON.parse(options.body), { confirm: true })
    return new Response(new Blob(['synthetic zip']), { status: 200, headers: { 'X-LabNexus-Computer-Id': '1', 'Content-Type': 'application/zip' } })
  })
  assert.equal((await cloud.getHealth()).cloudAgentEnabled, true)
  await cloud.requestJson('/api/staff/session', { method: 'POST', body: {} })
  assert.equal((await cloud.provisionMonitoringDevice({ lab_id: 1 })).computerId, '1')
  assert.equal((await cloud.rotateMonitoringDevice(1)).computerId, '1')
})

test('monitoring detail requests a single scoped directory entry', async (t) => {
  mockFetch(t, async (url) => {
    assert.equal(url, '/api/monitoring/devices?computer_id=42')
    return new Response(JSON.stringify({ items: [{ computer_id: 42 }], total: 1 }), { status: 200 })
  })
  assert.equal((await getRegisteredMonitoringDevices({ computerId: 42 })).total, 1)
})

test('cloud API does not follow redirects or cache responses; cold-start HTML is retryable', async (t) => {
  const cloud = await import('./api.js?cloud-cold-start-test')
  mockFetch(t, async () => new Response(JSON.stringify({ runtime_mode: 'cloud', status: 'healthy', database: 'connected' })))
  await cloud.getHealth()
  let calls = 0
  mockFetch(t, async (_url, options) => {
    calls += 1
    assert.equal(options.redirect, 'error')
    assert.equal(options.cache, 'no-store')
    assert.equal(options.credentials, 'same-origin')
    assert.ok(options.signal)
    return new Response('<html>Starting service</html>', { status: 200 })
  })
  const health = await cloud.getHealth()
  assert.equal(health.state, 'unavailable')
  await assert.rejects(cloud.requestJson('/api/complaints', { method: 'POST', body: {} }), /temporarily unavailable/)
  await assert.rejects(cloud.provisionMonitoringDevice({ lab_id: 1 }), /Check the device directory before retrying/)
  assert.equal(calls, 3) // mutations are never replayed by the browser service
})

test('Cloud workspace is admin-only, read-only, and leaves session operations unscoped', async (t) => {
  const api = await import('./api.js?workspace-auth')
  const staff = { runtime_mode: 'cloud', role: 'admin' }
  const calls = []
  mockFetch(t, async (url, options) => {
    calls.push(options.headers)
    return Response.json(url === '/api/staff/session' ? { ...staff, csrf_token: 'fixture' } : {})
  })
  await api.requestJson('/api/staff/session')
  await api.requestJson('/api/dashboard')
  const header = 'X-LabNexus-Workspace'
  assert.equal(calls.at(-1)[header], undefined)
  for (const denied of [null, { ...staff, role: 'faculty' }, { ...staff, runtime_mode: 'local' }]) {
    assert.throws(() => api.selectWorkspace('demo', denied))
  }
  api.selectWorkspace('demo', staff)
  await api.requestJson('/api/dashboard')
  assert.equal(calls.at(-1)[header], 'demo')
  await assert.rejects(api.requestJson('/api/faults', { method: 'POST' }), /read-only/)
  await api.checkExamReadiness({ lab_id: 2, profile_id: 1 })
  assert.equal(calls.at(-1)['X-CSRF-Token'], 'fixture')
  assert.equal(calls.at(-1)[header], 'demo')
  await api.requestJson('/api/staff/session', { method: 'DELETE' })
  assert.equal(calls.at(-1)[header], undefined)
  api.selectWorkspace('live')
  await api.requestJson('/api/dashboard')
  assert.equal(calls.at(-1)[header], undefined)
})

test('late responses cannot repopulate a workspace after a round trip', async (t) => {
  const api = await import('./api.js?workspace-race')
  mockFetch(t, async () => Response.json({ runtime_mode: 'cloud' }))
  await api.requestJson('/api/staff/session')
  const pending = api.requestJson('/api/computers')
  api.selectWorkspace('demo', { role: 'admin', runtime_mode: 'cloud' })
  api.selectWorkspace('live')
  await assert.rejects(pending, { name: 'AbortError' })
})
