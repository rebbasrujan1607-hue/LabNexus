import { useState } from 'react'
import { Link } from 'react-router-dom'
import { formatGuidanceTime, guidanceCheckLabel } from '../services/voicePresentation.js'
import { AIAnswer } from './AIAnswer.jsx'

export function Command({ command, environment }) {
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
      setMessage(copied ? 'Copied' : 'Copy unavailable. Select the command to copy it.')
    }
  }
  return <div className="guidance-command">{environment && <small>{environment}</small>}<pre><code>{command}</code></pre>
    <button type="button" className="text-button" onClick={copy}>Copy Command</button><span role="status">{message}</span></div>
}

function ComputerName({ computer }) {
  const label = `${computer.pc_code} · ${computer.lab_name}`
  return computer.is_demo ? <Link to={`/computers/${computer.id}`}>{label}{computer.is_demo ? ' · Sample' : ''}</Link> : <span>{label}</span>
}

function MatchList({ title, items, count, empty }) {
  return <section className="guidance-section"><h3>{title}: {count}</h3>
    {items.length ? <ul>{items.map((item) => <li key={`${item.source}-${item.record_id}`}>
      <ComputerName computer={item.computer} /> · {item.source} #{item.record_id}
      <div>{item.description} · {item.status} · {formatGuidanceTime(item.timestamp)}</div>
    </li>)}</ul> : <p>{empty}</p>}</section>
}

function Observation({ row }) {
  return <li className="guidance-observation">
    <strong>{guidanceCheckLabel(row.check_name)}</strong>
    <span className={`guidance-result guidance-result--${row.result}`}>{row.result}</span>
    {row.freshness === 'stale' && <span className="guidance-result guidance-result--stale">Stale</span>}
    <small>Checked: {formatGuidanceTime(row.checked_at)} · {row.freshness}{row.measured_value != null ? ` · ${row.measured_value}` : ''}</small>
  </li>
}

function TroubleshootingStep({ step, number }) {
  return <li className="guidance-step">
    <h4><span className="guidance-step-number">Step {number}</span> — {step.title}</h4>
    <p>{step.instructions}</p>
    {step.command && <Command command={step.command} environment={step.environment} />}
    {step.admin_required && <p><b>Permission:</b> Administrator or authorized assistant required.</p>}
    {step.expected && <p><b>Expected result:</b> {step.expected}</p>}
    {step.otherwise && <p><b>Next action:</b> {step.otherwise}</p>}
  </li>
}

