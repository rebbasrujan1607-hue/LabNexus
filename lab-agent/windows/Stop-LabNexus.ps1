$App = Split-Path -Parent $MyInvocation.MyCommand.Path
$ErrorActionPreference = 'Stop'
. (Join-Path $App 'Find-LabNexusProcess.ps1')
$Processes = @(Find-LabNexusProcess $App)
foreach ($Process in $Processes) {
  $Current = Find-LabNexusProcess $App | Where-Object { $_.ProcessId -eq $Process.ProcessId }
  if ($Current) { Stop-Process -Id $Process.ProcessId -Confirm:$true }
}
if (-not $Processes) { Write-Host 'LabNexus agent is not running.' }
