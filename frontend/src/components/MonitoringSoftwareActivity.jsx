import { useEffect, useMemo, useRef, useState } from 'react'
import { Icon } from './Icon.jsx'
import { MonitoringAppIcon } from './MonitoringAppIcon.jsx'
import { installedNotRunning } from '../services/monitoringInventory.js'

const categories = [
  ['desktop', 'Desktop applications', 'monitor', 10],
  ['runtimes', 'Programming languages & runtimes', 'code', 4],
  ['tools', 'Development tools', 'wrench', 4],
  ['databases', 'Database systems', 'database', 4],
  ['libraries', 'Libraries & dependencies', 'box', 5],
]
const stateText = state => ({
  available: 'Reported', partial: 'Partial report', unsupported: 'Unsupported on this platform',
  unavailable: 'Collection unavailable', permission_unavailable: 'Permission unavailable',
})[state] || 'Awaiting telemetry'

const itemText = item => [item.name, item.version, item.environment].filter(Boolean).join(' · ')
const matches = (item, query) => itemText(item).toLowerCase().includes(query)
const displayName = name => ({ 'Visual Studio Code': 'VS Code', 'Google Chrome': 'Chrome' })[name] || name
const activityIssueText = {
  activity_limit: 'The displayed process list reached its collection limit.',
  process_enumeration_incomplete: 'Some process names could not be read.',
  window_metadata_unavailable: 'Window metadata was unavailable.',
  process_identity_unavailable: 'Some installed applications could not be matched to an executable.',
}
const iconStateText = {
  disabled: 'Native application icon collection is disabled on this device.',
  no_icons: 'No native icons could be associated with the collected applications.',
  extraction_failed: 'Native icon extraction failed on the device.',
  upload_failed: 'Native icons could not be uploaded. Check the agent connection and log.',
}

function ListDialog({ title, items, onClose, software, computerId }) {
  const dialog = useRef(null)
  const [query, setQuery] = useState('')
  useEffect(() => {
    const element = dialog.current
    element.showModal()
    return () => { if (element.open) element.close() }
  }, [])
  const filtered = items.filter(item => matches(item, query.trim().toLowerCase()))
  return <dialog ref={dialog} className="monitoring-list-dialog" onClose={event => { if (!event.currentTarget.open) onClose() }}
    onKeyDown={event => { if (event.key === 'Escape') { event.preventDefault(); dialog.current.close() } }} aria-label={title}>
    <div className="monitoring-list-dialog__heading"><h3>{title}</h3><button type="button" className="button button--quiet" onClick={() => dialog.current.close()} aria-label="Close list"><Icon name="close" size={16} /> Close</button></div>
    <label className="monitoring-inventory__search">Search {software ? 'software' : 'applications'}
      <input type="search" value={query} onChange={event => setQuery(event.target.value)} placeholder="Name, version or environment" />
    </label>
    <p role="status">{filtered.length} of {items.length} entries</p>
    <ul className="monitoring-dialog-list">{filtered.map((item, index) => <li key={itemText(item) + index}>
      <MonitoringAppIcon name={item.name} hash={item.icon_sha256} computerId={computerId} fallback={software ? (categories.find(([key]) => key === item.category)?.[2] || 'monitor') : item.state === 'background' ? 'settings' : 'monitor'} />
      <span>{software ? (item.category === 'desktop' ? item.name : itemText(item)) : item.name}{item.focused && ' · Focused'}</span>
      {!software && item.count && <small>{item.count} {item.count === 1 ? 'process' : 'processes'}</small>}
    </li>)}</ul>
    {!filtered.length && <p>No matching entries.</p>}
  </dialog>
}

