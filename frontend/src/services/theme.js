export const THEME_STORAGE_KEY = 'labnexus-theme'

const VALID_THEMES = new Set(['light', 'dark'])

export function resolveTheme(storedTheme, systemPrefersDark = false) {
  if (VALID_THEMES.has(storedTheme)) return storedTheme
  return systemPrefersDark ? 'dark' : 'light'
}

export function getInitialTheme(environment = globalThis) {
  let storedTheme
  let documentTheme
  let systemPrefersDark = false

  try {
    storedTheme = environment.localStorage?.getItem(THEME_STORAGE_KEY)
  } catch {
    // Storage may be unavailable in privacy-restricted browser contexts.
  }

  try {
    documentTheme = environment.document?.documentElement?.dataset?.theme
  } catch {
    // Continue with the system preference if the document is unavailable.
  }

  if (VALID_THEMES.has(storedTheme)) return storedTheme
  if (VALID_THEMES.has(documentTheme)) return documentTheme

  try {
    systemPrefersDark = Boolean(environment.matchMedia?.('(prefers-color-scheme: dark)').matches)
  } catch {
    // The light theme is the safe fallback when media queries are unavailable.
  }

  return resolveTheme(null, systemPrefersDark)
}

export function applyTheme(theme, environment = globalThis) {
  if (!VALID_THEMES.has(theme)) return false

  try {
    const root = environment.document?.documentElement
    if (root) {
      root.dataset.theme = theme
      root.style.colorScheme = theme
    }
    const themeColor = environment.document?.querySelector?.('meta[name="theme-color"]')
    themeColor?.setAttribute('content', theme === 'dark' ? '#10171f' : '#edf3ff')
    environment.localStorage?.setItem(THEME_STORAGE_KEY, theme)
  } catch {
    // The theme still applies to the current page if storage is unavailable.
    try {
      const root = environment.document?.documentElement
      if (root) {
        root.dataset.theme = theme
        root.style.colorScheme = theme
      }
    } catch {
      return false
    }
  }

  return true
}
