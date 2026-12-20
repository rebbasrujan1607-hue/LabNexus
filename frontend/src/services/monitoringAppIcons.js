// Only exact aliases are matched: a helper process must not inherit its parent app's logo.
const aliases = {
  python: ['python', 'python3', 'python.exe', 'org.python.python'], java: ['java', 'java.exe', 'jdk'],
  nodejs: ['node.js', 'nodejs', 'node', 'node.exe', 'org.nodejs.node'],
  vscode: ['visual studio code', 'vs code', 'vscode', 'code', 'com.microsoft.vscode'],
  docker: ['docker', 'docker desktop', 'com.docker.docker'], git: ['git', 'git.exe'],
  mysql: ['mysql'], mongodb: ['mongodb', 'mongod'], postgresql: ['postgresql', 'postgres'], sqlite: ['sqlite', 'sqlite3'],
  jupyter: ['jupyter', 'jupyter notebook', 'jupyterlab'], anaconda: ['anaconda', 'anaconda navigator'],
  arduino: ['arduino', 'arduino ide'], chrome: ['google chrome', 'chrome', 'com.google.chrome'],
  brave: ['brave', 'brave browser', 'com.brave.browser'], claude: ['claude', 'com.anthropic.claudefordesktop'],
}

export function normalizeAppName(value) {
  return String(value || '').trim().toLowerCase().replace(/\.exe$/, '').replace(/\s+/g, ' ')
}

const byAlias = new Map(Object.entries(aliases).flatMap(([icon, names]) => names.map(name => [normalizeAppName(name), icon])))

export function monitoringAppIcon(name) {
  return byAlias.get(normalizeAppName(name)) || null
}

// Only server-issued content hashes and numeric device IDs can form image URLs.
export function nativeMonitoringIconUrl(computerId, hash) {
  return Number.isSafeInteger(computerId) && computerId > 0 && typeof hash === 'string' && /^[a-f0-9]{64}$/.test(hash)
    ? `/api/monitoring/icons/${computerId}/${hash}` : null
}
