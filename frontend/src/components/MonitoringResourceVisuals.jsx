import { useId } from 'react'
import { Icon } from './Icon.jsx'
import { arcDashArray, formatBytes, formatPercent, gradientIdFor, makeResourceModel, storageFillPercent } from '../services/monitoringMetrics.js'

const ARC_PATH = 'M24.54 73.46 A36 36 0 1 1 75.46 73.46'

function stateName(state) {
  return ({ normal: 'Normal', elevated: 'Elevated', high: 'High', unavailable: 'Unavailable' })[state] || 'Unavailable'
}

function RadialGauge({ computerId, diagnostic, checkName, title, icon, forceHistorical }) {
  const reactId = useId()
  const model = makeResourceModel(diagnostic, checkName, forceHistorical)
  const id = gradientIdFor(`${computerId}-${reactId}`, checkName)
  const thresholdLabel = model.thresholdIsCustom ? 'agent threshold' : 'visualization default'
  const ariaDescription = `${title}: ${formatPercent(model.value)}, ${stateName(model.state)}. Warning threshold ${model.threshold} percent${model.thresholdIsCustom ? '' : ', visualization default'}.`

  return <section className={`resource-gauge resource-gauge--${model.state}`} aria-label={title}>
    <div className="resource-gauge__heading"><span className="resource-gauge__icon"><Icon name={icon} size={23} /></span><h3>{title}</h3></div>
    <div className="resource-gauge__meter" role="meter" aria-label={title} aria-valuemin="0" aria-valuemax="100" aria-valuenow={model.value ?? undefined} aria-valuetext={ariaDescription}>
      <svg className="resource-gauge__svg" viewBox="0 0 100 100" aria-hidden="true" focusable="false">
        <defs><linearGradient id={id} x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stopColor={model.gradient[0]} /><stop offset="100%" stopColor={model.gradient[1]} /></linearGradient></defs>
        <path className="resource-gauge__track" d={ARC_PATH} pathLength="1000" />
        {model.value !== null && model.value > 0 && <path className="resource-gauge__arc" d={ARC_PATH} pathLength="1000" stroke={`url(#${id})`} strokeDasharray={arcDashArray(model.value)} />}
      </svg>
      <div className="resource-gauge__value"><strong>{formatPercent(model.value)}</strong><span>{stateName(model.state)}</span></div>
      <span className="resource-gauge__endpoint resource-gauge__endpoint--start">0%</span>
      <span className="resource-gauge__endpoint resource-gauge__endpoint--end">100%</span>
    </div>
    <p className="resource-gauge__threshold">Warning threshold: {model.threshold}% <span>· {thresholdLabel}</span></p>
    {model.value === null && <p className="resource-gauge__unavailable">{model.unavailableReason}{model.lastValue !== null && <> · Last recorded {formatPercent(model.lastValue)}{model.checkedAt && ` at ${new Date(model.checkedAt).toLocaleString()}`}</>}</p>}
  </section>
}

export function MonitoringResourceVisuals({ computer }) {
  const forceHistorical = computer.connection_status === 'offline' || computer.status === 'offline'
  const ramDiagnostic = computer.diagnostics.find((item) => item.check_name === 'ram_usage')
  const ram = makeResourceModel(ramDiagnostic, 'ram_usage', forceHistorical)
  const diskDiagnostic = computer.diagnostics.find((item) => item.check_name === 'disk_space')
  const storage = makeResourceModel(diskDiagnostic, 'disk_space', forceHistorical)
  const fill = storageFillPercent(storage)
  const capacityStatus = stateName(storage.state)
  const diskUnit = storage.totalBytes !== null ? formatBytes(storage.totalBytes).split(' ').pop() : 'GiB'

  return <div className="monitoring-resources">
    <div className="monitoring-resource-pair">
      <RadialGauge computerId={computer.computer_id} diagnostic={computer.diagnostics.find((item) => item.check_name === 'cpu_usage')} checkName="cpu_usage" title="CPU utilization" icon="cpu" forceHistorical={forceHistorical} />
      <RadialGauge computerId={computer.computer_id} diagnostic={ramDiagnostic} checkName="ram_usage" title="RAM utilization" icon="memory" forceHistorical={forceHistorical} />
    </div>
    <section className={`resource-storage resource-storage--${storage.state}`} aria-label="Root volume storage utilization">
      <div className="resource-storage__top"><div className="resource-storage__title"><span className="resource-gauge__icon"><Icon name="drive" size={23} /></span><div><h3>Storage utilization</h3><small>Root volume · /</small></div></div><strong className="resource-storage__percent">{formatPercent(storage.value)}</strong></div>
      <div className="resource-storage__capacities">
        <div><strong>{formatBytes(storage.usedBytes)}</strong><span>Used storage</span></div>
        <div className="resource-storage__capacity-total"><strong>{formatBytes(storage.totalBytes)} total</strong><span>{formatBytes(storage.freeBytes)} free</span></div>
      </div>
      <div className="resource-storage__meter" role="meter" aria-label="Root volume storage utilization" aria-valuemin="0" aria-valuemax="100" aria-valuenow={storage.value ?? undefined} aria-valuetext={`Root volume: ${formatPercent(storage.value)}, ${capacityStatus}`}>
        <div className="resource-storage__track"><div className="resource-storage__fill" style={fill === null ? undefined : { width: `${fill}%`, backgroundImage: `linear-gradient(90deg, ${storage.gradient[0]}, ${storage.gradient[1]})` }} /></div>
      </div>
      <div className="resource-storage__scale"><span>0 {diskUnit}</span><strong>{capacityStatus}</strong><span>{formatBytes(storage.totalBytes)}</span></div>
      <p className="resource-storage__note">{storage.value === null ? storage.unavailableReason : `Measured by the authorized agent · ${storage.thresholdIsCustom ? `agent warning threshold ${storage.threshold}%` : `visualization default warning threshold ${storage.threshold}%`}`}{storage.checkedAt && ` · ${storage.isStale ? 'Last recorded' : 'Measured'} ${new Date(storage.checkedAt).toLocaleString()}`}</p>
    </section>
    <div className="resource-capacity-note">
      <span>{ram.isStale ? 'RAM capacity · last recorded: ' : 'RAM capacity: '}{formatBytes(ram.usedBytes)} used · {formatBytes(ram.availableBytes)} available · {formatBytes(ram.totalBytes)} total</span>
      <span>Storage units use binary bytes (KiB/GiB) as reported by the agent.</span>
    </div>
  </div>
}
