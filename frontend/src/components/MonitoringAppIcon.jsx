import { Icon } from './Icon.jsx'
import { useState } from 'react'
import { monitoringAppIcon, nativeMonitoringIconUrl } from '../services/monitoringAppIcons.js'

const assets = import.meta.glob('../assets/monitoring-icons/*.svg', { eager: true, query: '?url', import: 'default' })

function NativeIcon({ src, fallbackIcon }) {
  const [failed, setFailed] = useState(false)
  return failed ? fallbackIcon : <img className="monitoring-app-icon" src={src} alt="" aria-hidden="true"
    onError={() => setFailed(true)} />
}

export function MonitoringAppIcon({ name, fallback = 'monitor', hash, computerId }) {
  const id = monitoringAppIcon(name)
  const url = id && assets[`../assets/monitoring-icons/${id}.svg`]
  const fallbackIcon = url
    ? <img className="monitoring-app-icon" src={url} alt="" aria-hidden="true" />
    : <span className="monitoring-app-icon monitoring-app-icon--fallback" aria-hidden="true"><Icon name={fallback} size={16} /></span>
  const native = nativeMonitoringIconUrl(computerId, hash)
  return native ? <NativeIcon key={native} src={native} fallbackIcon={fallbackIcon} /> : fallbackIcon
}
