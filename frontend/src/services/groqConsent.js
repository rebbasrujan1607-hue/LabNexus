export const GROQ_CONSENT_KEY = 'labnexus:groq-consent'

// Only an opaque, non-authenticating session reference is stored here.
export function hasGroqConsent(storage, sessionId) {
  if (!sessionId) return false
  try { return storage.getItem(GROQ_CONSENT_KEY) === sessionId } catch { return false }
}

export function saveGroqConsent(storage, sessionId, granted) {
  if (!sessionId) return
  try {
    if (granted) storage.setItem(GROQ_CONSENT_KEY, sessionId)
    else if (hasGroqConsent(storage, sessionId)) storage.removeItem(GROQ_CONSENT_KEY)
  } catch { /* The current page can still retain consent in memory. */ }
}

export function clearStoredGroqConsent(storage) {
  try { storage.removeItem(GROQ_CONSENT_KEY) } catch { /* Storage may be unavailable. */ }
}
