import test from 'node:test'
import assert from 'node:assert/strict'
import { installedNotRunning } from './monitoringInventory.js'

test('only known installed identities can be classified as not running', () => {
  const software = [
    { name: 'Editor', source: 'installed', process_key: 'editor.exe' },
    { name: 'Browser', source: 'installed', process_key: 'browser' },
    { name: 'Tool', source: 'executable', process_key: 'tool' },
    { name: 'Unknown', source: 'installed' },
  ]
  assert.deepEqual(installedNotRunning(software, [{ name: 'EDITOR' }], 'available'), [software[1]])
  for (const state of ['unsupported', 'unavailable', 'partial']) {
    assert.deepEqual(installedNotRunning(software, [], state), [])
  }
  assert.deepEqual(installedNotRunning([{ ...software[1], running_state: 'not_running' }], [], 'partial'),
    [{ ...software[1], running_state: 'not_running' }])
  assert.deepEqual(installedNotRunning(software, [], 'available', false), [])
  assert.deepEqual(installedNotRunning([{ ...software[1], running_state: 'not_running' }], [], 'partial', false),
    [{ ...software[1], running_state: 'not_running' }])
})
