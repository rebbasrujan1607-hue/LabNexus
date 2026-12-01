import test from 'node:test'
import assert from 'node:assert/strict'
import { LOCAL_MONITORING_NOTICE, PUBLIC_DEMO_NOTICE, resolvePreviewMode } from './previewMode.js'

test('public and protected preview flags remain independent and default off', () => {
  assert.deepEqual(resolvePreviewMode({}), { publicDemo: false, hostedPreview: false })
  assert.deepEqual(resolvePreviewMode({ VITE_PROTECTED_PREVIEW: 'true' }), { publicDemo: false, hostedPreview: true })
  assert.deepEqual(resolvePreviewMode({ VITE_PUBLIC_DEMO: 'true' }), { publicDemo: true, hostedPreview: true })
})

test('hosted notices state fictional read-only data and local-only monitoring', () => {
  assert.match(PUBLIC_DEMO_NOTICE, /fictional sample data/)
  assert.match(PUBLIC_DEMO_NOTICE, /Real-device monitoring and permanent record modifications are disabled/)
  assert.match(LOCAL_MONITORING_NOTICE, /local-only/)
})
