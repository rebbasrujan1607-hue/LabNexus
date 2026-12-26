import { useCallback, useEffect, useRef, useState } from 'react'
import { GlassPanel } from './GlassPanel.jsx'
import { getComplaintComputers, getComplaintLabs, getComplaints, signInStaff, solveComplaint, submitComplaint } from '../services/complaints.js'
import { requestJson, isCloudMode } from '../services/api.js'

const roleNames = { admin: 'Admin', faculty: 'Lab Faculty', lab_assistant: 'Lab Assistant' }
const date = (value) => value ? new Date(value).toLocaleString() : '—'

export function StaffLogin({ onLogin }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function submit(event) {
    event.preventDefault()
    if (busy) return
    setBusy(true); setError('')
    try { onLogin(await signInStaff({ username, password })); setPassword('') }
    catch (e) { setError(e.message) }
    finally { setBusy(false) }
  }
  return <GlassPanel className="complaint-panel"><h1>Staff sign in</h1><p>Use your provisioned staff account to access LabNexus.</p>
    <form className="complaint-form" onSubmit={submit}>
      <label>Username<input required autoComplete="username" value={username} onChange={e => setUsername(e.target.value)} /></label>
      <label>Password<input required type="password" autoComplete="current-password" value={password} onChange={e => setPassword(e.target.value)} /></label>
      {error && <p role="alert" className="inline-error">{error}</p>}
      <button className="button button--primary" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
    </form></GlassPanel>
}

export function StaffManagement() {
  const [labs, setLabs] = useState([])
  const [accounts, setAccounts] = useState([])
  const [editing, setEditing] = useState(null)
  const [form, setForm] = useState({ username: '', password: '', role: 'faculty', lab_ids: [] })
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const refresh = useCallback(() => Promise.all([getComplaintLabs(), requestJson('/api/staff/accounts')])
    .then(([l, a]) => { setLabs(l); setAccounts(a) }).catch(e => setMessage(e.message)), [])
  useEffect(() => { refresh() }, [refresh])
  async function submit(e) {
    e.preventDefault(); if (busy) return
    setBusy(true); setMessage('')
    try {
      await requestJson('/api/staff/accounts', { method: 'POST', body: form })
      setForm({ username: '', password: '', role: 'faculty', lab_ids: [] })
      setMessage('Staff account created.'); await refresh()
    } catch (err) { setMessage(err.message) } finally { setBusy(false) }
  }
  async function saveEdit(e) {
    e.preventDefault(); if (busy || !editing) return
    setBusy(true); setMessage('')
    try {
      await requestJson(`/api/staff/accounts/${editing.id}`, { method: 'PATCH', body: {
        role: editing.role, active: editing.active, lab_ids: editing.lab_ids
      } })
      setEditing(null); setMessage('Staff access updated. Existing sessions were revoked.'); await refresh()
    } catch (err) { setMessage(err.message) } finally { setBusy(false) }
  }
  return <GlassPanel className="complaint-panel"><h1>Manage staff users</h1><form className="complaint-form" onSubmit={submit}>
    <label>Username<input required minLength={3} pattern="[a-zA-Z0-9_.-]+" value={form.username} onChange={e => setForm({ ...form, username: e.target.value })} /></label>
    <label>Initial password<input required type="password" autoComplete="new-password" minLength={isCloudMode() ? 14 : 12} value={form.password} onChange={e => setForm({ ...form, password: e.target.value })} /></label>
    <label>Role<select value={form.role} onChange={e => setForm({ ...form, role: e.target.value, lab_ids: [] })}>{Object.entries(roleNames).map(([v, label]) => <option key={v} value={v}>{label}</option>)}</select></label>
    {form.role !== 'admin' && <fieldset><legend>Assigned laboratories</legend>{labs.map(l => <label className="complaint-check" key={l.id}><input type="checkbox" checked={form.lab_ids.includes(l.id)} onChange={e => setForm({ ...form, lab_ids: e.target.checked ? [...form.lab_ids, l.id] : form.lab_ids.filter(id => id !== l.id) })} />{l.name}</label>)}</fieldset>}
    <button className="button button--primary" disabled={busy}>Create staff account</button>
  </form>{message && <p role="status">{message}</p>}<h2>Staff accounts</h2>{accounts.map(a => <p key={a.id}>{a.username} · {roleNames[a.role]} <button className="button button--quiet" onClick={() => setEditing({ ...a })}>Edit access</button></p>)}
    {editing && <form className="complaint-form" onSubmit={saveEdit}><h2>Edit {editing.username}</h2>
      <label>Role<select value={editing.role} onChange={e => setEditing({ ...editing, role: e.target.value })}>{Object.entries(roleNames).map(([v, label]) => <option key={v} value={v}>{label}</option>)}</select></label>
      <label className="complaint-check"><input type="checkbox" checked={editing.active} onChange={e => setEditing({ ...editing, active: e.target.checked })} />Active</label>
      {editing.role !== 'admin' && <fieldset><legend>Assigned laboratories</legend>{labs.map(l => <label className="complaint-check" key={l.id}><input type="checkbox" checked={editing.lab_ids.includes(l.id)} onChange={e => setEditing({ ...editing, lab_ids: e.target.checked ? [...editing.lab_ids, l.id] : editing.lab_ids.filter(id => id !== l.id) })} />{l.name}</label>)}</fieldset>}
      <div className="complaint-actions"><button className="button button--primary" disabled={busy}>Save access</button><button type="button" className="button button--quiet" onClick={() => setEditing(null)}>Cancel</button></div>
    </form>}</GlassPanel>
}

