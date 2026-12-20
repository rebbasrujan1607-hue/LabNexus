import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { AssistantPage } from './App.jsx'
import { StaffLogin } from './components/StudentComplaints.jsx'
import { getStaffSession, signOutStaff } from './services/complaints.js'
import { requestJson } from './services/api.js'
import { applyTheme, getInitialTheme } from './services/theme.js'
import { clearExpiredGroqConsent, useGroqConsent } from './services/useGroqConsent.js'
import './index.css'

function DeveloperDemo() {
  const [account, setAccount] = useState(null)
  const { aiConsent, consentSessionId, onAiConsentChange, resetConsent } = useGroqConsent(account)
  const [ready, setReady] = useState(false)
  const [available, setAvailable] = useState(false)
  const [error, setError] = useState('')
  const [theme, setTheme] = useState(getInitialTheme)
  useEffect(() => {
    applyTheme(theme)
  }, [theme])
  useEffect(() => {
    let active = true
    requestJson('/api/developer-demo/status').then(async status => {
      if (!active || !status.available) return
      setAvailable(true)
      try { const data = await getStaffSession(); if (active) setAccount(data) }
      catch (error) { if (active && error.status === 401) clearExpiredGroqConsent() }
    }).catch(() => {}).finally(() => { if (active) setReady(true) })
    const expired = () => setAccount(null)
    window.addEventListener('labnexus:staff-expired', expired)
    return () => { active = false; window.removeEventListener('labnexus:staff-expired', expired) }
  }, [])
  async function logout() {
    try { await signOutStaff(); resetConsent(); setAccount(null); setError('') }
    catch (e) {
      if (e.status === 401) { resetConsent(); setAccount(null); setError('') }
      else setError(e.message)
    }
  }
  return <main className="developer-demo-shell">
    <header className="glass-panel developer-demo-header">
      <div><p className="panel-kicker">LABNEXUS · LOCAL ONLY</p><h1>Developer demonstration</h1>
        <p>Use synthetic, non-sensitive questions only. With your consent, reviewed text is sent to Groq after privacy filtering.</p></div>
      <div><button className="button button--quiet" onClick={() => setTheme(t => t === 'dark' ? 'light' : 'dark')}>Switch theme</button>
        {account && <button className="button button--quiet" onClick={logout}>Sign out</button>}</div>
    </header>
    {error && <p role="alert">{error}</p>}
    {!ready ? <p role="status">Checking developer session…</p>
      : !available ? <p role="alert">This page requires the isolated developer demonstration server.</p>
      : account ? <AssistantPage developerDemo actor={account} aiConsent={aiConsent} consentSessionId={consentSessionId} onAiConsentChange={onAiConsentChange} /> : <StaffLogin onLogin={setAccount} />}
  </main>
}

createRoot(document.getElementById('root')).render(<BrowserRouter><DeveloperDemo /></BrowserRouter>)
