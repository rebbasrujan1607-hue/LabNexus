import { useState } from 'react'
import { GlassPanel } from './GlassPanel.jsx'
import { Icon } from './Icon.jsx'
import { MonitoringResourceHistory, MonitoringResourceVisuals } from './MonitoringResourceVisuals.jsx'
import { MonitoringSoftwareActivity } from './MonitoringSoftwareActivity.jsx'
import { connectionState, formatBytes } from '../services/monitoringMetrics.js'

function LaptopIllustration() {
  return <svg viewBox="0 0 64 48" aria-hidden="true" className="monitoring-laptop-art">
    <defs><linearGradient id="monitoring-screen" x1="0" y1="1" x2="1" y2="0">
      <stop stopColor="#292072" /><stop offset=".55" stopColor="#4963dd" /><stop offset="1" stopColor="#4ea5ef" />
    </linearGradient></defs>
    <rect x="9" y="4" width="46" height="33" rx="3" fill="#151c2d" stroke="#9cabc8" />
    <rect x="12" y="7" width="40" height="27" rx="1" fill="url(#monitoring-screen)" />
    <path d="M12 29c10-9 16 5 27-5 6-6 10-9 13-9v19H12Z" fill="#7662df" opacity=".65" />
    <path d="M3 38h58l-4 4H7Z" fill="#9aa8c0" /><path d="M25 38h14l-2 2H27Z" fill="#62728e" />
  </svg>
}

function elapsed(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return null
  return Math.floor(seconds / 3600) + 'h ' + Math.floor(seconds % 3600 / 60) + 'm'
}

function condition(computer, online) {
  if (!online) return ['Offline', 'Current system condition is unavailable.', 'unknown']
  const checks = computer.diagnostics || []
  if (checks.some(check => !check.is_stale && ['failed', 'warning'].includes(check.result))) {
    return ['Needs attention', 'One or more current checks need attention.', 'attention']
  }
  const required = ['cpu_usage', 'ram_usage', 'disk_space', 'network_connected']
  const complete = required.every(name => checks.some(check => check.check_name === name && !check.is_stale && check.result === 'passed'))
  return complete && computer.status === 'healthy'
    ? ['System healthy', 'All key checks are normal', 'healthy']
    : ['Condition not determined', 'Some key checks are missing or not current.', 'unknown']
}

const diagnosticLabels = {
  cpu_usage: ['CPU usage', 'cpu'], ram_usage: ['RAM usage', 'memory'], disk_space: ['Storage', 'drive'],
  network_connected: ['Network connectivity', 'pulse'], mysql_service: ['MySQL service', 'database'],
  mysql_installed: ['MySQL installed', 'database'], java_installed: ['Java installed', 'code'],
  python_installed: ['Python installed', 'code'], jupyter_installed: ['Jupyter installed', 'layers'],
  pandas_installed: ['Pandas installed', 'box'], browser_available: ['Browser available', 'window'],
}
const priority = check => check.result === 'failed' ? (check.is_stale ? 2 : 0) :
  check.result === 'warning' ? (check.is_stale ? 3 : 1) : check.is_stale ? 5 : check.result === 'passed' ? 4 : 6
const preferred = ['browser_available', 'mysql_installed', 'java_installed', 'python_installed', 'pandas_installed', 'jupyter_installed']
function order(check) {
  const index = preferred.indexOf(check.check_name)
  return priority(check) * 100 + (index < 0 ? 99 : index)
}

