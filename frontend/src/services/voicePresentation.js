const MUTATING_VOICE_INTENTS = new Set(['REPORT_FAULT', 'LOG_REPAIR'])

export function isVoiceMutationIntent(result, intent) {
  return result?.response_kind === 'action'
    && MUTATING_VOICE_INTENTS.has(intent)
    && result.intents?.includes(intent) === true
}

export function shouldShowVoiceInformationalResponse(result) {
  return ['greeting', 'help', 'unsupported', 'unsafe_action'].includes(result?.response_kind)
}

export function shouldShowComputerClarification(result) {
  return result?.response_kind === 'clarification'
    && result.intents?.some((intent) => ['REPORT_FAULT', 'LOG_REPAIR', 'CHECK_PC_STATUS'].includes(intent))
    && !result.requested_computer_code
    && result.computer_candidates?.length === 0
}
