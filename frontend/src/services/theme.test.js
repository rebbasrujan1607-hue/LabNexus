import test from 'node:test'
import assert from 'node:assert/strict'
import { applyTheme, getInitialTheme, resolveTheme, THEME_STORAGE_KEY } from './theme.js'

function createEnvironment({ savedTheme = null, systemPrefersDark = false } = {}) {
  const values = new Map(savedTheme ? [[THEME_STORAGE_KEY, savedTheme]] : [])
  const root = { dataset: {}, style: {} }
  const meta = { content: '', setAttribute(name, value) { if (name === 'content') this.content = value } }
  return {
    values,
    root,
    meta,
    localStorage: {
      getItem: (key) => values.get(key) ?? null,
      setItem: (key, value) => values.set(key, value),
    },
    matchMedia: (query) => ({ matches: query === '(prefers-color-scheme: dark)' && systemPrefersDark }),
    document: { documentElement: root, querySelector: () => meta },
  }
}

test('first visit follows the system color preference, with light as the fallback', () => {
  assert.equal(getInitialTheme(createEnvironment({ systemPrefersDark: true })), 'dark')
  assert.equal(getInitialTheme(createEnvironment()), 'light')
})

test('a saved valid theme takes precedence over the current system preference', () => {
  assert.equal(getInitialTheme(createEnvironment({ savedTheme: 'light', systemPrefersDark: true })), 'light')
  assert.equal(getInitialTheme(createEnvironment({ savedTheme: 'dark' })), 'dark')
})

test('the prepainted document theme prevents a flash when browser storage is unavailable', () => {
  const environment = createEnvironment({ systemPrefersDark: false })
  environment.root.dataset.theme = 'dark'
  environment.localStorage.getItem = () => { throw new Error('storage unavailable') }
  assert.equal(getInitialTheme(environment), 'dark')
})

test('theme changes update the document, browser theme color, and persistent preference', () => {
  const environment = createEnvironment()
  assert.equal(applyTheme('dark', environment), true)
  assert.equal(environment.root.dataset.theme, 'dark')
  assert.equal(environment.root.style.colorScheme, 'dark')
  assert.equal(environment.meta.content, '#10171f')
  assert.equal(environment.values.get(THEME_STORAGE_KEY), 'dark')
})

test('invalid preferences resolve safely and invalid theme updates are ignored', () => {
  assert.equal(resolveTheme('sepia', false), 'light')
  assert.equal(applyTheme('sepia', createEnvironment()), false)
})

test('theme still applies for the current page when browser storage is unavailable', () => {
  const environment = createEnvironment()
  environment.localStorage.setItem = () => { throw new Error('storage unavailable') }
  assert.equal(applyTheme('dark', environment), true)
  assert.equal(environment.root.dataset.theme, 'dark')
  assert.equal(environment.root.style.colorScheme, 'dark')
})
