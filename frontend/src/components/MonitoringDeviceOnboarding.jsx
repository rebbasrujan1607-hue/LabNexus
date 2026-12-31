import { useEffect, useState } from 'react'
import { Icon } from './Icon.jsx'
import { downloadMonitoringSetup, getEligibleMonitoringComputers, getMonitoringLabs, isCloudMode, provisionMonitoringDevice, rotateMonitoringDevice } from '../services/api.js'

const initialForm = { lab_id: '', pc_code: '', display_name: '', operating_system: '', description: '', check_interval_seconds: 60, existing_computer_id: '', confirm_reprovision: false }

async function packageDigest(blob) {
  if (!globalThis.crypto?.subtle) return null
  try {
    const digest = await crypto.subtle.digest('SHA-256', await blob.arrayBuffer())
    return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('')
  } catch {
    // Registration already succeeded. Never repeat the mutation after a display error.
    return null
  }
}

function savePackage(result, code) {
  const url = URL.createObjectURL(result.blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `labnexus-agent-${code}.zip`
  document.body.append(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1500)
}

export function MonitoringDeviceOnboarding({ refresh }) {
  const [open, setOpen] = useState(false)
  const [mode, setMode] = useState('new')
  const [form, setForm] = useState(initialForm)
  const [labs, setLabs] = useState([])
  const [eligible, setEligible] = useState([])
  const [loadingLists, setLoadingLists] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [packageInfo, setPackageInfo] = useState(null)

  useEffect(() => {
    if (!open) return undefined
    let cancelled = false
    setLoadingLists(true)
    Promise.all([getMonitoringLabs(), getEligibleMonitoringComputers()]).then(([labResult, computerResult]) => {
      if (cancelled) return
      setLabs(labResult.items)
      setEligible(computerResult.items)
      setForm((current) => ({ ...current, lab_id: current.lab_id || String(labResult.items[0]?.id || '') }))
    }).catch((failure) => { if (!cancelled) setError(failure.message) }).finally(() => { if (!cancelled) setLoadingLists(false) })
    return () => { cancelled = true }
  }, [open])

  const setField = (event) => setForm((current) => ({ ...current, [event.target.name]: event.target.type === 'checkbox' ? event.target.checked : event.target.value }))
  const selectedExisting = eligible.find((item) => String(item.computer_id) === form.existing_computer_id)
  const submit = async (event) => {
    event.preventDefault()
    setBusy(true); setError(''); setPackageInfo(null)
    try {
      const payload = mode === 'existing'
        ? { existing_computer_id: Number(form.existing_computer_id), check_interval_seconds: Number(form.check_interval_seconds), confirm_reprovision: form.confirm_reprovision }
        : { lab_id: Number(form.lab_id), pc_code: form.pc_code.trim(), display_name: form.display_name.trim(), operating_system: form.operating_system, description: form.description.trim() || null, check_interval_seconds: Number(form.check_interval_seconds) }
      const result = await provisionMonitoringDevice(payload)
      const code = mode === 'existing' ? selectedExisting?.pc_code : form.pc_code.trim()
      setPackageInfo({ ...result, checksum: await packageDigest(result.blob), code, displayName: mode === 'existing' ? (selectedExisting?.display_name || code) : form.display_name.trim(), os: mode === 'existing' ? selectedExisting?.operating_system : form.operating_system })
      refresh?.()
    } catch (failure) { setError(failure.message) } finally { setBusy(false) }
  }
  const close = () => { setOpen(false); setError(''); setPackageInfo(null); setForm(initialForm); refresh?.() }

  return <>
    <button className="button button--primary monitoring-add-device" onClick={() => { setOpen(true); setError('') }}><Icon name="plus" size={16} /> Add device</button>
    {open && <div className="modal-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget && !busy) close() }}>
      <section className="detail-modal monitoring-onboarding" role="dialog" aria-modal="true" aria-labelledby="monitoring-onboarding-title">
        <button className="modal-close" aria-label="Close Add Device" onClick={close} disabled={busy}>×</button>
        <p className="panel-kicker">GUIDED DEVICE SETUP</p>
        <h2 id="monitoring-onboarding-title">Add a monitoring device</h2>
        <p className="monitoring-onboarding__intro">Register the computer, download its private setup package, then run the installer on that computer. Its agent reports read-only diagnostics using its own credential.</p>
        {!packageInfo ? <>
          <div className="monitoring-onboarding__steps" aria-label="Device onboarding steps"><span className="is-current">1 · Register</span><span>2 · Install agent</span><span>3 · Await connection</span></div>
          <div className="monitoring-onboarding__mode" role="group" aria-label="Device registration type">
            <button type="button" className={mode === 'new' ? 'is-selected' : ''} onClick={() => { setMode('new'); setError('') }}>New computer</button>
            <button type="button" className={mode === 'existing' ? 'is-selected' : ''} onClick={() => { setMode('existing'); setError('') }}>Existing computer</button>
          </div>
          {loadingLists ? <p role="status">Loading real laboratories and eligible computers…</p> : <form className="monitoring-onboarding__form" onSubmit={submit}>
            {mode === 'new' ? <>
              <label>Computer display name<input name="display_name" value={form.display_name} onChange={setField} maxLength={120} required placeholder="e.g. Chemistry lab workstation 02" /></label>
              <label>Unique computer code<input name="pc_code" value={form.pc_code} onChange={setField} maxLength={32} pattern="[A-Za-z0-9][A-Za-z0-9._-]{0,31}" required placeholder="e.g. CHEM-LAP-02" /></label>
              <label>Laboratory<select name="lab_id" value={form.lab_id} onChange={setField} required><option value="">Select a real laboratory</option>{labs.map((lab) => <option key={lab.id} value={lab.id}>{lab.name} · {lab.lab_code}</option>)}</select></label>
              <label>Operating system<select name="operating_system" value={form.operating_system} onChange={setField} required><option value="">Select operating system</option><option>Windows</option><option>macOS</option><option>Linux</option></select></label>
              <label className="monitoring-onboarding__wide">Optional description<textarea name="description" value={form.description} onChange={setField} maxLength={1000} rows={2} placeholder="Room or lab context only; do not include passwords or personal data." /></label>
            </> : <>
              <label className="monitoring-onboarding__wide">Eligible computer<select name="existing_computer_id" value={form.existing_computer_id} onChange={(event) => setForm((current) => ({ ...current, existing_computer_id: event.target.value, confirm_reprovision: false }))} required><option value="">Select a computer without an active agent credential</option>{eligible.map((item) => <option key={item.computer_id} value={item.computer_id}>{item.pc_code} · {item.lab_name}{item.credential_status === 'deleted' ? ' · previously deleted' : item.credential_status === 'revoked' ? ' · credential revoked' : ''}</option>)}</select></label>
              {['revoked', 'deactivated', 'deleted'].includes(selectedExisting?.credential_status) && <label className="monitoring-onboarding__wide monitoring-onboarding__confirm"><input type="checkbox" name="confirm_reprovision" checked={form.confirm_reprovision} onChange={setField} required /> I confirm this will restore monitoring for {selectedExisting.pc_code} and issue a new credential. Previous history will be retained.</label>}
            </>}
            <label className="monitoring-onboarding__wide">Diagnostic interval (seconds)<input name="check_interval_seconds" type="number" min="10" max="3600" step="1" value={form.check_interval_seconds} onChange={setField} required /><small>Default: 60 seconds. Allowed: 10–3600 seconds.</small></label>
            {labs.length === 0 && mode === 'new' && <p className="monitoring-onboarding__notice">No real laboratories are available. Create an authorized non-demo laboratory before registering a device.</p>}
            {error && <p className="monitoring-onboarding__error" role="alert">{error}</p>}
            <div className="monitoring-onboarding__actions"><button type="button" className="button button--quiet" onClick={close} disabled={busy}>Cancel</button><button className="button button--primary" disabled={busy || (mode === 'new' && !labs.length) || (mode === 'existing' && !eligible.length)}>{busy ? 'Preparing secure setup…' : 'Register and prepare setup'}</button></div>
          </form>}
          {error && loadingLists && <p className="monitoring-onboarding__error" role="alert">{error}</p>}
        </> : <div className="monitoring-onboarding__success">
          <div className="monitoring-onboarding__steps"><span className="is-complete">1 · Registered</span><span className="is-current">2 · Install agent</span><span>3 · Await connection</span></div>
          <h3>{packageInfo.displayName} · {packageInfo.code}</h3>
          <p>{packageInfo.os || 'Selected operating system'} · setup package is ready. {isCloudMode() ? 'It contains a 15-minute, single-use enrollment code; public HTTPS certificate verification is required.' : 'It contains a 30-minute, single-use enrollment code and the public TLS certificate only.'}</p>
          <button className="button button--primary" onClick={() => savePackage(packageInfo, packageInfo.code)}>Download Agent Setup (.zip)</button>
          {packageInfo.checksum && <p>Verify the ZIP before opening. SHA-256 <code style={{ overflowWrap: 'anywhere' }}>{packageInfo.checksum}</code></p>}
          <div className="monitoring-onboarding__instructions"><strong>Next steps</strong><ol><li>Move the ZIP to the registered computer and do not share it.</li><li>{isCloudMode() ? `Extract privately and run ${packageInfo.os === 'Windows' ? 'Install-LabNexus.ps1' : packageInfo.os === 'macOS' ? 'install-macos.command' : packageInfo.os === 'Linux' ? 'install-linux.sh' : 'the command in README-INSTALL.txt'} as the owner with Python 3.10+. Keep the terminal open. Ctrl+C stops monitoring.` : 'Extract it and run the installer for that computer’s operating system.'}</li><li>Approve monitoring only after reviewing the included data collection notice.</li><li>Return here to verify the heartbeat. Delete the private setup and ZIP after enrollment.</li></ol></div>
          {packageInfo.serverUrl && <p className="monitoring-onboarding__server">Secure server: <code>{packageInfo.serverUrl}</code></p>}
          {error && <p className="monitoring-onboarding__error" role="alert">{error}</p>}
          <div className="monitoring-onboarding__actions"><button className="button button--quiet" onClick={() => { setPackageInfo(null); setError('') }}>Prepare another device</button><button className="button button--primary" onClick={close}>Done</button></div>
        </div>}
      </section>
    </div>}
  </>
}

export async function downloadExistingAgentSetup(computerId, code) {
  const result = await downloadMonitoringSetup(computerId, true)
  savePackage(result, code)
}


export async function downloadRotatedAgentSetup(computerId, code) {
  const result = await rotateMonitoringDevice(computerId)
  savePackage(result, code)
}