export function MonitoringSoftwareActivity({ computer }) {
  const [expanded, setExpanded] = useState(null)
  const [openGroups, setOpenGroups] = useState({})
  const snapshot = computer.advanced
  const disabled = computer.extended_monitoring_state === 'disabled'
  const data = disabled ? null : snapshot?.data
  const stale = snapshot?.is_stale || computer.connection_status === 'offline'
  const software = useMemo(() => data?.software || [], [data])
  const activity = data?.activity || []
  const windows = /^windows/i.test(computer.operating_system || '')
  const unknownInstalled = software.filter(item => item.source === 'installed' &&
    (!item.process_key || item.running_state === 'unknown' || (windows && !item.running_state)))
  const focused = activity.find(item => item.focused)
  const unavailable = disabled
    ? 'Extended monitoring is disabled. Enable it only with the device owner’s permission.'
    : computer.extended_monitoring_state === 'enabled'
      ? 'Awaiting extended telemetry. Check the agent log for collection or delivery errors.'
      : 'The agent has not reported its extended monitoring setting. An agent update may be required.'
  const groups = [
    ['Open windows', activity.filter(item => item.state === 'window'), 'window', 'Applications with active windows'],
    ['Background processes', activity.filter(item => item.state === 'background'), 'settings', 'Running in the background'],
    ['Installed but not running', data ? installedNotRunning(software, activity, data.activity_state, !windows) : [], 'download', 'Installed applications without active processes'],
  ]
  const unknown = activity.filter(item => item.state === 'unknown')
  const open = (title, items, isSoftware = false) => setExpanded({ title, items, software: isSoftware })
  return <div className="monitoring-middle">
    <section className="monitoring-inventory">
      <div className="monitoring-panel-title"><Icon name="layers" size={25} /><div><h3>Installed Software</h3><p>Software and development environment on this device.</p></div>
        {data && <button className="monitoring-panel-search" type="button" aria-label="Search all software" title="Search all software"
          onClick={() => open('All installed software', software, true)}><Icon name="search" size={17} /></button>}</div>
      {windows && data && <p className="monitoring-panel-note">{data.icon_collection
        ? iconStateText[data.icon_collection.state] || `Native desktop icons: ${data.icon_collection.desktop_with_icons} of ${data.icon_collection.desktop_total}.`
        : 'Native icon collection status was not reported. Update the Windows agent to see its status.'}</p>}
      {(!data || stale || data.desktop_state !== 'available' || data.package_state !== 'available') &&
        <p className="monitoring-panel-note">{!data ? unavailable : [
          stale && 'Last recorded inventory',
          data.desktop_state !== 'available' && 'Desktop: ' + stateText(data.desktop_state),
          data.package_state !== 'available' && 'Dependencies: ' + stateText(data.package_state),
        ].filter(Boolean).join(' · ')}</p>}
      <div className="monitoring-inventory__categories">{categories.map(([key, title, icon, limit]) => {
        const items = software.filter(item => item.category === key)
        return <div className="monitoring-inventory__category" key={key}>
          <h4><Icon name={icon} size={17} />{title}</h4>
          {items.length ? <div className="monitoring-software-tags">
            {items.slice(0, limit).map((item, index) => <span className="monitoring-tag" key={itemText(item) + index} title={itemText(item)}>
              <span className="monitoring-tag__icon"><MonitoringAppIcon name={item.name} hash={item.icon_sha256} computerId={computer.computer_id} fallback={icon} /></span>
              <span className="monitoring-tag__label">{displayName(item.name)}{key !== 'desktop' && item.version && ' ' + item.version}</span>
            </span>)}
            {items.length > limit && <button className="monitoring-tag monitoring-tag--more" onClick={() => open(title, items, true)}>+ {items.length - limit} more</button>}
          </div> : <p>{!data ? 'Awaiting authorized inventory' :
            (key === 'libraries' ? data.package_state : key === 'desktop' ? data.desktop_state : 'available') === 'available'
              ? 'No software reported in this category' : stateText(key === 'libraries' ? data.package_state : data.desktop_state)}</p>}
        </div>
      })}</div>
    </section>
    <section className="monitoring-activity">
      <div className="monitoring-panel-title"><Icon name="activity" size={25} /><div><h3>Application Activity</h3>
        <p>{focused ? <>{stale ? 'Last focused application: ' : 'Focused application: '}
          <MonitoringAppIcon name={focused.name} hash={focused.icon_sha256} computerId={computer.computer_id} /> {focused.name}</>
          : 'Process and application activity on this device.'}</p></div></div>
      {(!data || stale || data.activity_state !== 'available') && <p className="monitoring-panel-note">
        {!data ? unavailable : [stale && 'Last recorded activity', stateText(data.activity_state)].filter(Boolean).join(' · ')}
      </p>}
      {!!data?.activity_issues?.length && <p className="monitoring-panel-note">{data.activity_issues.map(issue => activityIssueText[issue]).filter(Boolean).join(' ')}</p>}
      <div className="monitoring-activity__groups">{groups.map(([title, items, icon, subtitle], groupIndex) => {
        const limit = 4
        const isOpen = Boolean(openGroups[title])
        return <div className="monitoring-activity-group" key={title}>
          <button className="monitoring-activity-group__toggle" type="button" aria-expanded={isOpen}
            onClick={() => setOpenGroups(previous => ({ ...previous, [title]: !previous[title] }))}>
            <Icon name={icon} size={22} /><span><strong>{title}</strong><small>{subtitle}</small></span>
            <b>{data ? items.length : '—'}</b><Icon name="chevron-right" size={16} />
          </button>
          {data && items.length > 0 && <div className="monitoring-activity__preview">
            {items.slice(0, limit).map((item, index) => <span key={item.name + index} className="monitoring-activity__item">
              <MonitoringAppIcon name={item.name} hash={item.icon_sha256} computerId={computer.computer_id} fallback={groupIndex === 1 ? 'settings' : 'monitor'} />{item.name}{item.focused && ' · Focused'}
            </span>)}
            {items.length > limit && <button className="monitoring-tag monitoring-tag--more" onClick={() => open(title, items)}>+ {items.length - limit} more</button>}
          </div>}
          {isOpen && (data && items.length > 0 ? <><ul className="monitoring-expanded-activity">
            {items.map((item, index) => <li key={item.name + index}><MonitoringAppIcon name={item.name} hash={item.icon_sha256} computerId={computer.computer_id} fallback={groupIndex === 1 ? 'settings' : 'monitor'} /><span>{item.name}{item.focused && ' · Focused'}</span></li>)}
          </ul>{groupIndex === 2 && <p>Only installed applications with a known process identity can be classified as not running.</p>}
            <button className="monitoring-list-link" onClick={() => open(title, items)}>View searchable list</button></>
            : <p>{!data ? unavailable : groupIndex === 2 && unknownInstalled.length ? 'No confirmed inactive applications.' : data.activity_state !== 'available' ? stateText(data.activity_state) : 'No applications detected in this group'}</p>)}
          {isOpen && groupIndex === 2 && unknownInstalled.length > 0 && <>
            <p>{unknownInstalled.length} installed applications have undetermined running status.</p>
            <button className="monitoring-list-link" onClick={() => open('Applications with undetermined status', unknownInstalled, true)}>View undetermined applications</button>
          </>}
        </div>
      })}</div>
      {unknown.length > 0 && <details className="monitoring-activity-group"><summary><Icon name="info" size={18} /><strong>Activity not determined</strong><b>{unknown.length}</b></summary>
        <button className="monitoring-list-link" onClick={() => open('Activity not determined', unknown)}>View complete list</button></details>}
      {!focused && <p className="monitoring-panel-note">{data && !data.focus_supported
        ? 'Focused application is not supported or was not available.' : 'Focused application not reported.'}</p>}
    </section>
    {expanded && <ListDialog {...expanded} computerId={computer.computer_id} onClose={() => setExpanded(null)} />}
  </div>
}
