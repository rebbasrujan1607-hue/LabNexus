import test from 'node:test'
import assert from 'node:assert/strict'
import { arcDashArray, connectionState, formatBytes, formatPercent, gradientIdFor, makeResourceModel, storageFillPercent, utilizationState } from './monitoringMetrics.js'

const diagnostic = (overrides = {}) => ({ check_name: 'cpu_usage', result: 'passed', measured_value: 41, is_stale: false, checked_at: '2026-11-30T10:00:00Z', ...overrides })

test('CPU and RAM utilization expose exact meter values and accessible percentage text', () => {
  const cpu = makeResourceModel(diagnostic({ metric_data: { utilization_percent: 41, warning_threshold: 85 } }), 'cpu_usage')
  const ram = makeResourceModel(diagnostic({ check_name: 'ram_usage', measured_value: 78, metric_data: { utilization_percent: 78, warning_threshold: 85 } }), 'ram_usage')
  assert.equal(cpu.value, 41)
  assert.equal(cpu.state, 'normal')
  assert.equal(ram.value, 78)
  assert.equal(ram.state, 'elevated')
  assert.equal(formatPercent(41.25), '41.3%')
})

test('radial arc length is proportional at zero, intermediate, and full utilization', () => {
  assert.equal(arcDashArray(0), '0 1000')
  assert.equal(arcDashArray(41), '410 1000')
  assert.equal(arcDashArray(100), '1000 1000')
})

test('threshold boundaries use custom agent warnings and avoid contradictory ranges below 70%', () => {
  assert.equal(utilizationState(69.9, 85), 'normal')
  assert.equal(utilizationState(70, 85), 'elevated')
  assert.equal(utilizationState(84.9, 85), 'elevated')
  assert.equal(utilizationState(85, 85), 'high')
  assert.equal(utilizationState(49.9, 50), 'normal')
  assert.equal(utilizationState(50, 50), 'high')
  assert.equal(makeResourceModel(diagnostic({ measured_value: 71, metric_data: { warning_threshold: 72 } }), 'cpu_usage').thresholdIsCustom, true)
})

test('storage bar follows measured utilization and capacities use reported bytes, not rounded percent', () => {
  const storage = makeResourceModel(diagnostic({
    check_name: 'disk_space', measured_value: 54,
    metric_data: { utilization_percent: 54, total_bytes: 1000, used_bytes: 543, free_bytes: 457, warning_threshold: 90, scope: 'root_volume' },
  }), 'disk_space')
  assert.equal(storageFillPercent(storage), 54)
  assert.equal(storage.usedBytes, 543)
  assert.equal(storage.freeBytes, 457)
  assert.equal(formatBytes(1024 ** 3), '1 GiB')
  assert.equal(makeResourceModel(diagnostic({ check_name: 'disk_space', measured_value: 54 }), 'disk_space').usedBytes, null)
  const legacyRam = makeResourceModel(diagnostic({ check_name: 'ram_usage', metric_data: { total_bytes: 16000, available_bytes: 4000 } }), 'ram_usage')
  assert.equal(legacyRam.usedBytes, null, 'RAM used is not inferred from available because OS accounting differs')
})

test('missing, stale, unknown, unsupported, and invalid metrics are neutral and not shown as zero', () => {
  for (const record of [null, diagnostic({ is_stale: true }), diagnostic({ result: 'unknown' }), diagnostic({ result: 'unsupported' }), diagnostic({ measured_value: 101 })]) {
    const model = makeResourceModel(record, 'cpu_usage')
    assert.equal(model.value, null)
    assert.equal(model.state, 'unavailable')
    assert.equal(model.gradient[0], '#E8ECF5')
  }
  assert.equal(formatPercent(null), '—')
  const offline = makeResourceModel(diagnostic(), 'cpu_usage', true)
  assert.equal(offline.value, null)
  assert.equal(offline.lastValue, 41)
  assert.match(offline.unavailableReason, /offline.*last recorded/i)
})

test('resource IDs remain distinct across devices and connection state stays separate from health', () => {
  assert.notEqual(gradientIdFor('device:1', 'cpu'), gradientIdFor('device:2', 'cpu'))
  assert.equal(connectionState({ connection_status: 'connected', status: 'attention' }), 'connected')
  assert.equal(connectionState({ connection_status: 'offline', status: 'offline' }), 'offline')
  assert.equal(connectionState({ status: 'unchecked' }), 'unchecked')
})
