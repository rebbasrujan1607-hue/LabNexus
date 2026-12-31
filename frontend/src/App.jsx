import { memo, useCallback, useEffect, useId, useLayoutEffect, useMemo, useReducer, useRef, useState } from 'react'
import { Link, Navigate, NavLink, Route, Routes, useLocation, useNavigate, useParams } from 'react-router-dom'
import { selectWorkspace, isCloudMode, checkExamReadiness, createMonitoringSession, createVoiceFault, createVoiceRepair, deleteMonitoringDevice, deleteMonitoringSession, getAnalytics, getComputerQrCode, getHealth, getMonitoringSession, getMonitoringStatus, getRegisteredMonitoringDevices, getVoiceStatus, interpretVoiceText, requestJson, revokeMonitoringDevice, searchSolutions, updateMonitoringDevice, verifyVoiceRepair } from './services/api.js'
import { hasReadOnlyGuidance, isVoiceMutationIntent, shouldShowComputerClarification, shouldShowVoiceInformationalResponse } from './services/voicePresentation.js'
import frontendPackage from '../package.json'
import { VoiceGuidance } from './components/VoiceGuidance.jsx'
import { CommonFaults } from './components/CommonFaults.jsx'
import { GlassPanel } from './components/GlassPanel.jsx'
import { Icon } from './components/Icon.jsx'
import { MonitoringDevicePanel } from './components/MonitoringDevicePanel.jsx'
import { downloadExistingAgentSetup, downloadRotatedAgentSetup, MonitoringDeviceOnboarding } from './components/MonitoringDeviceOnboarding.jsx'
import { connectionState } from './services/monitoringMetrics.js'
import { initialMonitoringSession, monitoringSessionReducer } from './services/monitoringSession.js'
import { initialMonitoringDirectory, monitoringDirectoryReducer, pollVisible, sortMonitoringDevices } from './services/monitoringDirectory.js'
import { LOCAL_MONITORING_NOTICE, PUBLIC_DEMO_NOTICE, resolvePreviewMode } from './services/previewMode.js'
import { StudentComplaints, StaffLogin, StaffManagement, LabManagement } from './components/StudentComplaints.jsx'
import { getStaffSession, signOutStaff } from './services/complaints.js'
import { applyTheme, getInitialTheme } from './services/theme.js'
import { clearExpiredGroqConsent, useGroqConsent } from './services/useGroqConsent.js'
import { buildVoiceRequest, isCompatibleVoiceStatus } from './services/voiceRequest.js'

const { publicDemo: isPublicDemo, hostedPreview: isHostedPreview } = resolvePreviewMode(import.meta.env)

const navGroups = [
  { label: 'Workspace', items: [
    { label: 'Overview', path: '/', icon: 'grid' },
    { label: 'Voice assistant', path: '/assistant', icon: 'spark' },
    { label: 'Laboratories', path: '/labs', icon: 'building' },
    { label: 'Computers', path: '/computers', icon: 'computer' },
    { label: 'Monitoring pilot', path: '/monitoring', icon: 'activity' },
  ] },
  { label: 'Maintenance', items: [
    { label: 'Common faults', path: '/common-faults', icon: 'activity' },
    { label: 'Fault reports', path: '/faults', icon: 'alert' },
    { label: 'Repair history', path: '/repairs', icon: 'wrench' },
    { label: 'Knowledge base', path: '/knowledge', icon: 'book' },
  ] },
  { label: 'Planning', items: [
    { label: 'Exam readiness', path: '/exams', icon: 'check' },
    { label: 'Analytics', path: '/analytics', icon: 'chart' },
    { label: 'Settings', path: '/settings', icon: 'settings' },
  ] },
]

const demoPages = new Set(['/', '/labs', '/computers', '/faults', '/repairs', '/exams'])
const demoNav = navGroups.map(group => ({ ...group, items: group.items.filter(item => demoPages.has(item.path)) }))
const pageNames = Object.fromEntries(navGroups.flatMap((group) => group.items.map((item) => [item.path, item.label])))

function StatusPill({ value }) {
  const state = String(value || 'unknown').toLowerCase().replaceAll('_', '-')
  return <span className={`status-pill status-pill--${state}`}><span className="status-pill__dot" />{String(value || 'unknown').replaceAll('_', ' ')}</span>
}

function PageHeading({ eyebrow, title, description, action }) {
  return <div className="page-heading"><div><p className="eyebrow">{eyebrow}</p><h1>{title}</h1><p className="page-description">{description}</p></div>{action && <div className="heading-action">{action}</div>}</div>
}

function ErrorState({ error, retry }) {
  if (!error) return null
  return <div className="inline-error" role="alert"><Icon name="alert" size={17} /><span>{error}</span>{retry && <button className="text-button" onClick={retry}>Try again</button>}</div>
}

function announceMonitoringDeviceDeletion(device, message) {
  if (typeof BroadcastChannel === 'undefined') return
  const channel = new BroadcastChannel('labnexus-monitoring-session')
  channel.postMessage({ type: 'device_deleted', computer_id: device.computer_id, message })
  channel.close()
}

function LoadingState({ label = 'Loading live LabNexus data…' }) {
  return <div className="loading-state" role="status"><span className="loading-spinner" />{label}</div>
}

function EmptyState({ title, detail }) {
  return <div className="empty-state"><span className="empty-state__icon"><Icon name="inbox" size={21} /></span><strong>{title}</strong><span>{detail}</span></div>
}

function DeleteMonitoringDeviceButton({ device, onDeleted }) {
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const dialogId = useId()
  const deviceName = device.display_name || device.pc_code
  const confirmDelete = async () => {
    setBusy(true); setError('')
    try {
      await deleteMonitoringDevice(device.computer_id)
      setOpen(false)
      await onDeleted?.(device)
    } catch (failure) { setError(failure.message) } finally { setBusy(false) }
  }
  return <>
    <button type="button" className="monitoring-delete-button" aria-label={`Delete device ${deviceName}`} title={`Delete ${deviceName}`} onClick={(event) => { event.stopPropagation(); setError(''); setOpen(true) }}><Icon name="trash" size={17} />Delete Device</button>
    {open && <div className="modal-backdrop monitoring-delete-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget && !busy) setOpen(false) }}><section className="detail-modal monitoring-delete-dialog" role="alertdialog" aria-modal="true" aria-labelledby={`${dialogId}-title`} aria-describedby={`${dialogId}-description`}>
      <span className="monitoring-delete-dialog__icon"><Icon name="trash" size={20} /></span><h2 id={`${dialogId}-title`}>Delete device?</h2><p id={`${dialogId}-description`}>Remove <strong>{deviceName}</strong> from the active monitoring registry? Its agent credentials and unused setup codes will be revoked. Historical faults and repairs will be retained.</p>
      {error && <p className="monitoring-delete-dialog__error" role="alert">{error}</p>}
      <div className="monitoring-delete-dialog__actions"><button type="button" className="button button--quiet" onClick={() => setOpen(false)} disabled={busy}>Cancel</button><button type="button" className="button button--danger" onClick={confirmDelete} disabled={busy}>{busy ? 'Deleting…' : 'Delete Device'}</button></div>
    </section></div>}
  </>
}

function SolutionMatchCard({ match, compact = false }) {
  const category = match.match_category?.replaceAll('_', ' ') || 'verified repair'
  const location = {
    same_computer: 'Same computer history',
    same_laboratory: 'Another computer · same lab',
    another_laboratory: 'Cross-laboratory history',
    unspecified: 'Institutional history',
  }[match.source_location] || 'Institutional history'
  const diagnostics = match.diagnostic_compatibility || {}
  return <article className={`solution-match-card ${compact ? 'solution-match-card--compact' : ''}`}>
    <div className="solution-match-card__top"><span className="solution-match-card__application">{match.application || 'General'} · {location}</span><StatusPill value={category} /></div>
    <h3>{match.problem_title}</h3>
    {!compact && <p className="solution-match-card__symptoms">Historical symptoms: {match.symptoms}</p>}
    <div className="solution-block"><span>VERIFIED REPAIR</span><p>{match.solution}</p></div>
    <p className="solution-match-card__why"><strong>Why this matched:</strong> {match.match_explanation}</p>
    <details className="solution-match-card__details"><summary>Diagnostic compatibility and applicability</summary><p className="solution-match-card__diagnostics"><strong>Current diagnostics:</strong> {String(diagnostics.status || 'insufficient_evidence').replaceAll('_', ' ')}{diagnostics.supporting_evidence?.length > 0 && ` · ${diagnostics.supporting_evidence.map((item) => `${item.check_name.replaceAll('_', ' ')} ${item.result} (${item.data_source})`).join(', ')}`}{diagnostics.conflicting_evidence?.length > 0 && ` · ${diagnostics.conflicting_evidence.map((item) => `${item.check_name.replaceAll('_', ' ')} ${item.result} (${item.data_source})`).join(', ')}`}</p>{diagnostics.missing_information?.map((item) => <p className="solution-match-card__diagnostics" key={item}>{item}</p>)}{match.applicability_limitations?.length > 0 && <ul className="solution-match-card__limitations">{match.applicability_limitations.map((item) => <li key={item}>{item}</li>)}</ul>}</details>
    <div className="source-row"><span className="source-avatar">{match.source_pc_code.replace('PC-', '')}</span><span><strong>{match.source_pc_code}</strong><small>{match.source_lab.name} · verified by {match.verified_by.name}</small></span><time>{new Date(match.verified_at).toLocaleDateString()}</time></div>
    <p className="solution-match-card__evidence">Verification evidence: {match.verification_details}</p>
    <div className="solution-match-card__links"><Link to={`/knowledge/${match.id}`}>View knowledge entry <Icon name="arrow-right" size={13} /></Link><Link to={`/computers/${match.source_computer_id}`}>Source computer</Link><Link to={`/faults/${match.associated_fault_id}`}>Fault #{match.associated_fault_id}</Link></div>
    {match.is_demo && <span className="sample-label">Illustrative demonstration record</span>}
  </article>
}

export function AppShell({ demo, onSwitch, health, actor, users, setActor, staff, onLogout, theme, onThemeToggle, isolatedFullDemo, children }) {
  const [collapsed, setCollapsed] = useState(false)
  const [mobileOpen, setMobileOpen] = useState(false)
  const location = useLocation()
  const navigate = useNavigate()
  const isMonitoringPilot = location.pathname === '/monitoring' || location.pathname.startsWith('/monitoring/')
  const monitoringDetail = location.pathname.startsWith('/monitoring/')
  const pageTitle = monitoringDetail ? 'Device details' : pageNames[location.pathname] || (location.pathname.startsWith('/computers/') ? 'Computer details' : isMonitoringPilot ? 'Computer monitoring' : 'LabNexus')
  return <div className={`app-frame ${collapsed ? 'app-frame--collapsed' : ''} ${monitoringDetail ? 'app-frame--monitoring-detail' : ''}`}>
    <button className="mobile-menu-button glass" aria-label={mobileOpen ? 'Close navigation' : 'Open navigation'} aria-expanded={mobileOpen} onClick={() => setMobileOpen((open) => !open)}><Icon name={mobileOpen ? 'close' : 'menu'} /></button>
    {mobileOpen && <button className="nav-scrim" aria-label="Close navigation" onClick={() => setMobileOpen(false)} />}
    <aside className={`sidebar glass ${mobileOpen ? 'sidebar--mobile-open' : ''}`} aria-label="Main navigation">
      <div className="sidebar-brand-row"><button className="brand" onClick={() => navigate(!isHostedPreview && !staff ? '/complaints' : '/')} aria-label="LabNexus home"><span className="brand-mark"><Icon name="nexus" size={19} /></span><span className="brand-name">LabNexus</span></button><button className="collapse-button" onClick={() => setCollapsed((value) => !value)} aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}><Icon name="chevrons" size={17} /></button></div>
      <div className="sidebar-label">CAMPUS OPERATIONS</div>
      <nav className="sidebar-nav">{(demo ? demoNav : isHostedPreview ? navGroups.map(group => ({ ...group, items: group.items.filter(item => item.path !== '/common-faults') })) : staff
        ? [...navGroups, { label: 'Student services', items: [{ label: 'Student Complaints', path: '/complaints', icon: 'alert' }, ...(staff.role === 'admin' ? [{ label: 'Manage users', path: '/staff/users', icon: 'user' }] : []), ...(['admin', 'lab_assistant'].includes(staff.role) ? [{ label: 'Manage labs', path: '/staff/labs', icon: 'building' }] : [])] }]
        : [{ label: 'Student services', items: [{ label: 'Student Complaints', path: '/complaints', icon: 'alert' }] }]).map((group) => <div className="nav-group" key={group.label}><p className="nav-group-label">{group.label}</p>{group.items.map((item) => <NavLink key={item.path} to={item.path} end={item.path === '/'} title={collapsed ? item.label : undefined} aria-label={item.label} onClick={() => setMobileOpen(false)} className={({ isActive }) => `nav-link ${isActive ? 'nav-link--active' : ''}`}><Icon name={item.icon} size={18} /><span>{item.label}</span>{item.path === '/assistant' && <span className="nav-link__spark" aria-hidden="true">✦</span>}</NavLink>)}</div>)}</nav>
      <div className="sidebar-bottom"><div className="education-note"><span className="education-note__icon"><Icon name="heart" size={16} /></span><div><strong>Learning without barriers</strong><span>Inclusive Education</span></div></div><div className="sidebar-version">LABNEXUS · v{frontendPackage.version}</div></div>
    </aside>
    <div className="main-column">
      <header className="topbar glass">
        <div className="breadcrumbs">{monitoringDetail ? <Link to="/monitoring">Monitoring pilot</Link> : <span>LabNexus</span>}<Icon name="chevron-right" size={14} /><strong>{pageTitle}</strong></div>
        <div className="topbar-actions">
          {(staff || isHostedPreview) && <><span className="data-scope-badge" title={demo ? 'Read-only fictional records' : staff?.runtime_mode === 'cloud' ? 'Authorized institutional records' : isMonitoringPilot ? 'Separate access-controlled real agent monitoring pilot' : 'This local evaluation uses fictional demonstration records'}><Icon name={isMonitoringPilot ? 'shield' : 'info'} size={13} />{demo ? 'Demo data' : staff?.runtime_mode === 'cloud' ? 'Institutional data' : isMonitoringPilot ? 'Monitoring pilot' : 'Demo data'}</span>
          <div className="connection-indicator" role="status"><span className={`connection-dot connection-dot--${health.state}`} /><span>{health.label}</span></div></>}
          {!isHostedPreview && (staff
            ? <><span className="staff-role-label">{staff.role === 'faculty' ? 'Lab Faculty' : staff.role === 'lab_assistant' ? 'Lab Assistant' : 'Admin'}</span><button className="button button--quiet" onClick={onLogout}>Sign out</button></>
            : <Link className="button button--quiet" to="/staff/sign-in">Staff sign in</Link>)}
          <button className="theme-toggle" type="button" onClick={onThemeToggle} aria-pressed={theme === 'dark'} aria-label={`${theme === 'dark' ? 'Dark' : 'Light'} mode is active. Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`} title={`${theme === 'dark' ? 'Dark' : 'Light'} mode · switch to ${theme === 'dark' ? 'light' : 'dark'} mode`}>
            <Icon name={theme === 'dark' ? 'moon' : 'sun'} size={16} />
            <span>{theme === 'dark' ? 'Dark' : 'Light'}</span>
          </button>
        </div>
      </header>
      {isPublicDemo && <div className="preview-notice" role="note"><Icon name="info" size={16} /><span>{PUBLIC_DEMO_NOTICE}</span></div>}
      {isolatedFullDemo && <div className="preview-notice" role="note"><Icon name="info" size={16} /><span><strong>Isolated local demonstration.</strong> All records are fictional. Groq is optional and requires your consent.</span></div>}
      {!isPublicDemo && isHostedPreview && <div className="preview-notice" role="note"><Icon name="shield" size={16} /><span><strong>Protected demonstration preview.</strong> This instance uses fictional sample records. Database-changing actions, AI provider requests, and real-device monitoring are disabled.</span></div>}
      {staff?.runtime_mode === 'cloud' && staff.role === 'admin' && (
        <div className="preview-notice" role="group" aria-label="Workspace">
          {['live', 'demo'].map(value => {
            const selected = demo === (value === 'demo')
            return <button key={value} type="button" aria-pressed={selected}
              className={selected ? 'button button--primary' : 'button button--quiet'}
              onClick={() => !selected && onSwitch(value)}>{value === 'demo' ? 'Demo' : 'Live'}</button>
          })}
          <span role="status">{demo ? 'Fictional records · Read-only' : 'Institutional records'}</span>
        </div>
      )}
      <main className="main-content" key={demo ? 'demo' : 'default'}>{children}</main>
      <footer className="app-footer"><span>LabNexus · CodeFlow</span><span>Wispr Flow × Scaler · Inclusive Education</span></footer>
    </div>
  </div>
}

