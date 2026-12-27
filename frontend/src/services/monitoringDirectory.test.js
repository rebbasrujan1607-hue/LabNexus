import test from 'node:test'
import assert from 'node:assert/strict'
import { initialMonitoringDirectory, monitoringDirectoryReducer, sortMonitoringDevices } from './monitoringDirectory.js'

const devices = [
  { computer_id: 1, pc_code: 'LAB-B', display_name: 'beta', created_at: '2026-02-02T00:00:00Z', last_seen_at: '2026-12-01T00:00:00Z' },
  { computer_id: 2, pc_code: 'LAB-A', display_name: 'Alpha', created_at: '2026-01-01T00:00:00Z', last_seen_at: '2026-01-01T00:00:00Z' },
  { computer_id: 3, pc_code: 'LAB-C', display_name: 'ALPHA', created_at: '2026-03-03T00:00:00Z', last_seen_at: null },
]

test('registered device sorting uses added time, not last heartbeat, in all requested orders', () => {
  assert.deepEqual(sortMonitoringDevices(devices).map((device) => device.computer_id), [3, 1, 2])
  assert.deepEqual(sortMonitoringDevices(devices, 'date-oldest').map((device) => device.computer_id), [2, 1, 3])
  assert.deepEqual(sortMonitoringDevices(devices, 'name-az').map((device) => device.computer_id), [2, 3, 1])
  assert.deepEqual(sortMonitoringDevices(devices, 'name-za').map((device) => device.computer_id), [1, 2, 3])
})

test('directory refresh failure keeps the database-backed registered device list visible', () => {
  const listed = monitoringDirectoryReducer(initialMonitoringDirectory, {
    type: 'refresh_succeeded', items: [{ computer_id: 17, pc_code: 'DEV-MAC-01', connection_status: 'offline' }],
  })
  const refreshing = monitoringDirectoryReducer(listed, { type: 'refresh_started' })
  assert.equal(refreshing.loading, false)
  assert.equal(refreshing.items.length, 1)
  const unavailable = monitoringDirectoryReducer(refreshing, { type: 'refresh_failed', message: 'Backend unavailable.' })
  assert.equal(unavailable.items[0].computer_id, 17)
  assert.equal(unavailable.error, 'Backend unavailable.')
})

test('a successful subsequent directory refresh reconciles registrations from the backend', () => {
  const old = { ...initialMonitoringDirectory, items: [{ computer_id: 2, pc_code: 'Old' }], loading: false }
  const result = monitoringDirectoryReducer(old, { type: 'refresh_succeeded', items: [{ computer_id: 5, pc_code: 'New' }] })
  assert.deepEqual(result.items.map((device) => device.computer_id), [5])
  assert.equal(result.error, '')
})

test('equal cloud rows preserve references and unchanged directory state', () => {
  const state = monitoringDirectoryReducer(initialMonitoringDirectory, { type: 'refresh_succeeded', items: devices })
  const same = monitoringDirectoryReducer(state, { type: 'refresh_succeeded', items: structuredClone(devices) })
  assert.equal(same, state)
  const changed = structuredClone(devices)
  changed[1].connection_status = 'offline'
  const next = monitoringDirectoryReducer(state, { type: 'refresh_succeeded', items: changed })
  assert.equal(next.items[0], state.items[0])
  assert.notEqual(next.items[1], state.items[1])
  assert.equal(next.items[2], state.items[2])
  assert.deepEqual(monitoringDirectoryReducer(next, { type: 'refresh_failed', message: 'Forbidden', clear: true }).items, [])
})

test('cloud polling skips hidden tabs and overlapping requests, refreshes on return', async () => {
  const { pollVisible } = await import('./monitoringDirectory.js')
  let listener, interval, clear = false, calls = 0, finish
  const doc = { hidden: true, addEventListener: (_, fn) => { listener = fn }, removeEventListener: () => { listener = null } }
  const clock = { setInterval: fn => { interval = fn; return 1 }, clearInterval: () => { clear = true } }
  const stop = pollVisible(() => { calls++; return new Promise(resolve => { finish = resolve }) }, 30000, doc, clock)
  await interval()
  assert.equal(calls, 0)
  doc.hidden = false
  const pending = listener()
  await interval()
  assert.equal(calls, 1)
  finish(); await pending
  const next = interval()
  assert.equal(calls, 2)
  finish(); await next
  stop()
  assert.equal(listener, null)
  assert.equal(clear, true)
})
