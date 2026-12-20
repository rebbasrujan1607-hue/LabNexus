import { inlineMarkdown, markdownBlocks } from '../services/safeMarkdown.js'
import { CopyCode } from './CopyCode.jsx'

function Inline({ text }) {
  return inlineMarkdown(text).map((part, i) => part.type === 'code' ? <code key={i}>{part.text}</code>
    : part.type === 'strong' ? <strong key={i}>{part.text}</strong> : <span key={i}>{part.text}</span>)
}

export function AIAnswer({ text }) {
  return <section className="guidance-section ai-answer">
    <h3>Assistant response</h3>
    <small>Groq generated · Review before acting</small>
    {markdownBlocks(text).map((block, i) => {
      if (block.type === 'code') return <CopyCode key={i} command={block.text} environment={block.language || undefined} />
      if (block.type === 'heading') return <h4 key={i}><Inline text={block.text} /></h4>
      if (block.type === 'list') {
        const Tag = block.ordered ? 'ol' : 'ul'
        return <Tag key={i} start={block.ordered ? block.start : undefined}>
          {block.items.map((item, j) => <li key={j}><Inline text={item} /></li>)}
        </Tag>
      }
      if (block.type === 'table') return <div className="ai-answer-table" key={i}><table>
        <thead><tr>{block.header.map((cell, j) => <th key={j}><Inline text={cell} /></th>)}</tr></thead>
        <tbody>{block.rows.map((row, j) => <tr key={j}>{row.map((cell, k) => <td key={k}><Inline text={cell} /></td>)}</tr>)}</tbody>
      </table></div>
      return <p key={i}><Inline text={block.text} /></p>
    })}
    <p className="helper-note">Review information and any suggested commands before acting. LabNexus does not execute them.</p>
  </section>
}
