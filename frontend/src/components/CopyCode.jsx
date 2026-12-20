import { useState } from 'react'

export function CopyCode({ command, environment }) {
  const [message, setMessage] = useState('')
  const copy = async () => {
    try { await navigator.clipboard.writeText(command); setMessage('Copied') }
    catch {
      const field = document.createElement('textarea')
      field.value = command
      field.style.position = 'fixed'
      field.style.opacity = '0'
      const previous = document.activeElement
      document.body.appendChild(field)
      field.select()
      let copied = false
      try { copied = document.execCommand('copy') } catch { /* manual copy remains available */ }
      field.remove()
      previous?.focus()
      setMessage(copied ? 'Copied' : 'Copy unavailable. Select the text to copy it.')
    }
  }
  return <div className="guidance-command">{environment && <small>{environment}</small>}<pre><code>{command}</code></pre>
    <button type="button" className="text-button" onClick={copy}>Copy Code</button><span role="status">{message}</span></div>
}