export function VoiceGuidance({ guidance: g }) {
  if (!g) return null
  const showStatus = Boolean(g.status_scope && g.status)
  const similar = g.request_types.includes('Similar problems')
  const history = g.request_types.includes('Historical solutions')
  return <div className="voice-guidance">
    {!g.assistant_answer && <section className="guidance-section"><h3>{g.reported_problem ? 'Identified problem' : 'Request summary'}</h3>
      <p>{g.request_types.join(' · ')}{g.application ? ` · ${g.application}` : ''}</p>
      {g.computer && <ComputerName computer={g.computer} />}
      {g.reported_problem && <p>{g.reported_problem}</p>}
      {g.limitations.map((note) => <p key={note}>{note}</p>)}
    </section>}
    {showStatus && <section className="guidance-section"><h3>{g.status_scope === 'checks' ? 'Requested monitoring checks' : 'Computer status'}</h3>
      <p><ComputerName computer={g.status.computer} />{g.status.computer.is_demo ? ' · Fictional sample' : ''}
        {g.status_scope === 'full' && ` · ${g.status.connection} · Health: ${g.status.health}`}</p>
      <p>Last updated: {formatGuidanceTime(g.status.latest_observation)}</p>
      {g.status_scope === 'full' && <p>Last heartbeat: {formatGuidanceTime(g.status.last_heartbeat)}</p>}
      {g.status_scope === 'checks' && !g.requested_checks.length && <p>No supported monitoring check is available for this component.</p>}
      {g.status.observations.length ? <ul className="guidance-observations">{g.status.observations.map((o) => <Observation key={o.check_name} row={o} />)}</ul> : <p>No diagnostic observations available.</p>}
      {g.status.missing_checks.length > 0 && <div><b>Not available</b><ul>{g.status.missing_checks.map((name) => <li key={name}>{guidanceCheckLabel(name)}</li>)}</ul></div>}
      {g.status.open_issues.length > 0 && <><h4>Unresolved reports and pending complaints</h4><ul>{g.status.open_issues.map((x) => <li key={`${x.source}-${x.record_id}`}>{x.source} #{x.record_id} · {x.description} · {x.status} · {formatGuidanceTime(x.timestamp)}</li>)}</ul></>}
    </section>}
    {g.diagnostic_findings.length > 0 && <section className="guidance-section"><h3>Relevant diagnostic findings</h3>
      {g.computer?.is_demo && <small>Fictional sample checks</small>}
      <ul className="guidance-observations">{g.diagnostic_findings.map((o) => <Observation key={o.check_name} row={o} />)}</ul></section>}
    {g.readiness && <section className="guidance-section"><h3>Examination readiness</h3>
      <p>{g.readiness.profile} · {g.readiness.status} · {g.readiness.checks_passed}/{g.readiness.checks_required} checks passed</p>
      <p>{g.readiness.main_issue}</p><small>Based on stored sample checks.</small></section>}
    {g.assistant_answer && <AIAnswer text={g.assistant_answer} />}
    {g.assistant_answer && g.limitations.length > 0 && <section className="guidance-section"><h3>LabNexus records</h3>
      {g.limitations.map((note) => <p key={note}>{note}</p>)}</section>}
    {g.possible_causes.length > 0 && <section className="guidance-section"><h3>Possible causes to check</h3>
      <ul>{g.possible_causes.map((cause) => <li key={cause}>{cause}</li>)}</ul></section>}
    {g.steps.length > 0 && <section className="guidance-section"><h3>Troubleshooting Instructions</h3>
      <small>{g.troubleshooting_source === 'groq' ? 'Groq action selection · Review before acting' : g.troubleshooting_source === 'gemini' ? 'Gemini suggestions · Review before acting' : 'Local troubleshooting rules'}</small>
      {g.troubleshooting_notice && <p role="status">{g.troubleshooting_notice}</p>}
      <ol className="guidance-steps">{g.steps.map((step, index) => <TroubleshootingStep key={index} step={step} number={index + 1} />)}</ol></section>}
    {similar && (g.similar_search_available ? <>
      <MatchList title="Other currently affected computers" items={g.current} count={g.current_computers}
        empty="No matching unresolved problems were found on other authorized computers." />
    </> : <section className="guidance-section"><h3>Similar problems</h3><p>Describe the specific symptom or refer to a previous request to search for equivalent problems.</p></section>)}
    {(g.historical.length > 0 || history) && <MatchList title="Previously affected computers" items={g.historical} count={g.historical_computers}
        empty="No matching historical incidents were found." />}
    {(g.solutions.length > 0 || history) && <section className="guidance-section"><h3>Verified historical solutions</h3>
      {g.solutions.length ? <><p>Previously verified repairs do not establish the current cause.</p>
      {g.solutions.map((s) => <article key={s.id}><strong>{s.problem}</strong><p>{s.solution}</p>
        <small>Knowledge #{s.id} · Repair #{s.repair_id} · {s.computer.is_demo ? <Link to={`/faults/${s.fault_id}`}>Fault #{s.fault_id}</Link> : `Fault #${s.fault_id}`} · {formatGuidanceTime(s.verified_at)}</small>
        <div><ComputerName computer={s.computer} /> · {s.relevance}</div></article>)}</> : <p>No matching verified solutions were found.</p>}
    </section>}
    {g.steps.length > 0 && <p className="helper-note">If these checks are inconclusive or changes need elevated access, contact an authorized lab assistant.</p>}
  </div>
}
