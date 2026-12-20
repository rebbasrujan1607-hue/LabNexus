// A deliberately small Markdown reader. HTML and URLs remain plain text;
// rendering is performed with React text nodes, never innerHTML.
export function markdownBlocks(value) {
  const lines = String(value || '').replaceAll('\r\n', '\n').split('\n')
  const blocks = []
  const fence = line => /^\s*```([\w+-]*)\s*$/.exec(line)
  const heading = line => /^\s{0,3}(#{1,4})\s+(.+)$/.exec(line)
  const list = line => /^\s*(?:(\d+)[.)]|([-*+]))\s+(.+)$/.exec(line)
  const cells = line => line.trim().replace(/^\||\|$/g, '').split('|').map(x => x.trim())
  const tableRule = line => /^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(line || '')
  let i = 0
  while (i < lines.length) {
    if (!lines[i].trim()) { i++; continue }
    const f = fence(lines[i]), h = heading(lines[i]), l = list(lines[i])
    if (f) {
      const content = []; i++
      while (i < lines.length && !/^\s*```\s*$/.test(lines[i])) content.push(lines[i++])
      if (i < lines.length) i++
      blocks.push({ type: 'code', language: f[1], text: content.join('\n') })
    } else if (h) {
      blocks.push({ type: 'heading', level: h[1].length, text: h[2] }); i++
    } else if (lines[i].includes('|') && tableRule(lines[i + 1])) {
      const header = cells(lines[i]); const rows = []; i += 2
      while (i < lines.length && lines[i].includes('|') && lines[i].trim()) rows.push(cells(lines[i++]))
      blocks.push({ type: 'table', header, rows })
    } else if (l) {
      const ordered = Boolean(l[1]); const items = []
      while (i < lines.length) {
        const item = list(lines[i])
        if (!item || Boolean(item[1]) !== ordered) break
        items.push(item[3]); i++
      }
      blocks.push({ type: 'list', ordered, start: ordered ? Number(l[1]) : undefined, items })
    } else {
      const content = [lines[i++].trim()]
      while (i < lines.length && lines[i].trim() && !fence(lines[i]) && !heading(lines[i]) &&
             !list(lines[i]) && !(lines[i].includes('|') && tableRule(lines[i + 1]))) content.push(lines[i++].trim())
      blocks.push({ type: 'paragraph', text: content.join(' ') })
    }
  }
  return blocks
}

export function inlineMarkdown(text) {
  return String(text).split(/(`[^`\n]+`|\*\*[^*\n]+\*\*)/g).filter(Boolean).map(part =>
    part.startsWith('`') && part.endsWith('`') ? { type: 'code', text: part.slice(1, -1) }
      : part.startsWith('**') && part.endsWith('**') ? { type: 'strong', text: part.slice(2, -2) }
        : { type: 'text', text: part })
}
