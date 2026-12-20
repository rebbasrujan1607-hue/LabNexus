export const VOICE_CONTRACT_VERSION = 'voice-2'

export function isCompatibleVoiceStatus(status) {
  return status?.contract_version === VOICE_CONTRACT_VERSION
}

export function buildVoiceRequest({ text, aiConsent, consentSessionId, labId, computerId, faultId, previousText, developerDemo = false }) {
  const payload = { text: text.trim(), external_ai_consent: Boolean(aiConsent) }
  if (aiConsent) {
    if (!/^[a-f0-9]{64}$/.test(consentSessionId || '')) {
      throw new Error('Your consent session is unavailable. Sign out and sign in again.')
    }
    payload.consent_session_id = consentSessionId
  }
  if (labId) payload.laboratory_id = Number(labId)
  if (computerId) payload.computer_id = Number(computerId)
  if (faultId) payload.fault_id = Number(faultId)
  // The API accepts at most 1,000 characters of prior context. Omit an
  // oversized previous question rather than sending an invalid request.
  if (!developerDemo && previousText && previousText.length <= 1000) payload.context = { previous_text: previousText }
  return payload
}
