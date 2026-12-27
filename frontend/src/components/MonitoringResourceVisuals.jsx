import { useEffect, useRef, useState } from 'react'
import { Icon } from './Icon.jsx'
import { formatBytes, formatPercent, isPercent, makeResourceModel } from '../services/monitoringMetrics.js'

function MetricCard({ title, icon, metric, value, state, detail, shortDetail, status }) {
  return <section className={`monitoring-metric monitoring-metric--${metric} monitoring-metric--${state}`} aria-label={title}>
    <div className="monitoring-metric__top"><span><Icon name={icon} size={18} />{title}</span><strong>{formatPercent(value)}</strong></div>
    <div className="monitoring-metric__track" role={value === null ? undefined : 'meter'}
      aria-label={value === null ? undefined : title} aria-valuemin={0} aria-valuemax={100}
      aria-valuenow={value ?? undefined}>
      {value !== null && <span style={{ width: `${value}%` }} />}
    </div>
    {shortDetail && shortDetail !== detail
      ? <details className="monitoring-metric__details"><summary>{shortDetail}</summary><p>{detail}</p></details>
      : <p>{detail}</p>}
    <small className={state === 'normal' ? 'sr-only' : undefined}>{status}</small>
  </section>
}

function ResourceHistory({ samples }) {
  const chart = useRef(null)
  const [width, setWidth] = useState(580)
  const hasSamples = Boolean(samples?.length)
  useEffect(() => {
    if (!chart.current || !hasSamples || typeof ResizeObserver === 'undefined') return undefined
    const observer = new ResizeObserver(([entry]) => setWidth(Math.max(260, Math.round(entry.contentRect.width))))
    observer.observe(chart.current)
    return () => observer.disconnect()
  }, [hasSamples])
  const points = (samples || []).map(row => ({ ...row, time: Date.parse(row.checked_at) }))
    .filter(row => Number.isFinite(row.time)).sort((a, b) => a.time - b.time)
  if (!points.length) return null
  const start = points[0].time, end = points[points.length - 1].time
  const intervals = points.slice(1).map((row, i) => row.time - points[i].time).filter(n => n > 0).sort((a, b) => a - b)
  const maxGap = Math.max(180000, (intervals[Math.floor(intervals.length / 2)] || 0) * 3)
  const x = time => 36 + (end === start ? .5 : (time - start) / (end - start)) * (width - 52)
  const y = value => 112 - value * .9
  const segments = key => {
    const groups = []
    let current = []
    points.forEach((row, i) => {
      if (!isPercent(row[key]) || (i && row.time - points[i - 1].time > maxGap)) {
        if (current.length) groups.push(current)
        current = []
      }
      if (isPercent(row[key])) current.push([x(row.time), y(row[key])])
    })
    if (current.length) groups.push(current)
    return groups
  }
  return <section className="monitoring-history" aria-label="Resource utilization history">
    <div className="monitoring-history__heading"><h3>Resource utilization history</h3><span>Recorded observations · up to 24 hours</span></div>
    <svg ref={chart} viewBox={`0 0 ${width} 137`} role="img" aria-label="CPU and RAM utilization over time, from recorded agent observations">
      {[0, 50, 100].map(n => <g key={n}><line x1="36" x2={width - 16} y1={y(n)} y2={y(n)} className="monitoring-history__grid" /><text x="30" y={y(n) + 4} textAnchor="end">{n}%</text></g>)}
      {['cpu_percent', 'ram_percent'].map(key => points.filter(row => isPercent(row[`${key.replace('_percent', '')}_min`]) && isPercent(row[`${key.replace('_percent', '')}_max`]) && row[`${key.replace('_percent', '')}_min`] !== row[`${key.replace('_percent', '')}_max`]).map((row, i) => {
        const metric = key.replace('_percent', '')
        return <line key={`${key}-range-${i}`} x1={x(row.time)} x2={x(row.time)} y1={y(row[`${metric}_min`])} y2={y(row[`${metric}_max`])} className={`monitoring-history__range monitoring-history__${key}`} />
      }))}
      {['cpu_percent', 'ram_percent'].map(key => segments(key).map((segment, i) => segment.length === 1
        ? <circle key={key + i} cx={segment[0][0]} cy={segment[0][1]} r="3" className={`monitoring-history__${key}`} />
        : <polyline key={key + i} points={segment.map(pair => pair.join(',')).join(' ')} className={`monitoring-history__${key}`} />))}
      {['cpu_average', 'ram_average'].map(key => segments(key).filter(segment => segment.length > 1).map((segment, i) =>
        <polyline key={`${key}-${i}`} points={segment.map(pair => pair.join(',')).join(' ')} className={`monitoring-history__average monitoring-history__${key}`} />))}
      <text x="36" y="132">{new Date(start).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</text>
      {end !== start && <text x={width - 16} y="132" textAnchor="end">{new Date(end).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</text>}
    </svg>
    <div className="monitoring-history__legend"><span>CPU · RAM latest and average</span><span>Vertical marks show bucket minimum and maximum</span></div>
    <details><summary>View recorded values and bucket ranges</summary><div className="monitoring-history__table"><table><thead><tr><th>Recorded</th><th>CPU latest · min/avg/max</th><th>RAM latest · min/avg/max</th><th>Storage latest · min/avg/max</th><th>Battery latest · min/avg/max</th><th>Samples</th></tr></thead>
      <tbody>{points.map((row, i) => {
        const values = key => `${formatPercent(row[key])} · ${formatPercent(row[`${key.replace('_percent', '')}_min`])} / ${formatPercent(row[`${key.replace('_percent', '')}_average`])} / ${formatPercent(row[`${key.replace('_percent', '')}_max`])}`
        return <tr key={row.checked_at + i}><td>{new Date(row.time).toLocaleString()}</td><td>{values('cpu_percent')}</td><td>{values('ram_percent')}</td><td>{values('storage_percent')}</td><td>{values('battery_percent')}</td><td>{row.sample_count ?? 1}</td></tr>
      })}</tbody>
    </table></div></details>
  </section>
}

export function MonitoringResourceVisuals({ computer }) {
  const offline = computer.connection_status === 'offline' || computer.status === 'offline'
  const advanced = computer.advanced && !computer.advanced.is_stale && !offline ? computer.advanced.data : null
  const model = name => makeResourceModel(computer.diagnostics.find(item => item.check_name === name), name, offline)
  const cpu = model('cpu_usage'), ram = model('ram_usage'), disk = model('disk_space')
  const battery = advanced?.battery
  const description = (item, available) => item.value === null ? item.unavailableReason : available
  const metricStatus = item => item.value === null ? 'Unavailable' :
    `${item.state} · ${item.threshold}% ${item.thresholdIsCustom ? 'agent warning' : 'default warning'}`
  return <div className="monitoring-resources">
    <div className="monitoring-metric-grid">
      <MetricCard title="CPU Usage" metric="cpu" icon="cpu" value={cpu.value} state={cpu.state}
        detail={description(cpu, [advanced?.cpu_model, advanced?.logical_cores && `${advanced.logical_cores} logical cores`].filter(Boolean).join(' · ') || 'Hardware details not reported')} status={metricStatus(cpu)} />
      <MetricCard title="RAM Usage" metric="ram" icon="memory" value={ram.value} state={ram.state}
        shortDetail={ram.value !== null && ram.usedBytes !== null && ram.totalBytes !== null ? formatBytes(ram.usedBytes) + ' / ' + formatBytes(ram.totalBytes) : null}
        detail={description(ram, ram.totalBytes !== null ? `${formatBytes(ram.usedBytes)} used · ${formatBytes(ram.availableBytes)} available · ${formatBytes(ram.totalBytes)} total` : 'Capacity not reported')} status={metricStatus(ram)} />
      <MetricCard title="Storage" metric="storage" icon="drive" value={disk.value} state={disk.state}
        shortDetail={disk.value !== null && disk.usedBytes !== null && disk.totalBytes !== null ? formatBytes(disk.usedBytes) + ' / ' + formatBytes(disk.totalBytes) : null}
        detail={description(disk, disk.totalBytes !== null ? `${formatBytes(disk.usedBytes)} used · ${formatBytes(disk.freeBytes)} free · ${formatBytes(disk.totalBytes)} total` : 'Root volume · capacity not reported')} status={metricStatus(disk)} />
      <MetricCard title="Battery" metric="battery" icon="battery" value={battery?.state === 'available' && isPercent(battery.percent) ? battery.percent : null}
        state={battery?.state === 'available' ? 'normal' : 'unavailable'}
        detail={battery?.state === 'not_applicable' ? 'Not applicable · no battery reported' : battery?.state === 'available' ? battery.charging === true ? 'Charging' : battery.plugged === false ? 'On battery power' : battery.plugged === true ? `Power connected${battery.charging === false ? ' · not charging' : ''}` : 'Charging status unavailable' : battery?.state === 'unsupported' ? 'Unsupported on this device' : 'Battery information unavailable'}
        status={battery?.state === 'available' ? 'Reported' : battery?.state === 'not_applicable' ? 'Not applicable' : battery?.state === 'unsupported' ? 'Unsupported' : 'Unavailable'} />
    </div>
  </div>
}

export function MonitoringResourceHistory({ computer }) {
  return Boolean(computer.resource_history?.length) && <details className="monitoring-history-toggle">
      <summary><Icon name="chart" size={16} /> Resource utilization history</summary>
      <ResourceHistory samples={computer.resource_history} />
    </details>
}