function useResource(path, deps = []) {
  const [state, setState] = useState({ data: null, loading: true, error: '' })
  const refresh = useCallback(async () => {
    setState((current) => ({ ...current, loading: true, error: '' }))
    try { setState({ data: await requestJson(path), loading: false, error: '' }) }
    catch (error) { setState({ data: null, loading: false, error: error.message }) }
  // Path and explicitly supplied dependencies define when to refresh.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, ...deps])
  useEffect(() => { refresh() }, [refresh])
  return { ...state, refresh }
}

function MetricCard({ label, value, icon, note, tone = 'purple' }) {
  return <GlassPanel className={`metric-card metric-card--${tone}`}><div className="metric-card__top"><span>{label}</span><span className="metric-icon"><Icon name={icon} size={18} /></span></div><div className="metric-value">{value ?? '—'}</div><div className="metric-note">{note}</div></GlassPanel>
}

function DashboardPage({ demo }) {
  const { data, loading, error, refresh } = useResource('/api/dashboard')
  useEffect(() => {
    const handleDataChanged = () => refresh()
    window.addEventListener('labnexus:data-changed', handleDataChanged)
    return () => window.removeEventListener('labnexus:data-changed', handleDataChanged)
  }, [refresh])
  const activity = useMemo(() => (data?.recent_faults || []).slice(0, 5), [data])
  const distribution = [
    ['Healthy', data?.healthy_computers || 0, 'healthy'],
    ['Attention', data?.computers_requiring_attention || 0, 'attention'],
    ['Critical', data?.critical_computers || 0, 'critical'],
    ['Offline', data?.offline_computers || 0, 'offline'],
    ['Unchecked', data?.unchecked_computers || 0, 'unchecked'],
  ]
  const total = data?.total_computers || 0
  let accumulated = 0
  const ringSegments = distribution.map(([, value, tone]) => {
    const colors = { healthy: 'var(--chart-healthy)', attention: 'var(--chart-attention)', critical: 'var(--chart-critical)', offline: 'var(--chart-offline)', unchecked: 'var(--chart-unchecked)' }
    const start = total ? accumulated / total * 100 : 0
    accumulated += value
    const end = total ? accumulated / total * 100 : 100
    return `${colors[tone]} ${start}% ${end}%`
  }).join(', ')
  const chartDescription = `Computer distribution: ${distribution.map(([label, value]) => `${label} ${value}`).join(', ')}. Counts are derived from registered records.`
  return <>
    <PageHeading eyebrow="CAMPUS OVERVIEW" title="Good day, team" description={demo ? "Explore fictional laboratories and maintenance history." : "A live view of available laboratory records, reported issues, and recent maintenance."} action={!demo && <Link className="button button--primary" to="/assistant"><Icon name="spark" size={16} /> Open voice workspace</Link>} />
    {loading && <LoadingState />}{!loading && <ErrorState error={error} retry={refresh} />}
    {data && <>
      <div className="demo-banner"><span className="demo-banner__mark"><Icon name="info" size={16} /></span><span><strong>{data.is_demo ? "Demonstration data" : "Institutional records"}</strong> · {data.is_demo ? "These fictional sample records are illustrative, not live monitoring results." : "Authorized stored records; cloud agent reporting remains disabled."}</span><span className="demo-banner__scope">{data.data_scope}</span></div>
      <section className="metric-grid" aria-label="Lab health summary">
        <MetricCard label="Laboratories" value={data.total_laboratories} icon="building" note={data.is_demo ? "Registered in this demo" : "Authorized laboratories"} tone="blue" />
        <MetricCard label="Computers" value={data.total_computers} icon="computer" note={`${data.healthy_computers} currently recorded healthy`} tone="purple" />
        <MetricCard label="Open faults" value={data.open_faults} icon="alert" note={`${data.in_progress_faults} in progress · ${data.escalated_faults} escalated`} tone="amber" />
        <MetricCard label="Verified repairs" value={data.verified_repairs} icon="check" note={`${data.knowledge_base_entries} verified knowledge entries`} tone="green" />
      </section>
      <section className="dashboard-grid">
        <GlassPanel className="distribution-panel"><div className="panel-heading"><div><p className="panel-kicker">COMPUTER HEALTH</p><h2>Status distribution</h2></div><Link to="/computers" className="subtle-link">View computers <Icon name="arrow-right" size={14} /></Link></div>
          <div className="distribution-layout"><div className="health-ring-wrap"><div className="health-ring" style={{ background: `conic-gradient(${ringSegments})` }} role="img" aria-label={chartDescription}><div className="health-ring__center"><strong>{total}</strong><span>computers</span></div></div><div className="ring-caption">Recorded status<br /><span>from demo diagnostics</span></div></div><div className="distribution-legend">{distribution.map(([label, value, tone]) => <div className="legend-row" key={label}><span className={`legend-dot legend-dot--${tone}`} /><span>{label}</span><strong>{value}</strong><span className="legend-percent">{total ? Math.round(value / total * 100) : 0}%</span></div>)}</div></div>
        </GlassPanel>
        <GlassPanel className="activity-panel"><div className="panel-heading"><div><p className="panel-kicker">MAINTENANCE</p><h2>Recent fault reports</h2></div><Link to="/faults" className="icon-link" aria-label="View all fault reports"><Icon name="arrow-right" /></Link></div>
          {activity.length ? <div className="activity-list">{activity.map((fault) => <Link to="/faults" className="activity-item" key={fault.id}><span className="activity-icon"><Icon name="alert" size={16} /></span><span className="activity-copy"><strong>{fault.title}</strong><small>{fault.lab.name} · {fault.pc_code}</small></span><StatusPill value={fault.status} /></Link>)}</div> : <EmptyState title="No recent fault activity" detail="No fault reports are available in this data scope." />}
          <Link className="panel-footer-link" to="/faults">Open fault reports <Icon name="arrow-right" size={14} /></Link>
          <div className="activity-subheading"><span>Recent repair activity</span><Link to="/repairs">All repairs <Icon name="arrow-right" size={12} /></Link></div>
          {(data.recent_repair_activity || []).slice(0, 3).map((repair) => <Link to="/repairs" className="repair-activity-item" key={repair.id}><span className="repair-activity-icon"><Icon name="wrench" size={14} /></span><span className="activity-copy"><strong>{repair.repair_description}</strong><small>{repair.lab.name} · {repair.pc_code}</small></span><StatusPill value={repair.verification_status} /></Link>)}
          {(data.recent_repair_activity || []).length === 0 && <p className="no-repair-activity">No repair attempts recorded in this data scope.</p>}
        </GlassPanel>
      </section>
      {!demo && <section className="assistant-promo glass"><div className="assistant-promo__orb"><span className="orb-core"><Icon name="soundwave" size={25} /></span></div><div className="assistant-promo__copy"><p className="panel-kicker">VOICE-FIRST WORKSPACE</p><h2>Speak naturally. Keep the context.</h2><p>Use Wispr Flow to dictate into an editable field, then review your words before taking action.</p></div><Link to="/assistant" className="button button--light">Explore voice assistant <Icon name="arrow-right" size={15} /></Link><span className="assistant-promo__glow" /></section>}
      <nav className="dashboard-tools" aria-label="Planning tools"><Link to="/exams"><Icon name="clipboard" size={15} /> Check examination readiness <Icon name="arrow-right" size={13} /></Link>{!demo && <Link to="/analytics"><Icon name="chart" size={15} /> Review fault analytics <Icon name="arrow-right" size={13} /></Link>}</nav>
    </>}
  </>
}

export function AssistantPage({ actor, developerDemo = false, aiConsent = false, consentSessionId, onAiConsentChange }) {
  const location = useLocation()
  const examples = developerDemo
    ? ['What is Python?', 'Explain cloud computing.', 'Write a simple Java program.', 'Tell me something interesting.']
    : ['What is Python?', 'Explain cloud computing.', 'PC-23 lo MySQL open avvatledu. Previous solution emaina undha?', 'PC-14 status enti?', 'DBMS practical ki lab ready ga undha?', 'PC-22 lo javac command dorakatledu.']
  const [text, setText] = useState('')
  const [voiceStatus, setVoiceStatus] = useState(null)
  const [voiceStatusError, setVoiceStatusError] = useState('')
  const [voiceStatusAttempt, setVoiceStatusAttempt] = useState(0)
  const [labs, setLabs] = useState([])
  const [computers, setComputers] = useState([])
  const [result, setResult] = useState(null)
  const [interpretError, setInterpretError] = useState('')
  const [busy, setBusy] = useState(false)
  const [labId, setLabId] = useState('')
  const [computerId, setComputerId] = useState('')
  const [faultId, setFaultId] = useState('')
  const [faultTitle, setFaultTitle] = useState('')
  const [application, setApplication] = useState('')
  const [symptoms, setSymptoms] = useState('')
  const [repairDescription, setRepairDescription] = useState('')
  const [duplicateReviewed, setDuplicateReviewed] = useState(false)
  const [mutationError, setMutationError] = useState('')
  const [createdFault, setCreatedFault] = useState(null)
  const [createdRepair, setCreatedRepair] = useState(null)
  const [verificationDetails, setVerificationDetails] = useState('')
  const [verificationConfirmed, setVerificationConfirmed] = useState(false)
  const [verificationResult, setVerificationResult] = useState(null)
  const previousTextRef = useRef('')
  const canReport = actor && ['admin', 'faculty', 'lab_assistant'].includes(actor.role)
  const canRepair = actor && ['admin', 'lab_assistant'].includes(actor.role)

  useEffect(() => {
    if (developerDemo) return
    let active = true
    setVoiceStatus(null)
    setVoiceStatusError('')
    getVoiceStatus().then(status => {
      if (!active) return
      setVoiceStatus(status)
      if (!isCompatibleVoiceStatus(status)) setVoiceStatusError('The running backend uses an older Voice Assistant API. Stop and start LabNexus, then refresh this page.')
    }).catch(() => {
      if (active) setVoiceStatusError('Voice Assistant status is unavailable. Check the backend connection and retry.')
    })
    Promise.all([requestJson('/api/labs?limit=100'), requestJson('/api/computers?limit=100')])
      .then(([labData, computerData]) => { setLabs(labData.items); setComputers(computerData.items) })
      .catch(() => { setLabs([]); setComputers([]) })
    return () => { active = false }
  }, [developerDemo, voiceStatusAttempt])

  const prepareInput = (value) => {
    previousTextRef.current = ''
    setText(value); setResult(null); setLabId(''); setComputerId(''); setFaultId(''); setInterpretError(''); setMutationError(''); setCreatedFault(null); setCreatedRepair(null); setVerificationResult(null); setVerificationDetails(''); setVerificationConfirmed(false)
  }
  useEffect(() => {
    if (!developerDemo && typeof location.state?.symptomDraft === 'string') {
      prepareInput(location.state.symptomDraft.slice(0, 3000))
    }
    // A new navigation supplies a draft; edits must not be reset on rerender.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.key, developerDemo])
  const interpret = async (event) => {
    event?.preventDefault()
    if (!text.trim()) return
    setResult(null); setBusy(true); setInterpretError(''); setMutationError(''); setCreatedFault(null); setCreatedRepair(null); setVerificationResult(null); setVerificationDetails(''); setVerificationConfirmed(false)
    try {
      const payload = buildVoiceRequest({ text, aiConsent, consentSessionId, labId, computerId, faultId,
        previousText: previousTextRef.current, developerDemo })
      const interpreted = await interpretVoiceText(payload)
      interpreted.originalText = text.trim()
      previousTextRef.current = text.trim()
      setResult(interpreted)
      setComputerId(interpreted.computer?.id ? String(interpreted.computer.id) : computerId)
      setFaultId(interpreted.fault?.id ? String(interpreted.fault.id) : faultId)
      setFaultTitle(interpreted.problem_title || '')
      setApplication(interpreted.application || '')
      setSymptoms(interpreted.reported_symptoms || text.trim())
      setRepairDescription(interpreted.repair_description || '')
      setDuplicateReviewed(false)
    } catch (error) { setInterpretError(error.message) } finally { setBusy(false) }
  }
  // Confirmed form entry is manual; the original text source is not inferred.
  const inputMethodForRecord = 'manual'
  const voiceMutationAllowed = (value, intent) => !developerDemo && (!value?.guidance || value.guidance.record_action_requested) && isVoiceMutationIntent(value, intent)
  const createFault = async () => {
    setBusy(true); setMutationError('')
    try {
      const created = await createVoiceFault(actor?.id, {
        computer_id: Number(computerId || result?.computer?.id), application: application.trim() || null,
        title: faultTitle.trim(), description: symptoms.trim(), reported_symptoms: symptoms.trim(), severity: 'unknown',
        input_method: inputMethodForRecord,
      })
      setCreatedFault(created); setFaultId(String(created.id))
      window.dispatchEvent(new Event('labnexus:data-changed'))
    } catch (error) { setMutationError(error.message) } finally { setBusy(false) }
  }
  const createRepair = async () => {
    setBusy(true); setMutationError('')
    try {
      const repair = await createVoiceRepair(actor?.id, {
        fault_id: Number(faultId || result?.fault?.id), repair_description: repairDescription.trim(),
        input_method: inputMethodForRecord,
      })
      setCreatedRepair(repair)
      window.dispatchEvent(new Event('labnexus:data-changed'))
    } catch (error) { setMutationError(error.message) } finally { setBusy(false) }
  }
  const verifyRepair = async (outcome) => {
    setBusy(true); setMutationError('')
    try {
      const saved = await verifyVoiceRepair(actor?.id, createdRepair.id, {
        outcome, verification_details: verificationDetails.trim(), confirmed: true,
      })
      setVerificationResult(saved)
      window.dispatchEvent(new Event('labnexus:data-changed'))
    } catch (error) { setMutationError(error.message) } finally { setBusy(false) }
  }
  const voiceReady = developerDemo || isCompatibleVoiceStatus(voiceStatus)
  const readOnlyGuidance = hasReadOnlyGuidance(result)
  const selectedComputer = result?.computer || computers.find((computer) => String(computer.id) === computerId)
  const needsComputer = (!result?.guidance || result.guidance.record_action_requested) && shouldShowComputerClarification(result)
  const reportReady = voiceMutationAllowed(result, 'REPORT_FAULT') && selectedComputer && faultTitle.trim() && symptoms.trim() && !result.missing_information.includes('laboratory') && (!result.possible_duplicates.length || duplicateReviewed)
  const repairReady = voiceMutationAllowed(result, 'LOG_REPAIR') && (faultId || result?.fault?.id) && repairDescription.trim() && !result.missing_information.includes('fault')

  return <>
    <PageHeading eyebrow="VOICE-FIRST WORKSPACE" title="Tell LabNexus what you need" description={isPublicDemo ? 'Try a read-only voice workflow with fictional records. Searches and assessments are available; no records can be changed.' : 'Dictate with Wispr Flow, review the inserted text, and confirm every database change.'} />
    <section className="assistant-hero glass"><div className="assistant-hero__visual"><div className="voice-orb" aria-hidden="true"><span className="voice-orb__inner"><Icon name="soundwave" size={32} /></span><i /><i /><i /></div><span className="orb-caption"><span className="orb-caption__dot" /> READY TO ASSIST</span></div><div className="assistant-hero__content"><p className="panel-kicker">LABNEXUS · INTELLIGENT VOICE ASSISTANT</p><h2>Ask. Explore. Understand.</h2><p>Ask a question using Wispr Flow or manual text input. You can also request authorized computer status, fault history or similar problems from LabNexus.</p><div className="instruction-steps"><span><b>01</b> Enter a question</span><span><b>02</b> Review your text</span><span><b>03</b> Read the response</span></div></div></section>
    {voiceStatusError && !developerDemo && <p className="clarification-box" role="alert">{voiceStatusError} <button type="button" className="text-button" onClick={() => setVoiceStatusAttempt(n => n + 1)}>Retry</button></p>}
    <GlassPanel className="transcription-panel"><div className="panel-heading"><div><p className="panel-kicker">DESCRIBE YOUR REQUEST</p><h2>What would you like help with?</h2></div></div><label className="sr-only" htmlFor="transcription">Describe your request</label><textarea id="transcription" className="transcription-input" value={text} onChange={(event) => { if (result?.originalText) previousTextRef.current = result.originalText; setText(event.target.value); setResult(null); setLabId(''); setComputerId(''); setFaultId('') }} placeholder="Ask a question or request LabNexus information..." rows={5} maxLength={3000} /><div className="transcription-footer"><span>{text.length}/3000 characters · Use Wispr Flow or type manually. Review your request before interpretation.</span><span><button type="button" className="text-button" onClick={() => prepareInput('')} disabled={!text}>Clear</button> <button type="button" className="button button--primary" onClick={interpret} disabled={!text.trim() || busy || !voiceReady}>{busy ? 'Interpreting…' : 'Interpret Text'} <Icon name="arrow-right" size={14} /></button></span></div>{(developerDemo || (voiceReady && voiceStatus?.provider === 'groq')) && <label className="helper-note"><input type="checkbox" checked={aiConsent} disabled={!developerDemo && !consentSessionId} onChange={e => onAiConsentChange?.(e.target.checked)} /> Allow sending my questions to Groq for this login session.</label>}{(developerDemo || (voiceReady && voiceStatus?.provider === 'groq')) && <p className="helper-note">AI responses are powered by Groq. Avoid entering sensitive information.</p>}{voiceReady && voiceStatus?.provider === 'groq' && !consentSessionId && !developerDemo && <p className="helper-note" role="status">Sign out and sign in again to enable session consent.</p>}{voiceReady && voiceStatus?.provider !== 'groq' && voiceStatus?.message && <p className="helper-note">{voiceStatus.message}</p>}{interpretError && <ErrorState error={interpretError} />}</GlassPanel>
    <div className="assistant-columns"><GlassPanel><div className="panel-heading"><div><p className="panel-kicker">TRY A PHRASE</p><h2>Example commands</h2></div></div><div className="example-command-list">{examples.map((example) => <button type="button" className="example-command" onClick={() => prepareInput(example)} key={example}><span className="example-command__icon"><Icon name="quote" size={15} /></span><span>{example}</span><Icon name="arrow-up-right" size={14} /></button>)}</div><p className="helper-note">{isPublicDemo ? 'Examples are inserted as text and are not Wispr Flow dictation. Public demo actions never write records.' : 'Examples insert editable text. Confirm any record action separately.'}</p></GlassPanel><GlassPanel className="assistant-status-panel"><span className="feature-icon feature-icon--purple"><Icon name="spark" size={19} /></span><p className="panel-kicker">INTERPRETATION STATUS</p><h2>{developerDemo ? 'Developer Groq demonstration' : voiceStatus?.configured ? 'Optional AI configured' : 'Local rules available'}</h2><p>{developerDemo ? 'With your consent, the reviewed question is sent to Groq after privacy filtering. Use synthetic questions only. No commands run automatically.' : voiceStatus?.configured ? 'Optional AI answers are displayed for review and do not execute actions.' : 'Local rules use authorized records and supported checks. They do not confirm a root cause.'}</p><span className="phase-tag">Wispr Flow remains external dictation</span></GlassPanel></div>
    {result && <GlassPanel className="voice-result-panel" aria-live="polite"><div className="panel-heading"><div><p className="panel-kicker">{result.response_kind === 'action' ? (isPublicDemo ? 'READ-ONLY DEMONSTRATION' : 'REVIEW BEFORE ACTION') : 'ASSISTANT RESPONSE'}</p><h2>{result.guidance?.answer_source === 'groq' ? 'Answer and local records' : result.response_kind === 'action' ? 'Interpretation and matching records' : 'How LabNexus can help'}</h2></div><span className={`source-badge source-badge--${result.source}`}>{result.source === 'live_ai' ? 'Live AI' : 'Local rules'}</span></div><p className="helper-note">{result.provider_message}</p>{!readOnlyGuidance && result.response_message && <div className="clarification-box" role="status"><Icon name="info" size={16} /><span>{result.response_message}</span></div>}{!readOnlyGuidance && result.intents.length > 0 && <div className="intent-chips">{result.intents.map((intent) => <span className="intent-chip" key={intent}>{intent.replaceAll('_', ' ')}</span>)}</div>}
      <VoiceGuidance guidance={result.guidance} />
      {!readOnlyGuidance && result.clarification_question && <div className="clarification-box" role="status"><Icon name="info" size={16} /><span>{result.clarification_question}</span></div>}
      {shouldShowVoiceInformationalResponse(result) && <div className="example-command-list voice-suggestions">{examples.slice(0, result.response_kind === 'unsafe_action' ? 3 : 4).map((example) => <button type="button" className="example-command" key={example} onClick={() => prepareInput(example)}><span className="example-command__icon"><Icon name="quote" size={15} /></span><span>{example}</span><Icon name="arrow-up-right" size={14} /></button>)}</div>}
      {(result.computer_candidates.length > 0 || result.guidance?.candidates?.length > 0 || result.examination_profile?.laboratory_candidates?.length > 0) && <label className="field-label">Choose laboratory context<select className="standalone-select" value={labId} onChange={(event) => setLabId(event.target.value)}><option value="">Select laboratory</option>{labs.map((lab) => <option key={lab.id} value={lab.id}>{lab.name}</option>)}</select><small>PC codes may repeat across laboratories; LabNexus will not choose one arbitrarily. Select a lab and interpret again to calculate its readiness.</small></label>}
      {needsComputer && <label className="field-label">Computer<select className="standalone-select" value={computerId} onChange={(event) => setComputerId(event.target.value)}><option value="">Select computer</option>{computers.filter((computer) => !labId || String(computer.lab_id) === labId).map((computer) => <option key={computer.id} value={computer.id}>{computer.pc_code} · {labs.find((lab) => lab.id === computer.lab_id)?.name}</option>)}</select></label>}
      {!result.guidance && result.response_kind === 'action' && selectedComputer && <div className="voice-context-card"><strong>{selectedComputer.pc_code}</strong><span>{selectedComputer.lab_name || labs.find((lab) => lab.id === selectedComputer.lab_id)?.name}</span></div>}
      {voiceMutationAllowed(result, 'REPORT_FAULT') && !createdFault && <div className="voice-edit-grid"><label>Application <span className="optional">optional</span><input value={application} maxLength={120} onChange={(event) => setApplication(event.target.value)} /></label><label>Fault title<input value={faultTitle} maxLength={240} onChange={(event) => setFaultTitle(event.target.value)} /></label><label className="form-wide">Reported symptoms<textarea rows={3} value={symptoms} onChange={(event) => setSymptoms(event.target.value)} /><small>These are user-reported symptoms, not a confirmed cause.</small></label></div>}
      {!readOnlyGuidance && result.possible_duplicates.length > 0 && <div className="possible-duplicates"><strong>Possible duplicate open reports</strong><p>These unresolved reports may describe the same current incident. Review before creating another report.</p>{result.possible_duplicates.map((fault) => <p key={fault.id}><Link to={`/computers/${fault.computer_id}`}>#{fault.id} · {fault.pc_code} · {fault.title} ({fault.status})</Link></p>)}<label className="confirm-check"><input type="checkbox" checked={duplicateReviewed} onChange={(event) => setDuplicateReviewed(event.target.checked)} />I reviewed these possible duplicates and still want a new report.</label></div>}
      {!result.guidance && result.possible_recurring?.length > 0 && <div className="recurring-issues"><strong>Similar resolved incidents</strong><p>These are historical recurrences, not duplicate reports of the current incident.</p>{result.possible_recurring.map((fault) => <p key={fault.id}><Link to={`/computers/${fault.computer_id}`}>#{fault.id} · {fault.pc_code} · {fault.title} · resolved</Link></p>)}</div>}
      {!result.guidance && result.knowledge_matches.length > 0 && <div className="voice-matches"><h3><Icon name="book" size={16} /> Ranked verified solutions from LabNexus records</h3>{result.knowledge_matches.map((match) => <SolutionMatchCard match={match} compact key={match.id} />)}</div>}
      {result.response_kind === 'action' && result.intents.includes('FIND_SOLUTION') && !result.guidance && result.knowledge_matches.length === 0 && <div className="clarification-box" role="status"><Icon name="info" size={16} /><span>No relevant verified solution was found in the current demonstration knowledge base. Escalate to a lab assistant and document a repair after testing it. <Link to="/faults">Open fault reports</Link></span></div>}
      {voiceMutationAllowed(result, 'LOG_REPAIR') && !createdRepair && <div className="voice-edit-grid"><label className="form-wide">Repair performed<input value={repairDescription} onChange={(event) => setRepairDescription(event.target.value)} placeholder="Describe exactly what was done…" /></label>{result.fault_candidates.length > 0 && <label>Fault to update<select className="standalone-select" value={faultId} onChange={(event) => setFaultId(event.target.value)}><option value="">Select fault</option>{result.fault_candidates.map((fault) => <option value={fault.id} key={fault.id}>#{fault.id} · {fault.title}</option>)}</select></label>}</div>}
      {result.examination_profile && <div className="voice-context-card"><strong>{result.examination_profile.name}{result.examination_profile.laboratory ? ` · ${result.examination_profile.laboratory.name}` : ''}</strong><span>{result.examination_profile.message || 'Select a laboratory and interpret again to assess stored checks.'}</span><div className="diagnostic-mini-list">{result.examination_profile.required_checks.map((check) => <span key={check.check_name}>{check.check_name} · expected {check.expected_result}</span>)}</div>{result.readiness_assessment && <><div className="readiness-voice-summary"><b>{result.readiness_assessment.summary.readiness_percentage}% ready</b><span>{result.readiness_assessment.summary.ready_computers} of {result.readiness_assessment.summary.total_computers} computers have fresh passing sample checks.</span>{result.readiness_assessment.computers.filter((computer) => computer.readiness_status !== 'ready').slice(0, 5).map((computer) => <span key={computer.computer_id}><Link to={`/computers/${computer.computer_id}`}>{computer.pc_code}</Link> · {computer.readiness_status}: {computer.main_issue}</span>)}<Link to="/exams">Open examination readiness</Link></div><span className="sample-label">Stored demonstration diagnostics · not a live check</span></>}</div>}
      {!readOnlyGuidance && result.missing_information.length > 0 && <p className="helper-note">Still needed: {result.missing_information.join(', ').replaceAll('_', ' ')}. Edit the text or select the missing record, then interpret again.</p>}
      {createdFault && <div className="success-box" role="status">Fault #{createdFault.id} was saved as open. No cause was inferred. <Link to="/faults">View fault reports</Link></div>}
      {isPublicDemo && (voiceMutationAllowed(result, 'REPORT_FAULT') || voiceMutationAllowed(result, 'LOG_REPAIR')) && <div className="clarification-box" role="note"><Icon name="info" size={16} /><span>This hosted demonstration is read-only. You can review the interpretation and related sample records, but no fault or repair will be saved.</span></div>}
      {!isPublicDemo && voiceMutationAllowed(result, 'REPORT_FAULT') && !createdFault && <div className="voice-actions"><button className="button button--primary" onClick={createFault} disabled={!reportReady || !canReport || busy}>{busy ? 'Saving…' : 'Confirm and create fault'}</button>{!actor && <span>Choose a demo role in the top bar. This is a local demo selector, not authentication.</span>}</div>}
      {!isPublicDemo && voiceMutationAllowed(result, 'LOG_REPAIR') && !createdRepair && <div className="voice-actions"><button className="button button--primary" onClick={createRepair} disabled={!repairReady || !canRepair || busy}>{busy ? 'Saving…' : 'Confirm and save unverified repair'}</button><span>A repair attempt does not resolve the fault or create trusted knowledge.</span></div>}
      {createdRepair && !verificationResult && <section className="verification-box"><h3>Repair attempt #{createdRepair.id} saved as unverified</h3><p>A separate human verification is required before the fault can be resolved.</p><label className="field-label">Verification evidence<textarea className="standalone-textarea" rows={3} value={verificationDetails} onChange={(event) => setVerificationDetails(event.target.value)} placeholder="Describe the test performed and its observed result…" /></label><label className="confirm-check"><input type="checkbox" checked={verificationConfirmed} onChange={(event) => setVerificationConfirmed(event.target.checked)} />I performed or reviewed this test and confirm this outcome.</label><div className="verification-actions"><button className="button button--primary" onClick={() => verifyRepair('verified')} disabled={!canRepair || !verificationConfirmed || !verificationDetails.trim() || busy}>Confirm successful verification</button><button className="button button--quiet" onClick={() => verifyRepair('failed')} disabled={!canRepair || !verificationConfirmed || !verificationDetails.trim() || busy}>Record failed verification</button></div></section>}
      {verificationResult && <div className="success-box" role="status">Repair recorded as {verificationResult.verification_status}. {verificationResult.knowledge_entry_id ? 'A verified knowledge entry now retains its source.' : 'No knowledge entry was created.'} <Link to="/repairs">View repair history</Link></div>}
      {mutationError && <ErrorState error={mutationError} />}
    </GlassPanel>}
  </>
}

function LaboratoriesPage() {
  const { data, loading, error, refresh } = useResource('/api/labs?limit=100')
  return <><PageHeading eyebrow="LABORATORY MANAGEMENT" title="Your laboratories" description="Browse registered teaching labs and their recorded computer health." />{loading && <LoadingState />}{!loading && <ErrorState error={error} retry={refresh} />}{data && <>{data.items.length ? <div className="lab-grid">{data.items.map((lab) => <GlassPanel className="lab-card" key={lab.id}><div className="lab-card__top"><span className="feature-icon feature-icon--blue"><Icon name="building" size={20} /></span><StatusPill value={lab.is_demo ? 'sample' : 'active'} /></div><p className="panel-kicker">{lab.lab_code}</p><h2>{lab.name}</h2><p className="lab-location"><Icon name="pin" size={15} />{lab.location || 'Location not specified'}</p><div className="lab-card__counts"><span><strong>{lab.computer_count}</strong> computers</span>{Object.entries(lab.computer_status_counts || {}).slice(0, 3).map(([status, count]) => <span key={status}><i className={`legend-dot legend-dot--${status}`} />{count} {status}</span>)}</div><Link className="panel-footer-link" to={`/computers?lab=${lab.id}`}>View computers <Icon name="arrow-right" size={14} /></Link></GlassPanel>)}</div> : <EmptyState title="No laboratories found" detail="The API returned no laboratories in this data scope." />}</>}</>
}

function ComputersPage() {
  const location = useLocation()
  const searchParams = new URLSearchParams(location.search)
  const [labId, setLabId] = useState(searchParams.get('lab') || '')
  const [status, setStatus] = useState('')
  const [search, setSearch] = useState(searchParams.get('pc') || '')
  const labs = useResource('/api/labs?limit=100')
  const query = new URLSearchParams({ limit: '100' })
  if (labId) query.set('lab_id', labId)
  if (status) query.set('status', status)
  if (search.trim()) query.set('search', search.trim())
  const resource = useResource(`/api/computers?${query.toString()}`, [labId, status, search])
  const [selected, setSelected] = useState(null)
  const [detail, setDetail] = useState(null)
  const [detailError, setDetailError] = useState('')
  const [qrData, setQrData] = useState(null)
  const [qrLoading, setQrLoading] = useState(false)
  const [qrError, setQrError] = useState('')
  const dialogRef = useRef(null)
  const closeButtonRef = useRef(null)
  const previousFocus = useRef(null)
  useEffect(() => {
    if (!selected) return undefined
    closeButtonRef.current?.focus()
    const handleKeyDown = (event) => {
      if (event.key === 'Escape') {
        setSelected(null)
        window.requestAnimationFrame(() => previousFocus.current?.focus())
      } else if (event.key === 'Tab') {
        const focusable = dialogRef.current?.querySelectorAll('button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled])')
        if (!focusable?.length) return
        const first = focusable[0]
        const last = focusable[focusable.length - 1]
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus() }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [selected])
  const openDetails = async (computer) => {
    previousFocus.current = document.activeElement
    setSelected(computer)
    setDetail(null)
    setDetailError('')
    setQrData(null)
    setQrError('')
    try { setDetail(await requestJson(`/api/computers/${computer.id}`)) } catch (error) { setDetailError(error.message) }
  }
  const closeDetails = () => { setSelected(null); window.requestAnimationFrame(() => previousFocus.current?.focus()) }
  const generateComputerQr = async () => {
    if (!detail?.is_demo) return
    setQrLoading(true)
    setQrError('')
    try { setQrData(await getComputerQrCode(detail.id)) }
    catch (error) { setQrData(null); setQrError(error.message) }
    finally { setQrLoading(false) }
  }
  return <><PageHeading eyebrow="COMPUTER MANAGEMENT" title="Computer inventory" description="Recorded computer statuses and diagnostic summaries. Missing or unknown checks remain visible as unknown." />
    <GlassPanel className="filter-bar"><label className="search-box"><Icon name="search" size={17} /><span className="sr-only">Search computer code</span><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search PC code…" /></label><label className="filter-select"><span className="sr-only">Filter by laboratory</span><select value={labId} onChange={(event) => setLabId(event.target.value)}><option value="">All laboratories</option>{(labs.data?.items || []).map((lab) => <option key={lab.id} value={lab.id}>{lab.name}</option>)}</select></label><label className="filter-select"><span className="sr-only">Filter by status</span><select value={status} onChange={(event) => setStatus(event.target.value)}><option value="">All statuses</option>{['healthy', 'attention', 'critical', 'offline', 'unchecked'].map((item) => <option key={item} value={item}>{item}</option>)}</select></label></GlassPanel>
    {resource.loading && <LoadingState />}{!resource.loading && <ErrorState error={resource.error} retry={resource.refresh} />}{resource.data && <><div className="results-line">{resource.data.total} computers <span>·</span> {resource.data.items.filter((item) => item.is_demo).length ? 'Demonstration records' : 'Current data scope'}</div><div className="computer-grid">{resource.data.items.map((computer) => { const lab = labs.data?.items?.find((item) => item.id === computer.lab_id); return <button className="computer-card glass" key={computer.id} onClick={() => openDetails(computer)}><div className="computer-card__top"><span className={`computer-glyph computer-glyph--${computer.status}`}><Icon name="computer" size={20} /></span><StatusPill value={computer.status} /></div><h2>{computer.pc_code}</h2><p>{lab?.name || `Laboratory ${computer.lab_id}`}</p><div className="computer-card__meta"><span><Icon name="monitor" size={14} />{computer.hostname || 'Hostname unavailable'}</span><span><Icon name="clock" size={14} />{computer.last_seen_at ? new Date(computer.last_seen_at).toLocaleString() : 'No heartbeat recorded'}</span></div><span className="computer-card__open">Open details <Icon name="arrow-right" size={14} /></span></button>})}</div>{resource.data.items.length === 0 && <EmptyState title="No computers match" detail="Try changing or clearing the filters." />}</>}
    {selected && <div className="modal-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) closeDetails() }}><section ref={dialogRef} tabIndex={-1} className="detail-modal glass" role="dialog" aria-modal="true" aria-labelledby="computer-modal-title"><button ref={closeButtonRef} className="modal-close" onClick={closeDetails} aria-label="Close computer details"><Icon name="close" /></button>{detail ? <><p className="panel-kicker">COMPUTER DETAILS · {detail.lab.name}</p><h2 id="computer-modal-title">{detail.pc_code}</h2><div className="detail-status"><StatusPill value={detail.status} /><span>{detail.is_demo ? 'Illustrative demonstration record' : 'Registered computer'}</span></div><div className="detail-facts"><span><small>Hostname</small><strong>{detail.hostname || 'Not reported'}</strong></span><span><small>Operating system</small><strong>{detail.operating_system || 'Not reported'}</strong></span><span><small>Last heartbeat</small><strong>{detail.last_seen_at ? new Date(detail.last_seen_at).toLocaleString() : 'Not reported'}</strong></span><span><small>Active faults</small><strong>{detail.active_fault_count}</strong></span></div><h3>Latest recorded checks</h3>{detail.diagnostic_summaries.length ? <div className="check-list">{detail.diagnostic_summaries.map((check) => <div className="check-row" key={`${check.check_name}:${check.checked_at}`}><span>{check.check_name.replaceAll('_', ' ')}</span><StatusPill value={check.result} /></div>)}</div> : <EmptyState title="No diagnostic results" detail="No checks have been reported for this computer." />}<section className="computer-qr-section" aria-labelledby="computer-qr-title"><div className="computer-qr-copy"><p className="panel-kicker">COMPUTER IDENTIFICATION</p><h3 id="computer-qr-title">QR code · {detail.pc_code}</h3><p>Encodes this computer’s LabNexus details URL only. The QR code does not grant access.</p>{detail.is_demo && <button type="button" className="button button--primary" onClick={generateComputerQr} disabled={qrLoading}>{qrLoading ? 'Generating QR code…' : qrData ? 'Regenerate QR code' : 'Generate QR code'} <Icon name="arrow-right" size={14} /></button>}{!detail.is_demo && <p className="helper-note">QR generation is currently available for eligible demonstration computers only.</p>}{qrError && <ErrorState error={qrError} retry={generateComputerQr} />}{qrData && <><div className="qr-identity"><strong>{qrData.pc_code}</strong><span>{qrData.laboratory}</span></div><p className="qr-destination-label">Encoded destination</p><a className="qr-destination" href={qrData.destination_url}>{qrData.destination_url}</a><a className="button button--quiet qr-download" href={qrData.qr_code_data_url} download={`${qrData.pc_code.toLowerCase()}-labnexus-qr.png`} aria-label={`Download QR code PNG for ${qrData.pc_code}`}><Icon name="download" size={15} /> Download QR code (PNG)</a></>}</div>{qrData && <img className="computer-qr-image" src={qrData.qr_code_data_url} alt={`Generated QR code linking to ${qrData.pc_code} details`} width="180" height="180" />}</section><Link to={`/faults?computer=${detail.id}`} className="button button--primary computer-detail-fault-link" onClick={closeDetails}>View fault reports</Link></> : detailError ? <ErrorState error={detailError} /> : <LoadingState label="Loading computer details…" />}</section></div>}
  </>
}

function FaultsPage({ actor, readOnly = isPublicDemo }) {
  const location = useLocation()
  const [computerId, setComputerId] = useState(new URLSearchParams(location.search).get('computer') || '')
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [showForm, setShowForm] = useState(false)
  const [form, setForm] = useState({ computer_id: '', application: '', title: '', description: '', reported_symptoms: '', severity: 'unknown', input_method: 'manual' })
  const [formError, setFormError] = useState('')
  const [saving, setSaving] = useState(false)
  const labs = useResource('/api/labs?limit=100')
  const computers = useResource('/api/computers?limit=100')
  const query = new URLSearchParams({ limit: '100' }); if (search) query.set('search', search); if (status) query.set('status', status); if (computerId) query.set('computer_id', computerId)
  const faults = useResource(`/api/faults?${query}`, [search, status, computerId])
  const changeStatus = async (fault, nextStatus) => {
    try { await requestJson(`/api/faults/${fault.id}/status`, { method: 'PATCH', actorId: actor?.id, body: { status: nextStatus } }); faults.refresh() }
    catch (error) { setFormError(error.message) }
  }
  const submitFault = async (event) => {
    event.preventDefault(); setSaving(true); setFormError('')
    try { await requestJson('/api/faults', { method: 'POST', actorId: actor?.id, body: { ...form, computer_id: Number(form.computer_id), application: form.application || null } }); setShowForm(false); setForm({ computer_id: '', application: '', title: '', description: '', reported_symptoms: '', severity: 'unknown', input_method: 'manual' }); faults.refresh() }
    catch (error) { setFormError(error.message) } finally { setSaving(false) }
  }
  const canReport = actor && ['admin', 'faculty', 'lab_assistant'].includes(actor.role)
  return <><PageHeading eyebrow="FAULT MANAGEMENT" title="Fault reports" description="Reported symptoms are kept separate from confirmed diagnostic findings." action={!readOnly && <button className="button button--primary" onClick={() => { setShowForm((open) => !open); setFormError('') }}><Icon name="plus" size={16} /> Report a fault</button>} />
    <GlassPanel className="filter-bar"><label className="search-box"><Icon name="search" size={17} /><span className="sr-only">Search faults</span><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search reports…" /></label><label className="filter-select"><span className="sr-only">Filter by status</span><select value={status} onChange={(event) => setStatus(event.target.value)}><option value="">All statuses</option>{['open', 'in_progress', 'escalated', 'resolved'].map((item) => <option key={item} value={item}>{item.replaceAll('_', ' ')}</option>)}</select></label>{computerId && <button className="text-button" onClick={() => setComputerId('')}>Clear computer filter</button>}</GlassPanel>
    {!readOnly && showForm && <GlassPanel className="form-panel"><div className="panel-heading"><div><p className="panel-kicker">NEW REPORT</p><h2>Describe the reported issue</h2></div><button className="icon-button" onClick={() => setShowForm(false)} aria-label="Close report form"><Icon name="close" /></button></div>{!actor && <div className="inline-error" role="status">Choose a demo role in the top bar to create a demonstration report.</div>}{formError && <ErrorState error={formError} />}<form className="data-form" onSubmit={submitFault}><label>Computer<select required value={form.computer_id} onChange={(event) => setForm({ ...form, computer_id: event.target.value })}><option value="">Select a computer</option>{(computers.data?.items || []).map((computer) => <option key={computer.id} value={computer.id}>{computer.pc_code} · {labs.data?.items?.find((lab) => lab.id === computer.lab_id)?.name}</option>)}</select></label><label>Application <span className="optional">optional</span><input value={form.application} onChange={(event) => setForm({ ...form, application: event.target.value })} maxLength="120" /></label><label className="form-wide">Title<input required value={form.title} onChange={(event) => setForm({ ...form, title: event.target.value })} maxLength="240" /></label><label className="form-wide">Description<textarea required rows="2" value={form.description} onChange={(event) => setForm({ ...form, description: event.target.value })} /></label><label className="form-wide">Reported symptoms<textarea required rows="2" value={form.reported_symptoms} onChange={(event) => setForm({ ...form, reported_symptoms: event.target.value })} /><small>Describe what was observed; this is not a verified diagnosis.</small></label><label>Severity<select value={form.severity} onChange={(event) => setForm({ ...form, severity: event.target.value })}>{['unknown', 'low', 'medium', 'high', 'critical'].map((item) => <option key={item}>{item}</option>)}</select></label><label>Input method<select value={form.input_method} onChange={(event) => setForm({ ...form, input_method: event.target.value })}><option value="manual">Manual</option><option value="wispr_flow_dictation">Wispr Flow dictation (declared)</option><option value="other_voice">Other voice input (declared)</option></select></label><div className="form-actions form-wide"><button className="button button--primary" type="submit" disabled={!canReport || saving}>{saving ? 'Saving…' : 'Create fault report'}</button></div></form></GlassPanel>}
    {faults.loading && <LoadingState />}{!faults.loading && <ErrorState error={faults.error} retry={faults.refresh} />}{faults.data && <GlassPanel className="table-panel"><div className="table-scroll"><table><thead><tr><th>Issue</th><th>Computer / lab</th><th>Severity</th><th>Status</th><th>Reported</th><th>Next action</th></tr></thead><tbody>{faults.data.items.map((fault) => <tr key={fault.id}><td><strong>{fault.title}</strong><small>{fault.application || 'Application not specified'} · reported symptoms</small></td><td>{fault.computer.pc_code}<small>{fault.laboratory.name}</small></td><td><StatusPill value={fault.severity} /></td><td><StatusPill value={fault.status} /></td><td>{new Date(fault.reported_at).toLocaleDateString()}</td><td>{fault.status === 'open' && actor && ['admin', 'lab_assistant'].includes(actor.role) ? <button className="text-button" onClick={() => changeStatus(fault, 'in_progress')}>Start work</button> : fault.status === 'in_progress' && actor && ['admin', 'lab_assistant'].includes(actor.role) ? <button className="text-button" onClick={() => changeStatus(fault, 'escalated')}>Escalate</button> : <Link className="text-button" to="/repairs">Repair history</Link>}</td></tr>)}</tbody></table></div>{faults.data.items.length === 0 && <EmptyState title="No fault reports found" detail={readOnly ? 'No sample fault reports match these filters.' : 'Adjust the filters or create a report if a demo actor is selected.'} />}</GlassPanel>}
  </>
}

function RepairsPage({ actor, readOnly = isPublicDemo }) {
  const [faultId, setFaultId] = useState('')
  const [description, setDescription] = useState('')
  const [selectedRepair, setSelectedRepair] = useState(null)
  const [verification, setVerification] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const faults = useResource('/api/faults?status=open&limit=100')
  const repairs = useResource('/api/repairs?limit=100')
  const mutate = async (path, method, body) => { setMessage(''); setError(''); try { await requestJson(path, { method, actorId: actor?.id, body }); setMessage('Update saved.'); setDescription(''); setVerification(''); setSelectedRepair(null); setConfirmed(false); repairs.refresh(); faults.refresh() } catch (err) { setError(err.message) } }
  const canManage = actor && ['admin', 'lab_assistant'].includes(actor.role)
  if (readOnly) return <><PageHeading eyebrow="MAINTENANCE" title="Repair history" description="Browse fictional repair attempts and verified records. Record creation and verification are disabled in this hosted demo." /><GlassPanel><p className="panel-kicker">READ-ONLY PUBLIC DEMONSTRATION</p><p>Repair documentation and verification are available in the local installation only.</p></GlassPanel>{repairs.loading && <LoadingState />}{repairs.error && <ErrorState error={repairs.error} retry={repairs.refresh} />}{repairs.data && <GlassPanel className="table-panel"><div className="panel-heading table-heading"><div><p className="panel-kicker">SAMPLE REPAIR RECORDS</p><h2>{repairs.data.total} attempts</h2></div></div><div className="table-scroll"><table><thead><tr><th>Repair</th><th>Fault</th><th>Verification</th><th>Verified at</th><th>Knowledge</th></tr></thead><tbody>{repairs.data.items.map((repair) => <tr key={repair.id}><td><strong>{repair.repair_description}</strong><small>Attempt #{repair.id} · illustrative sample</small></td><td>Fault #{repair.fault_id}</td><td><StatusPill value={repair.verification_status} /></td><td>{repair.verified_at ? new Date(repair.verified_at).toLocaleString() : '—'}</td><td>{repair.knowledge_entry_id ? `Entry #${repair.knowledge_entry_id}` : '—'}</td></tr>)}</tbody></table></div></GlassPanel>}</>
  return <><PageHeading eyebrow="MAINTENANCE" title="Repair history" description="Track attempts and record human verification. Unverified and failed attempts remain in the history." />{error && <ErrorState error={error} />}{message && <div className="success-note" role="status"><Icon name="check" size={16} />{message}</div>}
    <div className="assistant-columns"><GlassPanel className="form-panel"><div className="panel-heading"><div><p className="panel-kicker">NEW ATTEMPT</p><h2>Document a repair</h2></div></div>{!actor && <p className="helper-note">Choose a demo role in the top bar to create a demonstration repair.</p>}<form className="data-form data-form--single" onSubmit={(event) => { event.preventDefault(); mutate('/api/repairs', 'POST', { fault_id: Number(faultId), repair_description: description, input_method: 'manual' }) }}><label>Open fault<select required value={faultId} onChange={(event) => setFaultId(event.target.value)}><option value="">Select a fault</option>{(faults.data?.items || []).map((fault) => <option value={fault.id} key={fault.id}>{fault.computer.pc_code} · {fault.title}</option>)}</select></label><label>Repair performed<textarea required rows="4" value={description} onChange={(event) => setDescription(event.target.value)} placeholder="Describe the action taken…" /></label><button className="button button--primary" disabled={!canManage}>Save unverified attempt</button><small>New repair attempts always begin unverified. This does not resolve the fault.</small></form></GlassPanel><GlassPanel><div className="panel-heading"><div><p className="panel-kicker">VERIFICATION</p><h2>Confirm a repair result</h2></div></div><label className="field-label">Unverified attempt<select className="standalone-select" value={selectedRepair || ''} onChange={(event) => setSelectedRepair(event.target.value)}><option value="">Select repair</option>{(repairs.data?.items || []).filter((repair) => repair.verification_status === 'unverified').map((repair) => <option key={repair.id} value={repair.id}>#{repair.id} · {repair.repair_description.slice(0, 55)}</option>)}</select></label><label className="field-label">Verification evidence<textarea className="standalone-textarea" rows="3" value={verification} onChange={(event) => setVerification(event.target.value)} placeholder="What was tested and observed?" /></label><label className="confirm-check"><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />I performed or reviewed this verification.</label><div className="verification-actions"><button className="button button--primary" disabled={!canManage || !selectedRepair || !verification.trim() || !confirmed} onClick={() => mutate(`/api/repairs/${selectedRepair}/verify`, 'POST', { outcome: 'verified', verification_details: verification, confirmed: true })}>Verify successful repair</button><button className="button button--quiet" disabled={!canManage || !selectedRepair || !verification.trim() || !confirmed} onClick={() => mutate(`/api/repairs/${selectedRepair}/verify`, 'POST', { outcome: 'failed', verification_details: verification, confirmed: true })}>Record failure</button></div></GlassPanel></div>
    {repairs.loading && <LoadingState />}{!repairs.loading && <ErrorState error={repairs.error} retry={repairs.refresh} />}{repairs.data && <GlassPanel className="table-panel"><div className="panel-heading table-heading"><div><p className="panel-kicker">REPAIR RECORDS</p><h2>{repairs.data.total} attempts</h2></div></div><div className="table-scroll"><table><thead><tr><th>Repair</th><th>Fault</th><th>Verification</th><th>Verified at</th><th>Knowledge</th></tr></thead><tbody>{repairs.data.items.map((repair) => <tr key={repair.id}><td><strong>{repair.repair_description}</strong><small>Attempt #{repair.id}</small></td><td>Fault #{repair.fault_id}</td><td><StatusPill value={repair.verification_status} /></td><td>{repair.verified_at ? new Date(repair.verified_at).toLocaleString() : '—'}</td><td>{repair.knowledge_entry_id ? `Entry #${repair.knowledge_entry_id}` : '—'}</td></tr>)}</tbody></table></div></GlassPanel>}
  </>
}

function KnowledgePage() {
  const [search, setSearch] = useState('')
  const [application, setApplication] = useState('')
  const [labId, setLabId] = useState('')
  const [targetComputerId, setTargetComputerId] = useState('')
  const [searching, setSearching] = useState(false)
  const [searchError, setSearchError] = useState('')
  const [ranked, setRanked] = useState(null)
  const base = useResource('/api/knowledge-base?limit=100')
  const labs = useResource('/api/labs?limit=100')
  const computers = useResource('/api/computers?limit=100')
  const submit = async (event) => {
    event.preventDefault(); setSearching(true); setSearchError('')
    try {
      const payload = { limit: 20 }
      if (search.trim()) payload.query = search.trim()
      if (application) payload.application = application
      if (labId) payload.laboratory_id = Number(labId)
      if (targetComputerId) payload.computer_id = Number(targetComputerId)
      setRanked(await searchSolutions(payload))
    } catch (error) { setSearchError(error.message) } finally { setSearching(false) }
  }
  const entries = ranked ? ranked.items : (base.data?.items || [])
  return <><PageHeading eyebrow="INSTITUTIONAL MEMORY" title="Verified knowledge base" description="Search historical repairs ranked by application, symptom similarity, computer history, and recency. Every recommendation keeps its source and verification evidence." />
    <form className="knowledge-search-panel glass" onSubmit={submit}><label className="knowledge-natural-search"><Icon name="search" size={19} /><span className="sr-only">Search verified repairs in natural language</span><input value={search} onChange={(event) => setSearch(event.target.value)} maxLength={2000} placeholder="Describe the issue, e.g. MySQL service will not start…" /></label><label className="knowledge-filter">Application<select value={application} onChange={(event) => setApplication(event.target.value)}><option value="">All applications</option>{['MySQL','Java','Jupyter','Python','NumPy','Pandas','Scikit-learn','Node.js','Network'].map((item) => <option key={item}>{item}</option>)}</select></label><label className="knowledge-filter">Laboratory scope<select value={labId} onChange={(event) => setLabId(event.target.value)}><option value="">All laboratories</option>{(labs.data?.items || []).map((lab) => <option key={lab.id} value={lab.id}>{lab.name}</option>)}</select></label><label className="knowledge-filter">Compare with computer<select value={targetComputerId} onChange={(event) => setTargetComputerId(event.target.value)}><option value="">No computer selected</option>{(computers.data?.items || []).map((computer) => <option key={computer.id} value={computer.id}>{computer.pc_code} · {labs.data?.items?.find((lab) => lab.id === computer.lab_id)?.name}</option>)}</select></label><button className="button button--primary" type="submit" disabled={searching || (!search.trim() && !application && !labId)}>{searching ? 'Searching…' : 'Find verified solutions'} <Icon name="arrow-right" size={14} /></button></form>
    {base.loading && !ranked && <LoadingState label="Loading verified institutional records…" />}{base.error && !ranked && <ErrorState error={base.error} retry={base.refresh} />}{labs.error && <ErrorState error={`Laboratory filters unavailable: ${labs.error}`} retry={labs.refresh} />}{computers.error && <ErrorState error={`Computer context unavailable: ${computers.error}`} retry={computers.refresh} />}{searchError && <ErrorState error={searchError} />}
    {ranked && <p className="results-line" aria-live="polite">{ranked.total} relevant verified {ranked.total === 1 ? 'repair' : 'repairs'} · ranked by documented rules</p>}
    {ranked && !ranked.items.length && <GlassPanel><EmptyState title="No sufficiently relevant verified repair" detail={ranked.no_results_message || 'Try a specific application or symptom, or escalate the issue to a lab assistant.'} /></GlassPanel>}
    {entries.length > 0 && <div className="knowledge-results">{ranked ? entries.map((match) => <SolutionMatchCard key={match.id} match={match} />) : entries.map((entry) => <GlassPanel className="knowledge-card" key={entry.id}><div className="knowledge-card__top"><span className="feature-icon feature-icon--purple"><Icon name="book" size={18} /></span><StatusPill value="verified" /></div><p className="panel-kicker">{entry.application || 'GENERAL'} · VERIFIED ENTRY #{entry.id}</p><h2>{entry.problem_title}</h2><p className="knowledge-symptoms">{entry.symptoms}</p><div className="solution-block"><span>VERIFIED REPAIR</span><p>{entry.solution}</p></div><div className="source-row"><span className="source-avatar">{entry.source_pc_code.replace('PC-', '')}</span><span><strong>{entry.source_pc_code}</strong><small>{entry.source_lab.name} · verified by {entry.verified_by.name}</small></span><time>{new Date(entry.verified_at).toLocaleDateString()}</time></div><Link className="text-link" to={`/knowledge/${entry.id}`}>View original entry and provenance <Icon name="arrow-right" size={13} /></Link><span className="sample-label">{entry.is_demo ? 'Illustrative demonstration record' : 'Institutional record'}</span></GlassPanel>)}</div>}
  </>
}

function KnowledgeEntryPage() {
  const { solutionId } = useParams()
  const entry = useResource(`/api/knowledge-base/${solutionId}`)
  return <><Link className="back-link" to="/knowledge"><Icon name="arrow-left" size={15} /> Knowledge base</Link>{entry.loading && <LoadingState />}{entry.error && <ErrorState error={entry.error} retry={entry.refresh} />}{entry.data && <><PageHeading eyebrow="SOURCE RECORD · VERIFIED REPAIR" title={entry.data.problem_title} description={`${entry.data.application || 'General'} · knowledge entry #${entry.data.id}`} action={<StatusPill value="verified" />} /><div className="knowledge-detail-grid"><GlassPanel><p className="panel-kicker">REPORTED HISTORICAL SYMPTOMS</p><p>{entry.data.symptoms}</p><div className="solution-block"><span>REPAIR PERFORMED</span><p>{entry.data.solution}</p></div><div className="verification-box"><h3>Verification evidence</h3><p>{entry.data.verification_details}</p></div></GlassPanel><GlassPanel><p className="panel-kicker">SOURCE PROVENANCE</p><h2>{entry.data.source_pc_code}</h2><p>{entry.data.source_lab.name} · {entry.data.source_lab.location}</p><p>Verified by {entry.data.verified_by.name} ({entry.data.verified_by.role.replaceAll('_',' ')})</p><p>{new Date(entry.data.verified_at).toLocaleString()}</p><p>Associated fault #{entry.data.associated_fault_id} · repair #{entry.data.associated_repair_id}</p>{entry.data.is_demo && <span className="sample-label">Illustrative demonstration record</span>}<div className="solution-match-card__links"><Link to={`/computers/${entry.data.source_computer_id}`}>View source computer and repairs</Link><Link to={`/faults/${entry.data.associated_fault_id}`}>Fault #{entry.data.associated_fault_id}</Link></div></GlassPanel></div></>}</>
}

function FaultRecordPage() {
  const { faultId } = useParams()
  const fault = useResource(`/api/faults/${faultId}`)
  return <><Link className="back-link" to="/faults"><Icon name="arrow-left" size={15} /> Fault reports</Link>{fault.loading && <LoadingState />}{fault.error && <ErrorState error={fault.error} retry={fault.refresh} />}{fault.data && <><PageHeading eyebrow={`${fault.data.computer.pc_code} · ${fault.data.laboratory.name}`} title={fault.data.title} description={`Fault #${fault.data.id} · reported ${new Date(fault.data.reported_at).toLocaleString()}`} action={<StatusPill value={fault.data.status} />} /><div className="knowledge-detail-grid"><GlassPanel><p className="panel-kicker">USER-REPORTED INFORMATION</p><p><strong>Application:</strong> {fault.data.application || 'Not specified'}</p><p>{fault.data.description}</p><div className="solution-block"><span>REPORTED SYMPTOMS · NOT A VERIFIED DIAGNOSIS</span><p>{fault.data.reported_symptoms}</p></div><p>Reported by {fault.data.reported_by.name} · severity {fault.data.severity}</p><p>{fault.data.is_demo && 'Illustrative demonstration record'}</p></GlassPanel><GlassPanel><p className="panel-kicker">SOURCE COMPUTER</p><h2>{fault.data.computer.pc_code}</h2><p>{fault.data.laboratory.name}</p><p>Input recorded as {fault.data.input_method.replaceAll('_',' ')}</p><Link className="button button--quiet" to={`/computers/${fault.data.computer_id}`}>View computer and repair history <Icon name="arrow-right" size={14} /></Link></GlassPanel></div></>}</>
}

function ExamsPage({ demo }) {
  const [profiles, setProfiles] = useState([]); const [labs, setLabs] = useState([]); const [profileId, setProfileId] = useState(''); const [labId, setLabId] = useState(''); const [assessment, setAssessment] = useState(null); const [loading, setLoading] = useState(true); const [busy, setBusy] = useState(false); const [error, setError] = useState('')
  const refresh = () => { setLoading(true); Promise.all([requestJson('/api/exam-profiles?active_only=true&limit=100'), requestJson('/api/labs?limit=100')]).then(([p, l]) => { setProfiles(p.items); setLabs(l.items); setProfileId((value) => value || String(p.items[0]?.id || '')); setLabId((value) => value || String(l.items[0]?.id || '')); setError('') }).catch((e) => setError(e.message)).finally(() => setLoading(false)) }
  useEffect(() => { refresh() }, [])
  const runAssessment = async (event) => { event.preventDefault(); setBusy(true); setError(''); try { setAssessment(await checkExamReadiness({ profile_id: Number(profileId), lab_id: Number(labId) })) } catch (e) { setError(e.message); setAssessment(null) } finally { setBusy(false) } }
  const totals = assessment?.summary
  return <><PageHeading eyebrow="EXAM PREPARATION" title="Examination readiness" description={!demo && isCloudMode() ? "Deterministic checks over authorized stored diagnostic records." : "Deterministic rule checks over stored diagnostic records. Results are sample data and do not represent live physical computer checks."} action={<span className="sample-label">{!demo && isCloudMode() ? "INSTITUTIONAL DATA" : "DEMONSTRATION DATA"}</span>} />
    <GlassPanel className="readiness-selector"><form onSubmit={runAssessment}><label>Examination profile<select className="standalone-select" value={profileId} onChange={(e) => setProfileId(e.target.value)}>{profiles.map((p) => <option value={p.id} key={p.id}>{p.name}</option>)}</select></label><label>Laboratory<select className="standalone-select" value={labId} onChange={(e) => setLabId(e.target.value)}>{labs.map((l) => <option value={l.id} key={l.id}>{l.name}</option>)}</select></label><button className="button button--primary" disabled={busy || !profileId || !labId}>{busy ? 'Checking stored results…' : 'Assess readiness'}</button></form><p>Only the latest required diagnostic for each computer is used. Missing, unknown, unsupported or stale results cannot count as passed.</p></GlassPanel>
    {loading && <LoadingState />}{error && <ErrorState error={error} retry={refresh} />}
    {profiles.length > 0 && <div className="exam-grid">{profiles.map((profile) => <GlassPanel className={`exam-card ${String(profile.id) === profileId ? 'exam-card--selected' : ''}`} key={profile.id}><div className="exam-card__top"><span className="feature-icon feature-icon--blue"><Icon name="clipboard" size={19} /></span><span className="exam-subject">{profile.subject}</span></div><h2>{profile.name}</h2><p>{profile.description || 'Subject specific checks.'}</p><div className="required-checks"><span>REQUIRED DIAGNOSTIC CHECKS</span>{profile.required_checks.map((check) => <div className="check-row" key={check.check_name}><span>{check.check_name.replaceAll('_', ' ')}</span><span className="expected-result">Expected: {check.expected_result}</span></div>)}</div><button type="button" className="text-button" onClick={() => { setProfileId(String(profile.id)); setAssessment(null) }}>Select profile</button></GlassPanel>)}</div>}
    {assessment && totals && <section className="readiness-results"><div className="readiness-result-heading"><div><p className="panel-kicker">STORED SAMPLE ASSESSMENT</p><h2>{assessment.profile.name} · {assessment.laboratory.name}</h2><p>Calculated {new Date(assessment.assessment_at).toLocaleString()}</p></div><div className="readiness-percent">{totals.readiness_percentage}%<small>ready</small></div></div><div className="metric-grid readiness-metrics">{[['Computers', totals.total_computers, 'blue'], ['Ready', totals.ready_computers, 'green'], ['Not ready', totals.not_ready_computers, 'red'], ['Attention', totals.attention_computers, 'amber'], ['Offline', totals.offline_computers, 'grey'], ['Unchecked', totals.unchecked_computers, 'purple']].map(([label, value, tone]) => <MetricCard key={label} label={label} value={value} note="Stored sample results" tone={tone} icon="computer" />)}</div>{assessment.computers.length ? <div className="readiness-computers">{assessment.computers.map((computer) => <GlassPanel className="readiness-computer" key={computer.computer_id}><div className="readiness-computer__head"><Link to={`/computers/${computer.computer_id}`}>{computer.pc_code}</Link><StatusPill value={computer.readiness_status} /></div><p>{computer.checks_passed}/{computer.checks_required} checks passed · {computer.main_issue}</p><details><summary>Review required checks</summary><div className="check-list">{computer.checks.map((check) => <div className="check-row" key={check.check_name}><span>{check.check_name.replaceAll('_', ' ')}</span><StatusPill value={check.state} /><small>{check.actual_result || 'No result'} · {check.data_source || 'No source'}{check.checked_at ? ` · ${new Date(check.checked_at).toLocaleString()}` : ''}</small><span>{check.explanation}</span></div>)}</div></details></GlassPanel>)}</div> : <EmptyState title="No computers in this laboratory" detail="There are no computers in the selected assessment scope. Readiness is zero for an empty selection." />}<p className="helper-note">No live check was run. The readiness percentage is the share of computers with all currently required sample checks passing.</p></section>}
  </>
}

function AnalyticsPage() {
  const [labs, setLabs] = useState([]); const [labId, setLabId] = useState(''); const [period, setPeriod] = useState('30d'); const [data, setData] = useState(null); const [error, setError] = useState(''); const [loading, setLoading] = useState(true)
  const refresh = () => { setLoading(true); Promise.all([requestJson('/api/labs?limit=100'), getAnalytics({ lab_id: labId, period })]).then(([l, a]) => { setLabs(l.items); setData(a); setError('') }).catch((e) => setError(e.message)).finally(() => setLoading(false)) }
  useEffect(() => { refresh() }, [labId, period])
  const BarRows = ({ rows, label, valueKey = 'total' }) => <div className="analytics-bars" role="img" aria-label={label}>{rows?.length ? rows.map((row, index) => { const value = Number(row[valueKey] || 0); const max = Math.max(1, ...rows.map((item) => Number(item[valueKey] || 0))); const title = row.application || row.laboratory || row.computer || row.date; return <div className="analytics-bar-row" key={`${title}-${index}`}><span>{title}</span><div className="analytics-bar-track"><i style={{ width: `${Math.max(value ? 3 : 0, value / max * 100)}%` }} /></div><strong>{value}</strong></div> }) : <EmptyState title="No records in this view" detail="No matching database records were returned." />}</div>
  return <><PageHeading eyebrow="MAINTENANCE INSIGHTS" title="Fault and repair analytics" description={isCloudMode() ? 'Aggregations from authorized institutional records.' : 'Aggregations are calculated from persisted demonstration records. They are illustrative and not institutional performance claims.'} action={<span className="sample-label">{isCloudMode() ? 'INSTITUTIONAL DATA' : 'DEMO DATA'}</span>} /><div className="analytics-filters"><label>Period<select value={period} onChange={(e) => setPeriod(e.target.value)}><option value="7d">Last 7 days</option><option value="30d">Last 30 days</option><option value="all">All records</option></select></label><label>Laboratory<select value={labId} onChange={(e) => setLabId(e.target.value)}><option value="">All demonstration labs</option>{labs.map((lab) => <option key={lab.id} value={lab.id}>{lab.name}</option>)}</select></label></div>{loading && <LoadingState />}{error && <ErrorState error={error} retry={refresh} />}{data && <><div className="metric-grid"><MetricCard label="Faults reported" value={data.faults.total_reported_in_period} note={`${data.period} reporting window`} tone="blue" icon="alert" /><MetricCard label="Repair attempts" value={data.repairs.attempts_created_in_period} note="Created in selected period" tone="purple" icon="wrench" /><MetricCard label="Verified repairs" value={data.repairs.verified_during_period} note={`Verification rate ${data.repairs.verification_rate_percent}%`} tone="green" icon="check" /><MetricCard label="Verified knowledge" value={data.knowledge.eligible_verified_entries} note={`${data.knowledge.created_in_period} created in period`} tone="amber" icon="book" /></div><div className="analytics-grid"><GlassPanel><h2>Fault status</h2><BarRows label="Fault status counts" rows={Object.entries(data.faults.status_distribution).map(([application, total]) => ({ application, total }))} /></GlassPanel><GlassPanel><h2>By application</h2><BarRows label="Faults by application" rows={data.faults.applications} /></GlassPanel><GlassPanel><h2>Most affected computers</h2><BarRows label="Most affected computers" rows={data.faults.most_affected_computers.map((row) => ({ ...row, computer: `${row.computer} · ${row.laboratory}`, total: row.faults }))} /></GlassPanel><GlassPanel><h2>Laboratory reports</h2><BarRows label="Faults by lab" rows={data.faults.laboratories.map((row) => ({ ...row, total: row.faults }))} /></GlassPanel><GlassPanel><h2>30 day activity</h2><BarRows label="Faults reported by day" rows={data.trends_last_30_days} valueKey="faults_reported" /></GlassPanel><GlassPanel><h2>Potential recurrence signals</h2>{data.faults.potential_recurrences.length ? data.faults.potential_recurrences.map((row, index) => <div className="recurrence-row" key={`${row.application}-${index}`}><strong>{row.application || 'General'} · {row.kind.replaceAll('_', ' ')}</strong><span>{row.report_count} related reports across {row.computer_count} computers</span><small>{row.interpretation}</small></div>) : <EmptyState title="No potential recurrence groups" detail="No repeated normalized application and symptom groups were found." />}</GlassPanel></div><p className="helper-note">Average/median resolution time uses resolved records with valid report and resolution timestamps. Recurrence groups are possible similarities, not confirmed shared causes.</p></>}</>
}

function SettingsPage({ health, actor, users, setActor }) {
  return <><PageHeading eyebrow="PREFERENCES" title="Settings" description={isCloudMode() ? "Institutional access and connection information." : "Demo environment and connection information for this LabNexus instance."} /><div className="settings-grid">{isPublicDemo ? <GlassPanel><div className="panel-heading"><div><p className="panel-kicker">PUBLIC DEMONSTRATION</p><h2>Fictional sample data</h2></div><span className="feature-icon feature-icon--purple"><Icon name="info" size={18} /></span></div><p className="settings-copy">This hosted demo is read-only. Demo role selection and record-changing operations are unavailable. Real computer monitoring is limited to the local installation.</p></GlassPanel> : <GlassPanel><div className="panel-heading"><div><p className="panel-kicker">{isCloudMode() ? "STAFF ROLE" : "DEMO ROLE"}</p><h2>{isCloudMode() ? "Institutional access" : "Local evaluation access"}</h2></div><span className="feature-icon feature-icon--purple"><Icon name="user" size={18} /></span></div><p className="settings-copy">Signed in as {actor?.name} · {actor?.role === 'faculty' ? 'Lab Faculty' : actor?.role?.replaceAll('_', ' ')}. Access is managed by an administrator.</p></GlassPanel>}<GlassPanel><div className="panel-heading"><div><p className="panel-kicker">SERVICE STATUS</p><h2>Backend connection</h2></div><span className="feature-icon feature-icon--blue"><Icon name="pulse" size={18} /></span></div><div className="settings-health"><StatusPill value={health.state === 'connected' ? 'healthy' : health.state === 'connecting' ? 'unchecked' : 'offline'} /><strong>{health.label}</strong></div><p className="settings-copy">{health.detail}</p><p className="settings-footnote">Application v{frontendPackage.version} · API requests use the relative <code>/api</code> path.</p></GlassPanel></div></>
}

function ComputerDetailsPage() {
  const { computerId } = useParams()
  const detail = useResource(`/api/computers/${computerId}`)
  const history = useResource(`/api/computers/${computerId}/history?limit=20`)
  const navigate = useNavigate()
  const [qr, setQr] = useState(null); const [qrError, setQrError] = useState(''); const [qrBusy, setQrBusy] = useState(false)
  const generateQr = async () => { setQrBusy(true); setQrError(''); try { setQr(await getComputerQrCode(computerId)) } catch (e) { setQrError(e.message) } finally { setQrBusy(false) } }
  return <><button className="back-link" onClick={() => navigate('/computers')}><Icon name="arrow-left" size={15} /> All computers</button>{detail.loading && <LoadingState />}{!detail.loading && <ErrorState error={detail.error} retry={detail.refresh} />}{detail.data && <><PageHeading eyebrow={detail.data.lab.name} title={detail.data.pc_code} description={`${detail.data.hostname || 'Hostname not reported'} · ${detail.data.operating_system || 'Operating system not reported'}`} action={<StatusPill value={detail.data.status} />} /><div className="detail-facts detail-facts--page"><span><small>Last heartbeat</small><strong>{detail.data.last_seen_at ? new Date(detail.data.last_seen_at).toLocaleString() : 'Not reported'}</strong></span><span><small>Active faults</small><strong>{detail.data.active_fault_count}</strong></span><span><small>Data type</small><strong>{detail.data.is_demo ? 'Illustrative demo data' : 'Registered record'}</strong></span></div><GlassPanel className="qr-card"><div><p className="panel-kicker">COMPUTER IDENTIFICATION</p><h2>QR code for {detail.data.pc_code}</h2><p>Encodes a LabNexus details page URL only. No credentials or diagnostic information are embedded.</p><button className="button button--primary" onClick={generateQr} disabled={qrBusy}>{qrBusy ? 'Generating…' : qr ? 'Refresh QR code' : 'Generate QR code'}</button>{qrError && <ErrorState error={qrError} />}{qr && <><p><a href={qr.destination_url}>{qr.destination_url}</a></p><a className="button button--quiet" href={qr.qr_code_data_url} download={`${qr.pc_code.toLowerCase()}-labnexus-qr.png`}>Download PNG</a></>}</div>{qr && <img src={qr.qr_code_data_url} alt={`QR code linking to ${qr.pc_code} details`} width="180" height="180" />}</GlassPanel><GlassPanel><div className="panel-heading"><div><p className="panel-kicker">DIAGNOSTICS</p><h2>Latest recorded checks</h2></div></div>{detail.data.diagnostic_summaries.length ? <div className="check-list">{detail.data.diagnostic_summaries.map((check) => <div className="check-row" key={`${check.check_name}:${check.checked_at}`}><span>{check.check_name.replaceAll('_', ' ')}</span><StatusPill value={check.result} /><small>{check.data_source}</small></div>)}</div> : <EmptyState title="No diagnostic results" detail="Missing checks are not treated as passed." />}</GlassPanel><GlassPanel className="table-panel"><div className="panel-heading"><div><p className="panel-kicker">MAINTENANCE HISTORY</p><h2>Faults and repair attempts</h2></div></div>{history.loading ? <LoadingState /> : history.error ? <ErrorState error={history.error} retry={history.refresh} /> : history.data?.items.length ? history.data.items.map((fault) => <div className="history-fault" key={fault.id}><div className="history-fault__head"><strong>{fault.title}</strong><StatusPill value={fault.status} /></div><p>{fault.reported_symptoms}</p>{fault.repairs.map((repair) => <div className="history-repair" key={repair.id}><Icon name="wrench" size={15} /><span>{repair.repair_description}</span><StatusPill value={repair.verification_status} /></div>)}</div>) : <EmptyState title="No maintenance history" detail="No fault records are associated with this computer." />}</GlassPanel></>}</>
}

function useMonitoringDirectory(computerId = null) {
  const [directory, dispatch] = useReducer(monitoringDirectoryReducer, initialMonitoringDirectory)
  const controller = useRef(null)
  const refresh = useCallback(async ({ quiet = false } = {}) => {
    if (isCloudMode() && quiet && controller.current && !controller.current.signal.aborted) return
    controller.current?.abort()
    const requestController = new AbortController()
    controller.current = requestController
    if (!quiet) dispatch({ type: 'refresh_started' })
    try {
      const result = await getRegisteredMonitoringDevices({ signal: requestController.signal, computerId })
      if (!requestController.signal.aborted) dispatch({ type: 'refresh_succeeded', items: result.items })
    } catch (failure) {
      if (!requestController.signal.aborted) dispatch({ type: 'refresh_failed', message: failure.message, clear: isCloudMode() && [401, 403, 404].includes(failure.status) })
    } finally {
      if (controller.current === requestController) controller.current = null
    }
  }, [computerId])
  useEffect(() => {
    refresh()
    if (isCloudMode()) {
      const stop = pollVisible(() => refresh({ quiet: true }), computerId == null ? 30000 : 60000)
      return () => { stop(); controller.current?.abort() }
    }
    const timer = window.setInterval(() => refresh({ quiet: true }), 30000)
    return () => { window.clearInterval(timer); controller.current?.abort() }
  }, [refresh, computerId])
  return { devices: directory.items, loading: directory.loading, error: directory.error, refresh }
}

function MonitoringDirectoryPage({ isolatedFullDemo = false, role, cloudAgentEnabled }) {
  if (isPublicDemo) return <MonitoringLocalOnlyNotice />
  if (isolatedFullDemo) return <SampleMonitoringPage />
  if (isCloudMode()) return <CloudMonitoringDirectoryPage role={role} enabled={cloudAgentEnabled} />
  return <LocalMonitoringDirectoryPage />
}

function SampleMonitoringPage() {
  const { data, loading, error, refresh } = useResource('/api/computers?limit=100')
  return <>
    <PageHeading eyebrow="FICTIONAL SAMPLE DATA" title="Computer monitoring" description="Review stored sample health and diagnostic history. No physical agents are connected in this demonstration." />
    {loading && <LoadingState />}{error && <ErrorState error={error} retry={refresh} />}
    {data && <GlassPanel className="table-panel"><div className="table-scroll"><table>
      <thead><tr><th>Computer</th><th>Recorded health</th><th>Diagnostics</th></tr></thead>
      <tbody>{data.items.map(computer => <tr key={computer.id}><td>{computer.pc_code}</td>
        <td><StatusPill value={computer.status} /></td><td><Link className="subtle-link" to={`/computers/${computer.id}`}>View sample checks</Link></td></tr>)}</tbody>
    </table></div></GlassPanel>}
  </>
}

function SampleMonitoringRedirect() {
  const { computerId } = useParams()
  return <Navigate to={`/computers/${computerId}`} replace />
}

function MonitoringLocalOnlyNotice() {
  return <><PageHeading eyebrow="LOCAL INSTALLATION ONLY" title="Computer monitoring" description="Real-device monitoring is available only in the authorized local LabNexus installation." /><GlassPanel><EmptyState title="Not available in the hosted demonstration" detail={LOCAL_MONITORING_NOTICE} /></GlassPanel></>
}

const CloudMonitoringDeviceRow = memo(function CloudMonitoringDeviceRow({ device }) {
  return <div className="check-row"><Link to={`/monitoring/${device.computer_id}`}>{device.display_name || device.pc_code} · {device.lab_name}</Link><span>{device.awaiting_first_connection ? 'Awaiting connection' : device.connection_status} · {device.diagnostic_data_state}</span><StatusPill value={device.diagnostic_status} /></div>
})

function CloudMonitoringDirectoryPage({ role, enabled }) {
  const { devices, loading, error, refresh } = useMonitoringDirectory()
  const manageable = enabled && ['admin', 'lab_assistant'].includes(role)
  return <><PageHeading eyebrow="INSTITUTIONAL MONITORING" title="Computer monitoring" description={enabled ? "Authorized device records and authenticated monitoring reports." : "Review authorized stored device records. Cloud enrollment is disabled."} action={manageable ? <MonitoringDeviceOnboarding refresh={refresh} /> : undefined} />
    {loading ? <LoadingState /> : error ? <ErrorState error={error} retry={refresh} /> : <GlassPanel>
      {devices.length ? devices.map(device => <CloudMonitoringDeviceRow key={device.computer_id} device={device} />) : <EmptyState title="No registered devices" detail={manageable ? "Register an authorized device using Add device." : "No devices are registered within your assigned laboratories."} />}
    </GlassPanel>}</>
}

function LocalMonitoringDirectoryPage() {
  const { devices, loading, error, refresh } = useMonitoringDirectory()
  const location = useLocation()
  const [access, setAccess] = useState({ loading: true, authenticated: false, error: '' })
  const [deviceSearch, setDeviceSearch] = useState('')
  const [deviceLab, setDeviceLab] = useState('')
  const [deviceOs, setDeviceOs] = useState('')
  const [deviceConnection, setDeviceConnection] = useState('')
  const [deviceOrder, setDeviceOrder] = useState('date-newest')
  const [deleteNotice, setDeleteNotice] = useState('')
  const labOptions = [...new Set(devices.map((device) => device.lab_name))].sort()
  const osOptions = [...new Set(devices.map((device) => device.operating_system).filter(Boolean))].sort()
  const filteredDevices = sortMonitoringDevices(devices.filter((device) => {
    const query = deviceSearch.trim().toLowerCase()
    return (!query || `${device.pc_code} ${device.display_name || ''} ${device.lab_name}`.toLowerCase().includes(query))
      && (!deviceLab || device.lab_name === deviceLab)
      && (!deviceOs || device.operating_system === deviceOs)
      && (!deviceConnection || device.connection_status === deviceConnection)
  }), deviceOrder)
  const deviceStats = {
    online: devices.filter((device) => device.connection_status === 'online').length,
    offline: devices.filter((device) => device.connection_status === 'offline').length,
    awaiting: devices.filter((device) => device.awaiting_first_connection).length,
    attention: devices.filter((device) => ['attention', 'critical'].includes(device.diagnostic_status)).length,
  }
  const checkAccess = useCallback(async ({ quiet = false } = {}) => {
    if (!quiet) setAccess((current) => ({ ...current, loading: true, error: '' }))
    try {
      const result = await getMonitoringSession()
      setAccess({ loading: false, authenticated: result.authenticated, error: '' })
    } catch (failure) {
      setAccess({ loading: false, authenticated: false, error: failure.message })
    }
  }, [])
  useEffect(() => {
    checkAccess()
    const timer = window.setInterval(() => checkAccess({ quiet: true }), 30000)
    return () => window.clearInterval(timer)
  }, [checkAccess])
  useEffect(() => {
    if (typeof BroadcastChannel === 'undefined') return undefined
    const channel = new BroadcastChannel('labnexus-monitoring-session')
    channel.onmessage = (event) => {
      if (event.data?.type === 'device_deleted') {
        setDeleteNotice(event.data.message || 'A device was removed from the active registry. Historical records were kept.')
        refresh({ quiet: true })
      }
    }
    return () => channel.close()
  }, [refresh])
  const logout = async () => {
    try {
      await deleteMonitoringSession()
      setAccess({ loading: false, authenticated: false, error: '' })
      if (typeof BroadcastChannel !== 'undefined') {
        const channel = new BroadcastChannel('labnexus-monitoring-session')
        channel.postMessage({ type: 'logged_out' })
        channel.close()
      }
    } catch (failure) {
      setAccess((current) => ({ ...current, error: failure.message }))
    }
  }
  return <>
    <PageHeading eyebrow="AUTHORIZED LOCAL PILOT" title="Computer monitoring" description="Registered real devices remain listed whether their agents are online or offline. Authenticate once to access device diagnostics across this browser session." action={access.authenticated ? <MonitoringDeviceOnboarding refresh={refresh} /> : <span className="monitoring-auth-hint">Verify monitoring access to register devices</span>} />
    {deleteNotice && <p className="monitoring-delete-success" role="status">{deleteNotice}</p>}
    {location.state?.monitoringNotice && <p className="monitoring-delete-success" role="status">{location.state.monitoringNotice}</p>}
    <div className="monitoring-access-status" aria-live="polite"><span><Icon name="shield" size={16} /> Monitoring access: <strong>{access.loading ? 'Checking…' : access.authenticated ? 'Configured' : 'Not configured'}</strong></span>{access.authenticated && <button className="button button--quiet" onClick={logout}>Lock monitoring</button>}</div>
    {access.error && <ErrorState error={access.error} retry={() => checkAccess()} />}
    {error && <ErrorState error={devices.length ? `${error} Previously loaded registrations are still shown.` : error} retry={() => refresh()} />}
    {loading && devices.length === 0 && <LoadingState label="Loading registered monitoring devices…" />}
    {devices.length > 0 && <>
      <div className="monitoring-device-stats" aria-label="Monitoring device summary">
        <div><strong>{devices.length}</strong><span>Registered</span></div><div><strong>{deviceStats.online}</strong><span>Online</span></div><div><strong>{deviceStats.offline}</strong><span>Offline</span></div><div><strong>{deviceStats.awaiting}</strong><span>Awaiting first heartbeat</span></div><div><strong>{deviceStats.attention}</strong><span>Attention or critical health</span></div>
      </div>
      <div className="monitoring-device-filters" aria-label="Filter registered devices">
        <label className="monitoring-device-search"><span className="sr-only">Search devices</span><Icon name="search" size={16} /><input value={deviceSearch} onChange={(event) => setDeviceSearch(event.target.value)} placeholder="Search devices or laboratories" /></label>
        <label><span className="sr-only">Filter by laboratory</span><select value={deviceLab} onChange={(event) => setDeviceLab(event.target.value)}><option value="">All laboratories</option>{labOptions.map((lab) => <option key={lab}>{lab}</option>)}</select></label>
        <label><span className="sr-only">Filter by operating system</span><select value={deviceOs} onChange={(event) => setDeviceOs(event.target.value)}><option value="">All operating systems</option>{osOptions.map((os) => <option key={os}>{os}</option>)}</select></label>
        <label><span className="sr-only">Filter by connection status</span><select value={deviceConnection} onChange={(event) => setDeviceConnection(event.target.value)}><option value="">All connection states</option><option value="online">Online</option><option value="offline">Offline</option></select></label>
        <label className="monitoring-sort-filter"><span className="sr-only">Filter / Sort registered devices</span><select value={deviceOrder} onChange={(event) => setDeviceOrder(event.target.value)} aria-label="Filter / Sort registered devices"><option value="date-newest">Date Added – Newest First</option><option value="date-oldest">Date Added – Oldest First</option><option value="name-az">Alphabetical Order – A to Z</option><option value="name-za">Alphabetical Order – Z to A</option></select></label>
      </div>
      <div className="monitoring-directory" aria-label="Registered monitoring devices">
        {filteredDevices.map((device) => <div className="monitoring-directory-card glass" key={device.computer_id}>
          <span className="monitoring-directory-card__icon"><Icon name="laptop" size={22} /></span>
          <div className="monitoring-directory-card__content">
            <Link className="monitoring-directory-card__name" to={`/monitoring/${device.computer_id}`}><strong>{device.display_name || device.pc_code}</strong></Link>
            <Link className="monitoring-directory-card__link" to={`/monitoring/${device.computer_id}`}>
              <span className="monitoring-directory-card__identity"><small>{device.pc_code} · {device.lab_name}{device.operating_system ? ` · ${device.operating_system}` : ''}</small>{device.credential_status === 'deactivated' ? <small className="monitoring-directory-card__note">Monitoring deactivated</small> : device.awaiting_first_connection ? <small className="monitoring-directory-card__note">Awaiting first heartbeat</small> : <small>Last heartbeat: {device.last_seen_at ? new Date(device.last_seen_at).toLocaleString() : 'Never reported'}</small>}<small>Agent: {device.credential_status === 'active' ? 'Credential active' : device.credential_status === 'awaiting_enrollment' ? 'Setup awaiting first connection' : device.credential_status === 'enrollment_expired' ? 'Setup package expired' : device.credential_status === 'deactivated' ? 'Device deactivated' : 'Credential revoked'}</small></span>
              <span className={`monitoring-connection monitoring-connection--${device.connection_status}`} role="status"><i aria-hidden="true" />{device.connection_status}</span>
              <span className="monitoring-directory-card__health"><small>Recorded health</small><StatusPill value={device.diagnostic_status} /><small>{device.diagnostic_data_state === 'stale' ? 'Diagnostics stale' : device.diagnostic_data_state === 'unavailable' ? 'No diagnostics received' : 'Recent diagnostics'}</small></span><Icon name="chevron-right" size={18} />
            </Link>
          </div>
        </div>)}
        {filteredDevices.length === 0 && <GlassPanel><EmptyState title="No matching devices" detail="Adjust the search or filters to view registered computers." /></GlassPanel>}
      </div>
    </>}
    {!loading && !error && devices.length === 0 && <GlassPanel><EmptyState title="No monitoring devices registered" detail="Use Add device to register an existing real computer or prepare a new device. Secure LAN monitoring must be enabled before a setup package can be issued." /></GlassPanel>}
    <GlassPanel className="monitoring-registration-note"><strong>Guided setup</strong><p>Register a computer, download its short-lived private setup package, install the read-only agent on that computer, and wait for its authenticated heartbeat. Real device records are separate from fictional demo data.</p></GlassPanel>
    <p className="monitoring-updated">Registry and connection status refresh every 30 seconds. Connection status uses the configured authenticated heartbeat timeout; it is separate from diagnostic health.</p>
  </>
}

function MonitoringCredentialManagement({ device, refresh, onRevoked, onDeleted }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [form, setForm] = useState({ display_name: device.display_name || '', operating_system: device.operating_system || '', description: device.description || '' })
  useEffect(() => setForm({ display_name: device.display_name || '', operating_system: device.operating_system || '', description: device.description || '' }), [device.computer_id, device.display_name, device.operating_system, device.description])
  const saveMetadata = async (event) => {
    event.preventDefault(); setError(''); setMessage(''); setBusy(true)
    try {
      await updateMonitoringDevice(device.computer_id, { display_name: form.display_name || null, operating_system: form.operating_system || null, description: form.description || null })
      await refresh(); setMessage('Device details saved.')
    } catch (failure) { setError(failure.message) } finally { setBusy(false) }
  }
  const manage = async () => {
    setError(''); setMessage(''); setBusy(true)
    try {
      if (device.credential_status === 'active') {
        if (!window.confirm(`Revoke this agent credential for ${device.pc_code}? Its history will remain in LabNexus, but the device will stop sending observations.`)) return
        await revokeMonitoringDevice(device.computer_id)
        await refresh()
        onRevoked()
      } else {
        if (device.credential_status === 'awaiting_enrollment' && !window.confirm(`Create a fresh one-use setup package for ${device.pc_code}? Any previous package will stop working.`)) return
        if (['revoked', 'deactivated'].includes(device.credential_status) && !window.confirm(`Reprovision ${device.pc_code} with a new device credential? This does not affect its stored history.`)) return
        await downloadExistingAgentSetup(device.computer_id, device.pc_code)
        await refresh()
        setMessage('The private one-use setup package was downloaded. Move it only to this registered computer.')
      }
    } catch (failure) { setError(failure.message) } finally { setBusy(false) }
  }
  const rotate = async () => {
    if (!window.confirm(`Replace the credential for ${device.pc_code}? The old agent will stop immediately; install the new private setup package only on this device.`)) return
    setError(''); setMessage(''); setBusy(true)
    try { await downloadRotatedAgentSetup(device.computer_id, device.pc_code); await refresh(); setMessage('Credential rotated. Install the new private setup package.') }
    catch (failure) { setError(failure.message) } finally { setBusy(false) }
  }
  return <GlassPanel className="monitoring-credential-management"><div><p className="panel-kicker">DEVICE MANAGEMENT</p><strong>{device.credential_status === 'active' ? 'Agent credential active' : device.credential_status === 'awaiting_enrollment' ? 'Awaiting agent enrollment' : device.credential_status === 'enrollment_expired' ? 'Setup package expired' : device.credential_status === 'deactivated' ? 'Device deactivated' : 'Agent credential revoked or unavailable'}</strong><p>Deactivation revokes agent access and stops new reports. Existing diagnostics, faults, repairs and knowledge provenance remain stored.</p></div><form className="monitoring-device-edit" onSubmit={saveMetadata}><label>Display name<input maxLength={120} value={form.display_name} onChange={(event) => setForm({ ...form, display_name: event.target.value })} /></label><label>Operating system<input maxLength={160} value={form.operating_system} onChange={(event) => setForm({ ...form, operating_system: event.target.value })} placeholder="e.g. macOS 15" /></label><label>Description<textarea maxLength={1000} rows={2} value={form.description} onChange={(event) => setForm({ ...form, description: event.target.value })} /></label><button className="button button--quiet" disabled={busy}>Save device details</button></form><div className="monitoring-credential-management__actions"><button className={device.credential_status === 'active' ? 'button button--danger' : 'button button--primary'} onClick={manage} disabled={busy}>{busy ? 'Working…' : device.credential_status === 'active' ? 'Deactivate device and revoke agent' : 'Download Agent Setup'}</button>{isCloudMode() && device.credential_status === 'active' && <button className="button button--quiet" onClick={rotate} disabled={busy}>Rotate credential</button>}<DeleteMonitoringDeviceButton device={device} onDeleted={onDeleted} /></div>{error && <p role="alert" className="monitoring-onboarding__error">{error}</p>}{message && <p role="status" className="monitoring-credential-management__message">{message}</p>}</GlassPanel>
}

function MonitoringComputerPage({ role, cloudAgentEnabled }) {
  if (isPublicDemo) return <MonitoringLocalOnlyNotice />
  return <LocalMonitoringComputerPage role={role} cloudAgentEnabled={cloudAgentEnabled} />
}

function LocalMonitoringComputerPage({ role, cloudAgentEnabled }) {
  const { computerId } = useParams()
  const navigate = useNavigate()
  const directory = useMonitoringDirectory(isCloudMode() ? Number(computerId) : null)
  const selected = directory.devices.find((device) => String(device.computer_id) === computerId)
  const [session, dispatch] = useReducer(monitoringSessionReducer, initialMonitoringSession)
  const { token, computer, authenticated, sessionChecked, loading, error } = session
  const requestController = useRef(null)
  const mounted = useRef(true)

  const loadAuthorizedDetails = useCallback(async ({ background = false } = {}) => {
    if (isCloudMode() && background && requestController.current && !requestController.current.signal.aborted) return
    requestController.current?.abort()
    const controller = new AbortController()
    requestController.current = controller
    if (!background) dispatch({ type: 'details_loading' })
    try {
      const result = await getMonitoringStatus(undefined, Number(computerId), { signal: controller.signal })
      if (controller.signal.aborted) return
      const matched = result.items.find((item) => item.computer_id === Number(computerId))
      if (!matched) throw Object.assign(new Error('No monitoring details were returned for this registered computer.'), { status: 404 })
      const refreshed = isCloudMode() ? matched : { ...matched, generated_at: result.generated_at }
      dispatch({ type: 'refresh_succeeded', computer: refreshed })
    } catch (failure) {
      if (controller.signal.aborted) return
      if (background || [401, 403, 503].includes(failure.status)) dispatch({ type: 'refresh_failed', message: failure.message, status: failure.status, clear: isCloudMode() && failure.status === 404 })
      else dispatch({ type: 'configure_failed', message: failure.message, status: failure.status })
    } finally {
      if (requestController.current === controller) requestController.current = null
    }
  }, [computerId])

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false; requestController.current?.abort() }
  }, [])
  useEffect(() => {
    requestController.current?.abort()
    const controller = new AbortController()
    dispatch({ type: 'device_changed' })
    dispatch({ type: 'session_check_started' })
    getMonitoringSession({ signal: controller.signal }).then((result) => {
      if (controller.signal.aborted) return
      dispatch({ type: 'session_checked', authenticated: result.authenticated })
      if (result.authenticated) loadAuthorizedDetails()
    }).catch((failure) => {
      if (!controller.signal.aborted) dispatch({ type: 'session_check_failed', message: failure.message })
    })
    return () => { controller.abort(); requestController.current?.abort() }
  }, [computerId, loadAuthorizedDetails])
  useEffect(() => {
    if (!authenticated || !computer || (computer.monitoring_enabled === false && !isCloudMode())) return undefined
    if (isCloudMode()) {
      const stop = pollVisible(() => loadAuthorizedDetails({ background: true }), 30000)
      return () => { stop(); requestController.current?.abort() }
    }
    const timer = window.setInterval(() => loadAuthorizedDetails({ background: true }), 30000)
    return () => { window.clearInterval(timer); requestController.current?.abort() }
  }, [authenticated, Boolean(computer), computer?.monitoring_enabled, loadAuthorizedDetails])

  useEffect(() => {
    if (typeof BroadcastChannel === 'undefined') return undefined
    const channel = new BroadcastChannel('labnexus-monitoring-session')
    channel.onmessage = (event) => {
      if (event.data?.type === 'logged_out') {
        requestController.current?.abort()
        dispatch({ type: 'session_expired' })
      } else if (event.data?.type === 'device_deleted' && String(event.data.computer_id) === String(computerId)) {
        requestController.current?.abort()
        dispatch({ type: 'device_changed' })
        navigate('/monitoring', { state: { monitoringNotice: event.data.message || 'This device was removed from the active registry. Historical records were kept.' } })
      }
    }
    return () => channel.close()
  }, [computerId, navigate])

  const verifyAndLoad = async () => {
    if (!token.trim()) { dispatch({ type: 'configure_failed', message: 'Enter the locally configured monitoring operator token.' }); return }
    requestController.current?.abort()
    const controller = new AbortController()
    requestController.current = controller
    dispatch({ type: 'configure_started' })
    try {
      await createMonitoringSession(token.trim(), { signal: controller.signal })
      if (!mounted.current || controller.signal.aborted) return
      dispatch({ type: 'session_authenticated' })
      await loadAuthorizedDetails()
    } catch (failure) {
      if (!mounted.current || controller.signal.aborted) return
      dispatch({ type: 'configure_failed', message: failure.message, status: failure.status })
    }
  }

  const lockMonitoring = async () => {
    requestController.current?.abort()
    try {
      await deleteMonitoringSession()
      dispatch({ type: 'session_expired' })
      if (typeof BroadcastChannel !== 'undefined') {
        const channel = new BroadcastChannel('labnexus-monitoring-session')
        channel.postMessage({ type: 'logged_out' })
        channel.close()
      }
    } catch (failure) {
      dispatch({ type: 'refresh_failed', message: failure.message })
      loadAuthorizedDetails({ background: true })
    }
  }

  const backToDevices = () => {
    requestController.current?.abort(); dispatch({ type: 'device_changed' }); navigate('/monitoring')
  }
  return <>
    {!(authenticated && computer) && <button className="back-link" onClick={backToDevices}><Icon name="arrow-left" size={15} /> Back to devices</button>}
    {directory.error && !selected && <ErrorState error={directory.error} retry={() => directory.refresh()} />}
    {directory.loading && !selected && <LoadingState label="Loading registered computer…" />}
    {!directory.loading && !directory.error && !selected && <GlassPanel><EmptyState title="Registered computer not found" detail="This computer is not present in the local monitoring registry. No other device was selected." /></GlassPanel>}
    {selected && <>
      {!(authenticated && computer) && <PageHeading eyebrow={selected.lab_name} title={selected.display_name || selected.pc_code} description={`${selected.pc_code} · ${selected.operating_system || 'Operating system not reported'} · ${authenticated ? 'Authorized monitoring session.' : 'Device diagnostics require operator verification.'}`} action={<span className={`monitoring-connection monitoring-connection--${selected.connection_status}`} role="status"><i aria-hidden="true" />{selected.connection_status}</span>} />}
      {authenticated && <>{error && <p className="helper-note" role="status">{error}</p>}{computer && <MonitoringDevicePanel computer={computer} />}
        <div className="monitoring-detail-actions"><span className="security-note"><Icon name="shield" size={15} /> {isCloudMode() ? "Staff-authorized session" : "Persistent operator session"} · details refresh every 30 seconds</span>{!isCloudMode() && <button className="button button--quiet" onClick={lockMonitoring}>Lock monitoring</button>}</div>
        {!computer && loading && <LoadingState label="Loading authorized computer diagnostics…" />}</>}
      {authenticated && computer && (!isCloudMode() || (cloudAgentEnabled && ['admin', 'lab_assistant'].includes(role))) && <MonitoringCredentialManagement device={{ ...selected, ...computer }} refresh={directory.refresh} onRevoked={backToDevices} onDeleted={async (deleted) => { const message = `${deleted.display_name || deleted.pc_code} was removed from the active device registry. Historical records were kept.`; requestController.current?.abort(); dispatch({ type: 'device_changed' }); announceMonitoringDeviceDeletion(deleted, message); await directory.refresh(); navigate('/monitoring', { state: { monitoringNotice: message } }) }} />}
      {!authenticated && !sessionChecked && <LoadingState label="Checking monitoring access…" />}
      {!authenticated && sessionChecked && isCloudMode() && <ErrorState error={error || "Staff monitoring access is required."} />}{!authenticated && sessionChecked && !isCloudMode() && <GlassPanel className="monitoring-device-access"><div><p className="panel-kicker">OPERATOR VERIFICATION</p><h2>Configure monitoring access</h2><p>Registration proves that this device is part of the local directory. Enter the installation-level operator token once to create a persistent, expiring browser session. The device agent token is not used here.</p><form onSubmit={(event) => { event.preventDefault(); verifyAndLoad() }} className="monitoring-access__form"><label>Monitoring operator token<input aria-label="Monitoring operator token" type="password" autoComplete="off" value={token} onChange={(event) => dispatch({ type: 'token_changed', token: event.target.value })} placeholder="Enter configured operator token" /></label><button className="button button--primary" disabled={loading}>{loading ? 'Verifying…' : 'Configure'}</button></form>{error && <ErrorState error={error} retry={() => verifyAndLoad()} />}</div></GlassPanel>}
    </>}
  </>
}

function NotFoundPage() { return <GlassPanel className="not-found"><span className="feature-icon feature-icon--purple"><Icon name="search" size={20} /></span><h1>Page not found</h1><Link className="button button--primary" to="/">Return to overview</Link></GlassPanel> }

export default function App() {
  const [health, setHealth] = useState({ state: 'connecting', label: 'Connecting', detail: 'Checking the LabNexus API…' })
  const [theme, setTheme] = useState(getInitialTheme)
  const [users] = useState([])
  const [staff, setStaff] = useState(null)
  const [workspace, setWorkspace] = useState('live')
  const demo = workspace === 'demo'
  function switchWorkspace(next) {
    setWorkspace(selectWorkspace(next, staff))
    navigate('/', { replace: true })
  }
  function clearStaff() {
    setWorkspace(selectWorkspace('live'))
    setStaff(null)
  }
  const { aiConsent, consentSessionId, onAiConsentChange, resetConsent } = useGroqConsent(staff)
  const [isolatedFullDemo, setIsolatedFullDemo] = useState(null)
  useEffect(() => {
    let active = true
    setIsolatedFullDemo(staff && !isHostedPreview ? null : false)
    if (staff && isCloudMode()) setIsolatedFullDemo(false)
    else if (staff && !isHostedPreview) getVoiceStatus()
      .then(status => { if (active) setIsolatedFullDemo(status.isolated_full_demo === true) })
      .catch(() => { if (active) setIsolatedFullDemo(false) })
    return () => { active = false }
  }, [staff])
  const [authReady, setAuthReady] = useState(isHostedPreview)
  const [authError, setAuthError] = useState('')
  const navigate = useNavigate()
  const [authAttempt, setAuthAttempt] = useState(0)
  const [authUnavailable, setAuthUnavailable] = useState(false)
  useEffect(() => {
    if (isHostedPreview) return
    let active = true
    setAuthUnavailable(false)
    setAuthReady(false)
    getStaffSession().then(data => { if (active) setStaff(data) })
      .catch(error => {
        if (!active) return
        if (error.status === 401) clearExpiredGroqConsent()
        else if (isCloudMode()) setAuthUnavailable(true)
      })
      .finally(() => { if (active) setAuthReady(true) })
    return () => { active = false }
  }, [authAttempt])
  useEffect(() => {
    if (staff?.runtime_mode !== 'cloud') return
    const remaining = Date.parse(staff.session_expires_at) - Date.now()
    if (!Number.isFinite(remaining)) return
    const timer = window.setTimeout(() => window.dispatchEvent(new Event('labnexus:staff-expired')), Math.max(0, remaining))
    return () => window.clearTimeout(timer)
  }, [staff])
  const actor = staff ? { id: staff.id, role: staff.role, name: staff.username } : null
  const setActor = () => {} // Local privileges come exclusively from the server session.
  async function logout() {
    try { await signOutStaff(); resetConsent(); clearStaff(); setAuthError(''); navigate('/complaints') }
    catch (error) {
      if (error.status === 401) { resetConsent(); clearStaff(); setAuthError(''); navigate('/complaints') }
      else setAuthError(error.message)
    }
  }
  useEffect(() => {
    const expired = () => { clearStaff(); navigate('/complaints') }
    window.addEventListener('labnexus:staff-expired', expired)
    return () => window.removeEventListener('labnexus:staff-expired', expired)
  }, [navigate])
  useLayoutEffect(() => { applyTheme(theme) }, [theme])
  useEffect(() => {
    let active = true
    let pending = false
    const refresh = async () => {
      if (pending || (isCloudMode() && document.hidden)) return
      pending = true
      try {
        const next = await getHealth()
        if (active) setHealth(next)
      } finally { pending = false }
    }
    refresh()
    const timer = window.setInterval(refresh, 60000)
    document.addEventListener('visibilitychange', refresh)
    return () => { active = false; window.clearInterval(timer); document.removeEventListener('visibilitychange', refresh) }
  }, [])
  if (!authReady) return <LoadingState label="Checking access…" />
  if (authUnavailable) return <ErrorState error="Cloud access is temporarily unavailable. The backend may be starting. Retry without signing in again." retry={() => setAuthAttempt(value => value + 1)} />
  return <AppShell demo={demo} onSwitch={switchWorkspace} health={health} actor={actor} users={users} setActor={setActor} staff={staff} onLogout={logout} theme={theme} isolatedFullDemo={isolatedFullDemo} onThemeToggle={() => setTheme((current) => current === 'dark' ? 'light' : 'dark')}>
    {authError && <ErrorState error={authError} />}
    {!isHostedPreview && !staff ? <Routes>
      <Route path="/complaints" element={<StudentComplaints cloudMode={health.runtimeMode === 'cloud' || isCloudMode()} />} />
      <Route path="/staff/sign-in" element={<StaffLogin onLogin={(data) => { setStaff(data); navigate('/') }} />} />
      <Route path="*" element={<Navigate to="/complaints" replace />} />
    </Routes> : <Routes>
    {!demo && <>
    {!isHostedPreview && <Route path="/complaints" element={<StudentComplaints staff role={staff.role} cloudMode={staff.runtime_mode === 'cloud'} />} />}
    {!isHostedPreview && staff?.role === 'admin' && <Route path="/staff/users" element={<StaffManagement />} />}
    {!isHostedPreview && ['admin', 'lab_assistant'].includes(staff?.role) && <Route path="/staff/labs" element={<LabManagement role={staff.role} />} />}
    {!isHostedPreview && <Route path="/staff/sign-in" element={<StaffLogin onLogin={(data) => { setStaff(data); navigate('/') }} />} />}
    <Route path="/assistant" element={<AssistantPage actor={actor} aiConsent={aiConsent} consentSessionId={consentSessionId} onAiConsentChange={onAiConsentChange} />} />
    <Route path="/monitoring" element={isolatedFullDemo === null ? <LoadingState /> : <MonitoringDirectoryPage isolatedFullDemo={isolatedFullDemo} role={staff?.role} cloudAgentEnabled={health.cloudAgentEnabled} />} />
    <Route path="/monitoring/:computerId" element={isolatedFullDemo === null ? <LoadingState /> : isolatedFullDemo ? <SampleMonitoringRedirect /> : <MonitoringComputerPage role={staff?.role} cloudAgentEnabled={health.cloudAgentEnabled} />} />
    {!isHostedPreview && <Route path="/common-faults" element={<CommonFaults role={staff?.role} />} />}
    <Route path="/knowledge" element={<KnowledgePage />} />
    <Route path="/knowledge/:solutionId" element={<KnowledgeEntryPage />} />
    <Route path="/analytics" element={<AnalyticsPage />} />
    <Route path="/settings" element={<SettingsPage health={health} actor={actor} users={users} setActor={setActor} />} />
    </>}
    <Route path="/" element={<DashboardPage demo={demo} />} />
    <Route path="/labs" element={<LaboratoriesPage />} />
    <Route path="/computers" element={<ComputersPage />} />
    <Route path="/computers/:computerId" element={<ComputerDetailsPage />} />
    <Route path="/faults" element={<FaultsPage actor={demo ? null : actor} readOnly={demo || isPublicDemo} />} />
    <Route path="/faults/:faultId" element={<FaultRecordPage />} />
    <Route path="/repairs" element={<RepairsPage actor={demo ? null : actor} readOnly={demo || isPublicDemo} />} />
    <Route path="/exams" element={<ExamsPage demo={demo} />} />
    <Route path="*" element={demo ? <Navigate to="/" replace /> : <NotFoundPage />} />
  </Routes>}</AppShell>
}
