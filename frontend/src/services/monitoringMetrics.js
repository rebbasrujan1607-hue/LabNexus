const DEFAULT_THRESHOLDS = { cpu_usage: 85, ram_usage: 85, disk_space: 90 }

const GRADIENTS = {
  normal: ['#B7E9DF', '#64C8A9'],
  elevated: ['#FFE4AD', '#F0BB66'],
  high: ['#F4ADB6', '#E87991'],
  unavailable: ['#E8ECF5', '#CDD5E5'],
}

export function isPercent(value) {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 100
}

export function utilizationState(value, warningThreshold) {
  if (!isPercent(value)) return 'unavailable'
  const threshold = isPercent(warningThreshold) ? warningThreshold : 85
  if (value >= threshold) return 'high'
  if (value >= Math.min(70, threshold)) return 'elevated'
  return 'normal'
}

export function makeResourceModel(diagnostic, checkName, forceHistorical = false) {
  const storedMetric = diagnostic?.metric_data || {}
  const value = storedMetric.utilization_percent ?? diagnostic?.measured_value
  const thresholdIsCustom = isPercent(storedMetric.warning_threshold)
  const threshold = thresholdIsCustom ? storedMetric.warning_threshold : DEFAULT_THRESHOLDS[checkName]
  const validResult = ['passed', 'warning'].includes(diagnostic?.result)
  const historical = Boolean(diagnostic) && (diagnostic.is_stale || forceHistorical)
  const fresh = Boolean(diagnostic) && !historical && validResult && isPercent(value)
  const staleValue = diagnostic && isPercent(value) ? value : null
  const utilization = fresh ? value : null
  const state = fresh ? utilizationState(utilization, threshold) : 'unavailable'
  const bytes = {
    total: Number.isSafeInteger(storedMetric.total_bytes) && storedMetric.total_bytes >= 0 ? storedMetric.total_bytes : null,
    used: Number.isSafeInteger(storedMetric.used_bytes) && storedMetric.used_bytes >= 0 ? storedMetric.used_bytes : null,
    available: Number.isSafeInteger(storedMetric.available_bytes) && storedMetric.available_bytes >= 0 ? storedMetric.available_bytes : null,
    free: Number.isSafeInteger(storedMetric.free_bytes) && storedMetric.free_bytes >= 0 ? storedMetric.free_bytes : null,
  }
  // Older agents reported byte capacity in details. Recover exact byte values without using rounded utilization.
  if (checkName === 'disk_space' && bytes.total !== null && bytes.free === null && bytes.available !== null) bytes.free = bytes.available
  // Disk usage has a well-defined used/free relationship; RAM available is not always total minus used across OSes.
  if (checkName === 'disk_space' && bytes.used === null && bytes.total !== null && bytes.free !== null && bytes.free <= bytes.total) {
    bytes.used = bytes.total - bytes.free
  }
  return {
    value: utilization,
    lastValue: fresh ? null : staleValue,
    state,
    threshold,
    thresholdIsCustom,
    gradient: GRADIENTS[state],
    totalBytes: bytes.total,
    usedBytes: bytes.used,
    freeBytes: bytes.free,
    availableBytes: bytes.available,
    checkedAt: diagnostic?.checked_at || null,
    isStale: historical,
    diagnosticResult: diagnostic?.result || null,
    unavailableReason: !diagnostic ? 'No measurement reported' : forceHistorical ? 'Computer offline · last recorded measurement' : diagnostic.is_stale ? 'Measurement is stale' : !validResult ? `Check ${diagnostic.result || 'unavailable'}` : !isPercent(value) ? 'Measurement unavailable' : '',
  }
}

export function formatPercent(value) {
  if (!isPercent(value)) return '—'
  return `${Number.isInteger(value) ? value : value.toFixed(1)}%`
}

export function formatBytes(bytes) {
  if (!Number.isSafeInteger(bytes) || bytes < 0) return 'Not available'
  if (bytes === 0) return '0 B'
  const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB']
  const exponent = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1)
  const amount = bytes / (1024 ** exponent)
  return `${Number(amount.toFixed(1))} ${units[exponent]}`
}

export function arcDashArray(value, pathLength = 1000) {
  const progressLength = isPercent(value) ? pathLength * value / 100 : 0
  return `${progressLength} ${pathLength}`
}

export function storageFillPercent(model) {
  return isPercent(model?.value) ? model.value : null
}

export function gradientIdFor(instanceId, metric) {
  const safeId = String(instanceId).replace(/[^a-zA-Z0-9_-]/g, '') || 'resource'
  return `labnexus-${safeId}-${metric}-gradient`
}

export function getLatestDiagnostic(computer, checkName) {
  return (computer?.diagnostics || []).find((diagnostic) => diagnostic.check_name === checkName) || null
}

export function connectionState(computer) {
  if (['connected', 'offline', 'unchecked'].includes(computer?.connection_status)) return computer.connection_status
  if (computer?.status === 'offline') return 'offline'
  return computer?.last_seen_at ? 'connected' : 'unchecked'
}