export function StudentComplaints({ staff, role, cloudMode = false }) {
  const privateStudent = cloudMode && !staff
  const [accessInput, setAccessInput] = useState('')
  const [accessCode, setAccessCode] = useState('')
  async function unlock(event) {
    event.preventDefault(); setError(''); setLabs([]); setAccessCode(''); setForm(null)
    try {
      const code = accessInput.trim()
      setLabs(await getComplaintLabs(code))
      setAccessCode(code); setAccessInput('')
    } catch (err) { setError(err.message) }
  }
  const [filters, setFilters] = useState({ category: '', status: '' })
  const [rows, setRows] = useState([])
  const [labs, setLabs] = useState([])
  const [computers, setComputers] = useState([])
  const [form, setForm] = useState(null)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState(null)
  const generation = useRef(0)
  const refresh = useCallback(async () => {
    const current = ++generation.current
    if (privateStudent) { setRows([]); setLoading(false); return }
    try {
      const data = await getComplaints(staff, filters)
      if (current === generation.current) { setRows(data); setError('') }
    } catch (e) { if (current === generation.current) setError(e.message) }
    finally { if (current === generation.current) setLoading(false) }
  }, [staff, filters, privateStudent])
  useEffect(() => {
    refresh()
    const timer = window.setInterval(refresh, 15000)
    return () => { ++generation.current; window.clearInterval(timer) }
  }, [refresh])
  useEffect(() => {
    let active = true
    if (!staff && !privateStudent) getComplaintLabs().then(data => { if (active) setLabs(data) }).catch(e => { if (active) setError(e.message) })
    return () => { active = false }
  }, [staff, privateStudent])
  const labId = form?.lab_id
  useEffect(() => {
    let active = true
    setComputers([])
    if (labId) getComplaintComputers(labId, accessCode || undefined).then(data => { if (active) setComputers(data) }).catch(e => { if (active) setError(e.message) })
    return () => { active = false }
  }, [labId, accessCode])
  async function submit(e) {
    e.preventDefault(); if (busy || !form) return
    setBusy(true); setError(''); setMessage('')
    try {
      await submitComplaint({ ...form, lab_id: Number(form.lab_id), computer_id: Number(form.computer_id) }, accessCode || undefined)
      setForm(null); setMessage('Complaint submitted successfully.'); await refresh()
    } catch (err) { setError(err.message) } finally { setBusy(false) }
  }
  async function solve() {
    if (busy || !confirm) return
    setBusy(true); setError(''); setMessage('')
    try { await solveComplaint(confirm); setConfirm(null); setMessage('Complaint marked as solved.'); await refresh() }
    catch (err) { setError(err.message) } finally { setBusy(false) }
  }
  return <section className="complaints-page">
    <div className="page-heading"><div><p className="eyebrow">LABNEXUS</p><h1>Student Complaints</h1><p className="page-description">Anonymous reports of laboratory computer problems.</p></div>
      {!staff && !form && (!privateStudent || accessCode) && <button className="button button--primary" onClick={() => { setForm({ lab_id: '', computer_id: '', category: '', description: '' }); setError(''); setMessage('') }}>Add Complaint</button>}</div>
    {privateStudent && !accessCode && <GlassPanel className="complaint-panel"><h2>Laboratory access</h2><form className="complaint-form" onSubmit={unlock}><label>Laboratory access code<input type="password" required autoComplete="off" value={accessInput} onChange={e => setAccessInput(e.target.value)} /></label><button className="button button--primary">Continue</button></form></GlassPanel>}
    {privateStudent && accessCode && <button className="button button--quiet" onClick={() => { setAccessCode(''); setLabs([]); setForm(null); setMessage(''); setError('') }}>Change access code</button>}
    {message && <p className="complaint-success" role="status">{message}</p>}
    {error && <p className="inline-error" role="alert">{error}</p>}
    {form && <GlassPanel className="complaint-panel"><h2>Add Complaint</h2><p>Anonymous submission. Do not include names, roll numbers, contact details or other personal information.</p>
      <form className="complaint-form" onSubmit={submit}>
        <label>Select Lab<select required value={form.lab_id} onChange={e => setForm({ ...form, lab_id: e.target.value, computer_id: '' })}><option value="">Select laboratory</option>{labs.map(l => <option key={l.id} value={l.id}>{l.name}</option>)}</select></label>
        <label>Select Computer<select required disabled={!labId} value={form.computer_id} onChange={e => setForm({ ...form, computer_id: e.target.value })}><option value="">Select computer</option>{computers.map(c => <option key={c.id} value={c.id}>{c.pc_code}</option>)}</select></label>
        <label>Problem Category<select required value={form.category} onChange={e => setForm({ ...form, category: e.target.value })}><option value="">Select category</option><option value="software">Software</option><option value="hardware">Hardware</option></select></label>
        <label>Problem Description<textarea required minLength={3} maxLength={1000} rows={4} value={form.description} onChange={e => setForm({ ...form, description: e.target.value })} /></label>
        <div className="complaint-actions"><button className="button button--primary" disabled={busy}>{busy ? 'Submitting…' : 'Submit Complaint'}</button><button type="button" className="button button--quiet" disabled={busy} onClick={() => setForm(null)}>Cancel</button></div>
      </form></GlassPanel>}
    {!privateStudent && <GlassPanel className="complaint-panel">
      <div className="complaint-filters"><label>Category<select value={filters.category} onChange={e => setFilters({ ...filters, category: e.target.value })}><option value="">All</option><option value="software">Software</option><option value="hardware">Hardware</option></select></label>
      <label>Status<select value={filters.status} onChange={e => setFilters({ ...filters, status: e.target.value })}><option value="">All</option><option value="pending">Pending</option><option value="solved">Solved</option></select></label></div>
      {loading && <p role="status">Loading complaints…</p>}
      {!loading && !rows.length && !error && <p>No complaints match these filters.</p>}
      <div className="complaint-list">{rows.map(row => <article key={row.id}>
        <div className="complaint-row"><strong>Complaint #{row.id} · {row.lab_name} · {row.pc_code}</strong><span className={`complaint-status complaint-status--${row.status}`}>{row.status === 'pending' ? 'Pending' : 'Solved'}</span></div>
        <p>{row.description}</p><small>{row.category === 'software' ? 'Software' : 'Hardware'} · Reported {date(row.reported_at)}{row.resolved_at && ` · Resolved ${date(row.resolved_at)}`}</small>
        {role === 'lab_assistant' && row.status === 'pending' && <button className="button button--quiet" onClick={() => { setConfirm(row.id); setError(''); setMessage('') }}>Mark as Solved</button>}
      </article>)}</div>
    </GlassPanel>}
    {confirm && <div className="modal-backdrop" onMouseDown={e => { if (e.target === e.currentTarget && !busy) setConfirm(null) }}><section className="detail-modal" role="alertdialog" aria-modal="true" aria-labelledby="solve-title"><h2 id="solve-title">Mark complaint #{confirm} as solved?</h2><p>Confirm only after the problem has been resolved.</p><div className="complaint-actions"><button className="button button--quiet" disabled={busy} onClick={() => setConfirm(null)}>Cancel</button><button className="button button--primary" disabled={busy} onClick={solve}>Confirm</button></div></section></div>}
  </section>
}

export function LabManagement({ role }) {
  const [grant, setGrant] = useState(null)
  async function studentGrant(id, revoke = false) {
    setGrant(null); setMessage('')
    try {
      const data = await requestJson(`/api/staff/labs/${id}/student-access`, revoke ? { method: 'DELETE' } : { method: 'POST', body: { expires_in_minutes: 60 } })
      if (revoke) setMessage('Student access revoked.')
      else setGrant(data)
    } catch (err) { setMessage(err.message) }
  }
  const [labs, setLabs] = useState([])
  const [lab, setLab] = useState({ lab_code: '', name: '', location: '' })
  const [computer, setComputer] = useState({ lab_id: '', pc_code: '' })
  const [edit, setEdit] = useState(null)
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const refresh = useCallback(() => requestJson('/api/staff/labs').then(setLabs).catch(e => setMessage(e.message)), [])
  useEffect(() => { refresh() }, [refresh])
  async function save(e, kind) {
    e.preventDefault(); if (busy) return
    setBusy(true); setMessage('')
    try {
      if (kind === 'lab') {
        await requestJson('/api/staff/labs', { method: 'POST', body: lab })
        setLab({ lab_code: '', name: '', location: '' })
      } else {
        await requestJson(`/api/staff/labs/${computer.lab_id}/computers`, { method: 'POST', body: { pc_code: computer.pc_code } })
        setComputer({ lab_id: '', pc_code: '' })
      }
      setMessage('Record saved.'); await refresh()
    } catch (err) { setMessage(err.message) } finally { setBusy(false) }
  }
  async function saveEdit(e) {
    e.preventDefault(); if (busy || !edit) return
    setBusy(true); setMessage('')
    try {
      if (edit.kind === 'lab') await requestJson(`/api/staff/labs/${edit.id}`, { method: 'PATCH', body: { name: edit.name, location: edit.location } })
      else await requestJson(`/api/staff/computers/${edit.id}`, { method: 'PATCH', body: { display_name: edit.display_name } })
      setEdit(null); setMessage('Record updated.'); await refresh()
    } catch (err) { setMessage(err.message) } finally { setBusy(false) }
  }
  return <GlassPanel className="complaint-panel"><h1>Manage laboratories and computers</h1>
    {role === 'admin' && <form className="complaint-form" onSubmit={e => save(e, 'lab')}><h2>Add laboratory</h2>
      {Object.entries({ lab_code: 'Lab code', name: 'Lab name', location: 'Location' }).map(([key, label]) =>
        <label key={key}>{label}<input required maxLength={key === 'lab_code' ? 64 : 160} value={lab[key]} onChange={e => setLab({ ...lab, [key]: e.target.value })} /></label>)}
      <button className="button button--primary" disabled={busy}>Add laboratory</button></form>}
    <form className="complaint-form" onSubmit={e => save(e, 'computer')}><h2>Add computer</h2>
      <label>Laboratory<select required value={computer.lab_id} onChange={e => setComputer({ ...computer, lab_id: e.target.value })}><option value="">Select laboratory</option>{labs.map(l => <option value={l.id} key={l.id}>{l.name}</option>)}</select></label>
      <label>Computer code<input required maxLength={32} value={computer.pc_code} onChange={e => setComputer({ ...computer, pc_code: e.target.value })} /></label>
      <button className="button button--primary" disabled={busy}>Add computer</button></form>
    {message && <p role="status">{message}</p>}
    {grant && <div role="status"><p>One-time display. Share only with authorized students in this laboratory.</p><code>{grant.access_code}</code><p>Expires {date(grant.expires_at)}</p><button className="button button--quiet" onClick={() => setGrant(null)}>Hide code</button></div>}
    <h2>Assigned laboratories</h2>{labs.map(l => <div key={l.id}><p>{l.name} · {l.location} <button className="button button--quiet" onClick={() => setEdit({ kind: 'lab', id: l.id, name: l.name, location: l.location })}>Edit lab</button></p>
      {isCloudMode() && role === 'admin' && <div className="complaint-actions"><button className="button button--quiet" onClick={() => studentGrant(l.id)}>Issue student access (1 hour)</button><button className="button button--quiet" onClick={() => studentGrant(l.id, true)}>Revoke student access</button></div>}
      <details><summary>{l.computers.length} computers</summary>{l.computers.map(c => <p key={c.id}>{c.pc_code} <button className="button button--quiet" onClick={() => setEdit({ kind: 'computer', id: c.id, display_name: c.display_name || '' })}>Edit display name</button></p>)}</details>
    </div>)}
    {edit && <form className="complaint-form" onSubmit={saveEdit}><h2>Edit {edit.kind}</h2>
      {edit.kind === 'lab' ? <><label>Lab name<input required value={edit.name} onChange={e => setEdit({ ...edit, name: e.target.value })} /></label>
        <label>Location<input required value={edit.location} onChange={e => setEdit({ ...edit, location: e.target.value })} /></label></>
        : <label>Display name<input maxLength={120} value={edit.display_name} onChange={e => setEdit({ ...edit, display_name: e.target.value })} /></label>}
      <div className="complaint-actions"><button className="button button--primary" disabled={busy}>Save changes</button><button type="button" className="button button--quiet" onClick={() => setEdit(null)}>Cancel</button></div>
    </form>}
  </GlassPanel>
}
