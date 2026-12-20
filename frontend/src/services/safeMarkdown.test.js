import test from 'node:test'
import assert from 'node:assert/strict'
import { inlineMarkdown, markdownBlocks } from './safeMarkdown.js'

test('renders flexible headings, lists, tables and code as data', () => {
  const blocks = markdownBlocks('## Inspect\\n\\n1. Check the log\\n2. Retry\\n\\n| Cause | Check |\\n| --- | --- |\\n| PATH | Version |\\n\\n```sh\\npython --version\\n```'.replaceAll('\\n', '\n'))
  assert.deepEqual(blocks.map(b => b.type), ['heading', 'list', 'table', 'code'])
  assert.equal(blocks[3].text, 'python --version')
  assert.equal(blocks[1].items.length, 2)
})

test('HTML and script payloads remain text, never executable markup', () => {
  const html = '<script>alert(1)</script><img src=x onerror=alert(1)>'
  assert.equal(markdownBlocks(html)[0].text, html)
  assert.deepEqual(inlineMarkdown(html), [{ type: 'text', text: html }])
  assert.deepEqual(inlineMarkdown('Use `python` and **retry**').map(p => p.type),
    ['text', 'code', 'text', 'strong'])
})

test('unclosed fences remain code text', () => {
  assert.equal(markdownBlocks('```sh\nexample --version')[0].text, 'example --version')
})
