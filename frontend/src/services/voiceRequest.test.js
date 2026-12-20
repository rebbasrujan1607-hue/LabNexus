import test from 'node:test'
import assert from 'node:assert/strict'
import { buildVoiceRequest, isCompatibleVoiceStatus, VOICE_CONTRACT_VERSION } from './voiceRequest.js'

test('recognizes the current API and rejects the older status contract', () => {
  assert.equal(isCompatibleVoiceStatus({ provider: 'groq', contract_version: VOICE_CONTRACT_VERSION }), true)
  assert.equal(isCompatibleVoiceStatus({ provider: 'local_rules' }), false)
  assert.equal(isCompatibleVoiceStatus(null), false)
})

test('builds a consented ordinary question with the session reference', () => {
  const reference = 'a'.repeat(64)
  assert.deepEqual(buildVoiceRequest({ text: ' Explain cloud computing. ', aiConsent: true, consentSessionId: reference }),
    { text: 'Explain cloud computing.', external_ai_consent: true, consent_session_id: reference })
  assert.throws(() => buildVoiceRequest({ text: 'Hello', aiConsent: true }), /sign in again/i)
})

test('omits oversized prior context and preserves valid record references', () => {
  assert.deepEqual(buildVoiceRequest({ text: 'Next', aiConsent: false, labId: '2', previousText: 'x'.repeat(1001) }),
    { text: 'Next', external_ai_consent: false, laboratory_id: 2 })
  assert.deepEqual(buildVoiceRequest({ text: 'Next', aiConsent: false, previousText: 'Earlier' }).context,
    { previous_text: 'Earlier' })
})
