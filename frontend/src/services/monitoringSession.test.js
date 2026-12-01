import test from 'node:test'
import assert from 'node:assert/strict'
import { initialMonitoringSession, monitoringSessionReducer } from './monitoringSession.js'

test('a successful token check changes to an authenticated session without retaining the operator token', () => {
  const typed = monitoringSessionReducer(initialMonitoringSession, { type: 'token_changed', token: 'operator-secret' })
  const loading = monitoringSessionReducer(typed, { type: 'configure_started' })
  assert.equal(loading.authenticated, false)
  const authenticated = monitoringSessionReducer(loading, { type: 'session_authenticated' })
  assert.equal(authenticated.authenticated, true)
  assert.equal(authenticated.token, '')
  assert.equal(authenticated.computer, null)
  const details = monitoringSessionReducer(authenticated, { type: 'refresh_succeeded', computer: { computer_id: 8, diagnostics: [] } })
  assert.equal(details.computer.computer_id, 8)
})

test('an existing server session can be restored and reused after changing selected devices', () => {
  const restored = monitoringSessionReducer(initialMonitoringSession, { type: 'session_checked', authenticated: true })
  const loaded = monitoringSessionReducer(restored, { type: 'refresh_succeeded', computer: { computer_id: 8 } })
  const switched = monitoringSessionReducer(loaded, { type: 'device_changed' })
  assert.equal(switched.authenticated, true)
  assert.equal(switched.computer, null)
  assert.equal(switched.token, '')
})

test('failed login keeps the token only for retry and never displays diagnostics', () => {
  const typed = monitoringSessionReducer(initialMonitoringSession, { type: 'token_changed', token: 'wrong-token' })
  const denied = monitoringSessionReducer(typed, { type: 'configure_failed', message: 'Invalid operator token.' })
  assert.equal(denied.authenticated, false)
  assert.equal(denied.computer, null)
  assert.equal(denied.token, 'wrong-token')
})

test('authorization failure clears protected readings; transient network failure retains them as historical', () => {
  const active = { ...initialMonitoringSession, authenticated: true, sessionChecked: true, computer: { computer_id: 8, diagnostics: [] } }
  const revoked = monitoringSessionReducer(active, { type: 'refresh_failed', status: 401, message: 'Session expired.' })
  assert.equal(revoked.authenticated, false)
  assert.equal(revoked.computer, null)
  const network = monitoringSessionReducer(active, { type: 'refresh_failed', status: undefined, message: 'Backend unavailable.' })
  assert.equal(network.computer, active.computer)
  assert.equal(network.authenticated, true)
  assert.match(network.error, /retained as last retrieved/)
})

test('logout clears the active detail view and token while the separate directory remains available', () => {
  const active = { ...initialMonitoringSession, authenticated: true, computer: { diagnostics: [] }, token: 'transient' }
  assert.deepEqual(monitoringSessionReducer(active, { type: 'session_expired' }), { ...initialMonitoringSession, sessionChecked: true })
})
