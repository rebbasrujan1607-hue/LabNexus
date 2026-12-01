import test from 'node:test'
import assert from 'node:assert/strict'
import { initialMonitoringDirectory, monitoringDirectoryReducer } from './monitoringDirectory.js'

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
