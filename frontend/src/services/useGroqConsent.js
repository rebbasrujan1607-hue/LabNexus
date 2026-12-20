import { useCallback, useEffect, useState } from 'react'
import { GROQ_CONSENT_KEY, clearStoredGroqConsent, hasGroqConsent, saveGroqConsent } from './groqConsent.js'

function storage() {
  try { return window.localStorage } catch { return null }
}

export function clearExpiredGroqConsent() {
  clearStoredGroqConsent(storage())
}

export function useGroqConsent(staff) {
  const sessionId = staff?.consent_session_id
  const expiresAt = staff?.session_expires_at
  const [consent, setConsent] = useState({ sessionId: null, granted: false })
  const changeConsent = useCallback((granted) => {
    if (!sessionId) return
    saveGroqConsent(storage(), sessionId, granted)
    setConsent({ sessionId, granted })
  }, [sessionId])
  const resetConsent = useCallback(() => {
    saveGroqConsent(storage(), sessionId, false)
    setConsent({ sessionId: null, granted: false })
  }, [sessionId])

  useEffect(() => {
    setConsent({ sessionId: sessionId || null, granted: hasGroqConsent(storage(), sessionId) })
    const sync = (event) => {
      if (event.key === GROQ_CONSENT_KEY || event.key === null) {
        setConsent({ sessionId: sessionId || null, granted: hasGroqConsent(storage(), sessionId) })
      }
    }
    window.addEventListener('storage', sync)
    window.addEventListener('labnexus:staff-expired', resetConsent)
    return () => {
      window.removeEventListener('storage', sync)
      window.removeEventListener('labnexus:staff-expired', resetConsent)
    }
  }, [sessionId, resetConsent])

  useEffect(() => {
    if (!sessionId || !expiresAt) return
    const remaining = Date.parse(expiresAt) - Date.now()
    if (!Number.isFinite(remaining)) return
    const expire = () => {
      resetConsent()
      window.dispatchEvent(new Event('labnexus:staff-expired'))
    }
    if (remaining <= 0) { expire(); return }
    const timer = window.setTimeout(expire, Math.min(remaining, 2147483647))
    return () => window.clearTimeout(timer)
  }, [sessionId, expiresAt, resetConsent])

  return { aiConsent: consent.sessionId === sessionId && consent.granted,
    consentSessionId: sessionId, onAiConsentChange: changeConsent, resetConsent }
}
