import test from 'node:test'
import assert from 'node:assert/strict'
import { monitoringAppIcon, normalizeAppName, nativeMonitoringIconUrl } from './monitoringAppIcons.js'

test('native icon URLs accept only device IDs and content hashes', () => {
  const hash = 'a'.repeat(64)
  assert.equal(nativeMonitoringIconUrl(3, hash), '/api/monitoring/icons/3/' + hash)
  for (const [id, value] of [[0, hash], ['3', hash], [3, '../secret'], [3, 'https://example.com'], [3, null]]) {
    assert.equal(nativeMonitoringIconUrl(id, value), null)
  }
})

test('monitoring icons recognize exact names, executable aliases and bundle IDs', () => {
  assert.equal(normalizeAppName('  Visual   Studio Code  '), 'visual studio code')
  assert.equal(monitoringAppIcon('COM.MICROSOFT.VSCODE'), 'vscode')
  assert.equal(monitoringAppIcon('python.exe'), 'python')
  assert.equal(monitoringAppIcon('Google Chrome'), 'chrome')
  assert.equal(monitoringAppIcon('Claude'), 'claude')
})

test('unknown and helper processes use the fallback', () => {
  for (const name of ['Google Chrome Helper', 'Code Helper', 'Safari', 'Finder', '', null]) {
    assert.equal(monitoringAppIcon(name), null)
  }
})
