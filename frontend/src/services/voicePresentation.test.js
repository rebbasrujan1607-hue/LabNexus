import assert from 'node:assert/strict'
import test from 'node:test'

import { formatGuidanceObservation, hasReadOnlyGuidance, isVoiceMutationIntent, shouldShowComputerClarification, shouldShowVoiceInformationalResponse } from './voicePresentation.js'

test('greeting, help, unsupported, and unsafe responses never expose mutation controls', () => {
  for (const response_kind of ['greeting', 'help', 'unsupported', 'unsafe_action']) {
    const result = { response_kind, intents: ['REPORT_FAULT', 'LOG_REPAIR'] }
    assert.equal(isVoiceMutationIntent(result, 'REPORT_FAULT'), false)
    assert.equal(isVoiceMutationIntent(result, 'LOG_REPAIR'), false)
    assert.equal(shouldShowVoiceInformationalResponse(result), true)
  }
})

test('a clarification cannot expose mutation controls before required details are complete', () => {
  const result = { response_kind: 'clarification', intents: ['REPORT_FAULT'], requested_computer_code: null, computer_candidates: [] }
  assert.equal(isVoiceMutationIntent(result, 'REPORT_FAULT'), false)
  assert.equal(shouldShowComputerClarification(result), true)
})

test('an unknown computer code does not show a picker that could silently substitute another PC', () => {
  const result = { response_kind: 'clarification', intents: ['REPORT_FAULT'], requested_computer_code: 'PC-999', computer_candidates: [] }
  assert.equal(shouldShowComputerClarification(result), false)
  assert.equal(isVoiceMutationIntent(result, 'REPORT_FAULT'), false)
})

test('a complete action interpretation may show its matching confirmed action control', () => {
  const result = { response_kind: 'action', intents: ['REPORT_FAULT'] }
  assert.equal(isVoiceMutationIntent(result, 'REPORT_FAULT'), true)
  assert.equal(isVoiceMutationIntent(result, 'LOG_REPAIR'), false)
  assert.equal(shouldShowVoiceInformationalResponse(result), false)
})

test('troubleshooting cannot expose a record action without an explicit request', () => {
  const result = { response_kind: 'action', intents: ['REPORT_FAULT'], guidance: { record_action_requested: false } }
  assert.equal(hasReadOnlyGuidance(result), true)
  assert.equal(isVoiceMutationIntent(result, 'REPORT_FAULT'), false)
  result.guidance.record_action_requested = true
  assert.equal(isVoiceMutationIntent(result, 'REPORT_FAULT'), true)
})

test('observation labels preserve zero and omit missing measurements', () => {
  const row = { check_name: 'cpu_usage', result: 'unknown', freshness: 'stale', checked_at: 'recorded' }
  assert.equal(formatGuidanceObservation(row), 'cpu usage · unknown · stale · recorded')
  assert.match(formatGuidanceObservation({ ...row, measured_value: 0 }), / · 0$/)
})

test('check labels and timestamps are readable without inventing missing values', async () => {
  const { guidanceCheckLabel, formatGuidanceTime } = await import('./voicePresentation.js')
  assert.equal(guidanceCheckLabel('mysql_service_running'), 'MySQL Service')
  assert.equal(guidanceCheckLabel('java_compiler_available'), 'Java Compiler')
  assert.equal(formatGuidanceTime('2026-11-28T17:48:46.971217+00:00', 'Asia/Kolkata'), '28 Nov 2026, 11:18 PM GMT+5:30')
  assert.equal(formatGuidanceTime(null), 'Not available')
  assert.equal(formatGuidanceTime('invalid'), 'Not available')
})
