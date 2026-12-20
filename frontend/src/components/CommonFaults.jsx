import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { requestJson } from '../services/api.js'
import { solveComplaint } from '../services/complaints.js'
import { commonFaultQuery, commonFaultDraft } from '../services/commonFaults.js'
import { Icon } from './Icon.jsx'

const endpoint = '/api/monitoring/common-faults'
const categories = ['database', 'software', 'hardware', 'resource', 'connectivity', 'unclassified']
const date = value => value ? new Date(value).toLocaleString() : 'Unavailable'
const label = value => value ? value[0].toUpperCase() + value.slice(1) : ''

function GroupDetails({ id, revision, role, onChanged }) {
  const [state, setState] = useState({ loading: true })
  const [message, setMessage] = useState('')
  const [pending, setPending] = useState(null)
  const [busy, setBusy] = useState(false)
  const [moreBusy, setMoreBusy] = useState(false)
  const epoch = useRef(0)
  useEffect(() => {
    let active = true
    epoch.current += 1
    setMoreBusy(false)
    requestJson(endpoint + '/' + id).then(data => { if (active) setState({ data }) })
      .catch(error => { if (active) setState({ error: error.message }) })
    return () => { active = false; epoch.current += 1 }
  }, [id, revision])
  async function loadMore() {
    const version = epoch.current
    const offset = state.data.next_offset
    setMoreBusy(true)
    try {
      const data = await requestJson(endpoint + '/' + id + '?offset=' + offset)
      if (epoch.current === version) setState(old => ({ data: { ...data, computers: [...old.data.computers, ...data.computers] } }))
    } catch (error) {
      if (epoch.current === version) setMessage(error.message)
    } finally { if (epoch.current === version) setMoreBusy(false) }
  }
  async function solve() {
    setBusy(true)
    try {
      await solveComplaint(pending)
      setPending(null); setMessage('Complaint marked as solved.'); onChanged()
    } catch (error) { setMessage(error.message); setPending(null) }
    finally { setBusy(false) }
  }
  if (state.loading) return <p role="status">Loading evidence…</p>
  if (state.error) return <p role="alert">{state.error}</p>
  const group = state.data
  if (!group) return null
  return <div className="common-evidence">
    {message && <p role="status">{message}</p>}
    {group.computers.map(computer => <section key={computer.id} className="common-computer">
      <div className="common-row"><Link to={'/computers/' + computer.id}><Icon name="computer" size={16} /> {computer.code}</Link>
        <span className="common-tag">Connection: {label(computer.connection)}</span></div>
      {computer.evidence.map((entry, index) => <div className="common-entry" key={entry.source + ':' + (entry.reference ?? index)}>
        <div className="common-row"><strong>{label(entry.source)}</strong><span>{date(entry.occurred_at)}</span></div>
        <p>{entry.description}</p><small>Status: {label(entry.status)}{entry.reference != null && ' · Reference #' + entry.reference}</small>
        {entry.source === 'fault report' && group.is_demo && <Link className="common-inline" to={'/faults/' + entry.reference}>Open fault report</Link>}
        {entry.source === 'student complaint' && role === 'lab_assistant' && (pending === entry.reference
          ? <div className="common-row"><span>Confirm this individual complaint was resolved?</span>
            <button className="button button--quiet" disabled={busy} onClick={() => setPending(null)}>Cancel</button>
            <button className="button button--primary" disabled={busy} onClick={solve}>Confirm resolution</button></div>
          : <button className="button button--quiet" onClick={() => { setPending(entry.reference); setMessage('') }}>Resolve this complaint</button>)}
      </div>)}
    </section>)}
    {group.next_offset != null && <button className="button button--quiet" disabled={moreBusy} onClick={loadMore}>
      {moreBusy ? 'Loading…' : 'Show more computers'}</button>}
    {!!group.history.length && <details className="common-history"><summary>Related resolved records</summary>
      {group.history.map(item => <p key={item.source + item.reference}>{label(item.source)} #{item.reference} · {date(item.resolved_at)} · {item.description}</p>)}
      <small>Recent matching records only; a similar symptom does not establish the same cause.</small></details>}
    <Link className="button button--light" to="/assistant" state={{ symptomDraft: commonFaultDraft(group.title) }}>
      <Icon name="spark" size={16} /> Open editable assistant draft
    </Link>
  </div>
}

export function CommonFaults({ role }) {
  const [search, setSearch] = useState('')
  const [category, setCategory] = useState('')
  const [lab, setLab] = useState('')
  const [scope, setScope] = useState('')
  const [labs, setLabs] = useState([])
  const [page, setPage] = useState(1)
  const [expanded, setExpanded] = useState(new Set())
  const [revision, setRevision] = useState(0)
  const [state, setState] = useState({ loading: true })
  useEffect(() => {
    let active = true
    requestJson('/api/complaints/labs').then(data => { if (active) setLabs(data) }).catch(() => {})
    return () => { active = false }
  }, [])
  useEffect(() => {
    let active = true
    const load = () => {
      const params = commonFaultQuery({ page, search, category, lab, scope })
      requestJson(endpoint + '?' + params).then(data => { if (active) setState({ data }) })
        .catch(error => { if (active) setState({ error: error.message }) })
    }
    const delay = setTimeout(load, 200)
    const timer = setInterval(load, 30000)
    return () => { active = false; clearTimeout(delay); clearInterval(timer) }
  }, [search, category, lab, scope, page, revision])
  function toggle(id) {
    setExpanded(previous => { const next = new Set(previous); if (next.has(id)) next.delete(id); else next.add(id); return next })
  }
  const data = state.data
  return <>
    <div className="page-heading"><div><p className="eyebrow">MAINTENANCE</p><h1>Common faults</h1>
      <p className="page-description">Compare reported symptoms and supported monitoring conditions across your laboratories.</p></div></div>
    {data && <div className="common-summary">
      {[['Total computers', data.summary.total_computers], ['Affected computers', data.summary.affected_computers],
        ['Active common groups', data.summary.common_groups]].map(([title, value]) =>
        <div className="glass-panel common-metric" key={title}><span>{title}</span><strong>{value}</strong></div>)}
    </div>}
    <div className="glass-panel common-panel">
      <div className="common-filters">
        <label>Search<input type="search" placeholder="Fault, software or computer" value={search} onChange={e => { setSearch(e.target.value); setPage(1) }} /></label>
        <label>Category<select value={category} onChange={e => { setCategory(e.target.value); setPage(1) }}>
          <option value="">All categories</option>{categories.map(c => <option key={c} value={c}>{label(c)}</option>)}</select></label>
        <label>Laboratory<select value={lab} onChange={e => { setLab(e.target.value); setPage(1) }}>
          <option value="">All authorized labs</option>{labs.map(l => <option key={l.id} value={l.id}>{l.name}</option>)}</select></label>
        <label>Record scope<select value={scope} onChange={e => { setScope(e.target.value); setPage(1) }}>
          <option value="">All records</option><option value="real">Local records</option><option value="sample">Sample records</option>
        </select></label>
      </div>
      {data?.sample_computers > 0 && <p className="common-note">The summary includes {data.sample_computers} sample computer{data.sample_computers === 1 ? '' : 's'}.</p>}
      <p className="common-note"><Icon name="info" size={16} /> Similar symptoms do not establish a shared cause. Reports remain open until individually resolved.</p>
      {data && !data.monitoring_access && <p className="common-note">Monitoring evidence requires a <Link to="/monitoring">monitoring operator session</Link>.</p>}
      {state.loading && <p role="status">Loading common faults…</p>}
      {state.error && <p role="alert">{state.error} <button className="button button--quiet" onClick={() => setRevision(r => r + 1)}>Retry</button></p>}
      {data && !data.groups.length && <p role="status">No matching fault records or supported conditions.</p>}
      {data?.groups.map(group => <article className="common-group" key={group.id}>
        <button className="common-group__toggle" aria-expanded={expanded.has(group.id)} onClick={() => toggle(group.id)}>
          <span><strong>{group.title}</strong><small>{group.lab_name} · {label(group.category)} · {group.is_demo ? 'Sample records' : 'Local records'}</small>
            <small>Sources: {group.sources.map(label).join(', ')}</small></span>
          <span className="common-tag">{group.state === 'common' ? group.computer_count + ' computers' : 'Individual'}</span>
          <Icon name="chevron-right" size={16} />
        </button>
        <p className="common-times">First active evidence {date(group.first_occurrence)} · Latest {date(group.last_occurrence)}</p>
        {expanded.has(group.id) && <GroupDetails id={group.id} revision={revision} role={role} onChanged={() => setRevision(r => r + 1)} />}
      </article>)}
      {data && data.total > 30 && <div className="common-row">
        <button className="button button--quiet" disabled={page <= 1} onClick={() => setPage(p => p - 1)}>Previous</button>
        <span>Page {page} of {Math.ceil(data.total / 30)}</span>
        <button className="button button--quiet" disabled={page * 30 >= data.total} onClick={() => setPage(p => p + 1)}>Next</button>
      </div>}
    </div>
  </>
}
