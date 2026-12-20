import test from 'node:test'
import assert from 'node:assert/strict'
import { GROQ_CONSENT_KEY, clearStoredGroqConsent, hasGroqConsent, saveGroqConsent } from './groqConsent.js'

function storage() {
  const values = new Map()
  return {
    getItem: key => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
    removeItem: key => values.delete(key),
  }
}

test('consent persists for the same login and never transfers to a new session', () => {
  const store = storage()
  assert.equal(hasGroqConsent(store, 'login-a'), false)
  saveGroqConsent(store, 'login-a', true)
  assert.equal(store.getItem(GROQ_CONSENT_KEY), 'login-a')
  assert.equal(hasGroqConsent(store, 'login-a'), true)
  assert.equal(hasGroqConsent(store, 'login-b'), false)
  saveGroqConsent(store, 'login-a', false)
  assert.equal(hasGroqConsent(store, 'login-a'), false)
})

test('an old session cannot withdraw consent for a newer session', () => {
  const store = storage()
  saveGroqConsent(store, 'new-login', true)
  saveGroqConsent(store, 'old-login', false)
  assert.equal(hasGroqConsent(store, 'new-login'), true)
})

test('missing session or unavailable storage fails closed', () => {
  const store = storage()
  saveGroqConsent(store, null, true)
  assert.equal(store.getItem(GROQ_CONSENT_KEY), null)
  assert.equal(hasGroqConsent(null, 'login'), false)
  assert.doesNotThrow(() => saveGroqConsent(null, 'login', true))
})

test('an expired login clears its stored consent', () => {
  const store = storage()
  saveGroqConsent(store, 'login', true)
  clearStoredGroqConsent(store)
  assert.equal(hasGroqConsent(store, 'login'), false)
})