function DiagnosticPanel({ computer, online }) {
  const [showAll, setShowAll] = useState(false)
  const checks = [...(computer.diagnostics || [])].sort((a, b) => order(a) - order(b))
  const important = checks.filter(check => ['failed', 'warning'].includes(check.result)).length
  const limit = Math.max(6, important)
  const visible = showAll ? checks : checks.slice(0, limit)
  return <section className="monitoring-diagnostics" aria-label="Additional diagnostics">
    <div className="monitoring-panel-title"><Icon name="diagnostics" size={25} /><div><h3>Additional Diagnostics</h3><p>Key system and environment checks.</p></div>
      <span className="monitoring-diagnostics__source">{checks.length} {checks.length === 1 ? 'check' : 'checks'}</span></div>
    {checks.length ? <div className="monitoring-diagnostic-cards">{visible.map((check, index) => {
      const [label, icon] = diagnosticLabels[check.check_name] || [check.check_name.replaceAll('_', ' '), 'clipboard']
      const result = check.is_stale || !online ? 'stale' : check.result
      const resultLabel = { passed: 'Passed', failed: 'Failed', warning: 'Warning', unsupported: 'Unsupported', unknown: 'Unknown' }[check.result] || 'Unavailable'
      const status = result === 'stale' ? 'Last recorded · ' + resultLabel : resultLabel
      return <details className="monitoring-diagnostic-card" key={check.id ?? index}>
        <summary><span className="monitoring-diagnostic-card__name"><Icon name={icon} size={19} />{label}</span>
          <span className={'monitoring-diagnostic-status monitoring-diagnostic-status--' + result}>{status}</span></summary>
        <div className="monitoring-diagnostic-card__detail">
          <p>{Number.isFinite(check.measured_value) ? 'Measurement: ' + check.measured_value +
            (['cpu_usage', 'ram_usage', 'disk_space'].includes(check.check_name) ? '%' : '') : 'No numeric measurement'}</p>
          <p>{check.checked_at ? new Date(check.checked_at).toLocaleString() : 'Time unavailable'}</p>
          {check.details && <p>{check.details}</p>}
        </div>
      </details>
    })}
      {checks.length > limit && <button className="monitoring-diagnostic-more" type="button" aria-expanded={showAll}
        onClick={() => setShowAll(!showAll)}>{showAll ? 'Show fewer' : '+ ' + (checks.length - limit) + ' more'}</button>}
    </div> : <p className="monitoring-panel-note">No diagnostic data has been received.</p>}
  </section>
}

export function MonitoringDevicePanel({ computer }) {
  const online = connectionState(computer) === 'connected'
  const advanced = online && computer.extended_monitoring_state !== 'disabled' && !computer.advanced?.is_stale ? computer.advanced?.data : null
  const uptime = elapsed(advanced?.uptime_seconds)
  const ram = online ? computer.diagnostics?.find(check => check.check_name === 'ram_usage' && !check.is_stale)?.metric_data?.total_bytes : null
  const hardware = [advanced?.logical_cores && advanced.logical_cores + ' logical cores', ram != null && formatBytes(ram) + ' RAM'].filter(Boolean).join(' · ')
  const os = advanced?.os_version || computer.operating_system || 'OS not reported'
  const [title, description, tone] = condition(computer, online)
  const updated = computer.latest_diagnostic_at || computer.last_seen_at
  return <GlassPanel className="monitoring-device monitoring-device--premium">
    <header className="monitoring-device__header">
      <div className="monitoring-device__identity">
        <span className="monitoring-device__icon"><LaptopIllustration /></span>
        <div><div className="monitoring-device__name"><h2>{computer.display_name || computer.pc_code}</h2>
          <span className={'monitoring-connection monitoring-connection--' + (online ? 'online' : 'offline')} role="status"><i aria-hidden="true" />{online ? 'Online' : 'Offline'}</span>
          <span className="monitoring-os"><Icon name="laptop" size={15} />{os}</span></div>
          <div className="monitoring-device__meta"><span>{computer.lab_name} · {computer.pc_code}</span>
            <span>Uptime: {uptime || 'Not reported'}</span>{hardware && <span>{hardware}</span>}</div>
          {computer.description && <p>{computer.description}</p>}
        </div>
      </div>
      <div className={'monitoring-condition monitoring-condition--' + tone}><Icon name={tone === 'healthy' ? 'check' : 'info'} size={30} />
        <div><strong>{title}</strong><small>{description}</small>
          {updated && <small>Last updated: {new Date(updated).toLocaleString()}</small>}</div></div>
    </header>
    <MonitoringResourceVisuals computer={computer} />
    <MonitoringSoftwareActivity computer={computer} />
    <DiagnosticPanel computer={computer} online={online} />
    <MonitoringResourceHistory computer={computer} />
    <div className="monitoring-device__timestamps"><span>Last heartbeat: {computer.last_seen_at ? new Date(computer.last_seen_at).toLocaleString() : 'Never reported'}</span>
      <span>Last updated: {updated ? new Date(updated).toLocaleString() : 'No report received'}</span></div>
    {online && <p className="monitoring-updated">Current readings refresh every 30 seconds.</p>}
  </GlassPanel>
}
