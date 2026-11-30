import assert from 'node:assert/strict'
import test from 'node:test'

import { isVoiceMutationIntent, shouldShowComputerClarification, shouldShowVoiceInformationalResponse } from './voicePresentation.js'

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
