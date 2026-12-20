// Isolated visual fixture. No API, credentials, or device records are used.
import { useState } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { AppShell } from '../../src/App.jsx'
import { MonitoringDevicePanel } from '../../src/components/MonitoringDevicePanel.jsx'
import '../../src/index.css'

const now = new Date().toISOString()
const nativeHashes = window.__monitoringIconFixture || {}
const software = Object.entries({
  desktop: ['Google Chrome', 'Visual Studio Code', 'Claude', 'Docker', 'Brave Browser', 'Notes', 'Terminal', 'Finder', 'Safari', 'ChatGPT', 'Calendar', 'Mail', ...Object.keys(nativeHashes).filter(name => name === 'Calculator')],
  runtimes: ['Python', 'Java', 'Node.js', 'Ruby'],
  tools: ['Git', 'VS Code', 'GCC', 'C++', 'Jupyter', 'Arduino IDE', 'Anaconda Navigator'],
  databases: ['MySQL', 'MongoDB', 'PostgreSQL', 'SQLite'],
  libraries: ['httpx', 'pip', 'httpcore', 'pillow', 'h11', 'NumPy', 'Pandas', 'requests'],
}).flatMap(([category, names]) => names.map(name => ({
  name, category, version: category === 'runtimes' ? '3.12' : '1.0',
  source: category === 'libraries' ? 'package_metadata' : 'installed',
  process_key: name.toLowerCase(), environment: category === 'libraries' ? 'academic_python' : null,
  icon_sha256: nativeHashes[name],
})))
const checks = ['cpu_usage', 'ram_usage', 'disk_space', 'network_connected', 'browser_available',
  'mysql_installed', 'java_installed', 'python_installed', 'pandas_installed', 'jupyter_installed', 'mysql_service', 'jupyter_package']
const computer = {
  computer_id: 1,
  pc_code: 'DEMO-LAP-01', display_name: 'DEMO-LAP-01', lab_name: 'Visual test lab',
  operating_system: 'macOS', status: 'healthy', connection_status: 'connected',
  last_seen_at: now, latest_diagnostic_at: now, extended_monitoring_state: 'enabled',
  diagnostics: checks.map((check_name, index) => ({
    id: index, check_name, result: 'passed', is_stale: false, checked_at: now,
    measured_value: [16, 69.8, 34.8][index] ?? null,
    metric_data: index === 1 ? { total_bytes: 16 * 1024**3, used_bytes: Math.round(11.2 * 1024**3), available_bytes: Math.round(4.8 * 1024**3) } :
      index === 2 ? { total_bytes: 500 * 1024**3, used_bytes: 174 * 1024**3, free_bytes: 326 * 1024**3 } : null,
  })),
  advanced: { is_stale: false, checked_at: now, data: {
    software, desktop_state: 'available', package_state: 'available', activity_state: 'available',
    focus_supported: true, os_version: 'macOS 27', uptime_seconds: 189 * 3600 + 47 * 60,
    logical_cores: 8, physical_cores: 8, cpu_model: 'Test CPU',
    battery: { state: 'available', percent: 100, charging: true },
    activity: [
      ...['Finder', 'Visual Studio Code', 'Notes', 'Terminal', 'Google Chrome', 'Claude', 'Docker'].map((name, index) =>
        ({ name, state: 'window', count: 1, focused: index === 1, icon_sha256: nativeHashes[name] })),
      ...['Python', 'Node.js', 'MySQL', 'Git', 'Docker'].map(name => ({ name, state: 'background', count: 1, icon_sha256: nativeHashes[name] })),
    ],
  } },
  resource_history: [{ checked_at: now, cpu_percent: 16, ram_percent: 69.8 }],
}

function Fixture() {
  const [theme, setTheme] = useState(new URLSearchParams(location.search).get('theme') || 'dark')
  const state = new URLSearchParams(location.search).get('state')
  const selected = state === 'attention' ? {
    ...computer, status: 'attention',
    diagnostics: computer.diagnostics.map((check, index) => ({
      ...check, result: index === 10 ? 'failed' : index === 11 ? 'unsupported' : check.result,
    })),
  } : state === 'offline' ? { ...computer, status: 'offline', connection_status: 'offline' } : computer
  document.documentElement.dataset.theme = theme
  return <MemoryRouter initialEntries={['/monitoring/1']}>
    <AppShell health={{ state: 'connected', label: 'Synthetic fixture' }} staff={{ role: 'admin' }}
      theme={theme} onThemeToggle={() => setTheme(theme === 'dark' ? 'light' : 'dark')} onLogout={() => {}}>
      <MonitoringDevicePanel computer={selected} />
    </AppShell>
  </MemoryRouter>
}
createRoot(document.getElementById('root')).render(<Fixture />)
