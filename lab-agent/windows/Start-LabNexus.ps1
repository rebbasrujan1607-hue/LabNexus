$ErrorActionPreference = 'Stop'
$App = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $App '.venv\Scripts\python.exe'
. (Join-Path $App 'Find-LabNexusProcess.ps1')
$Process = Find-LabNexusProcess $App
if ($Process) { Write-Host 'LabNexus agent is already running.'; exit 0 }
$LogDir = Join-Path $env:LOCALAPPDATA ("LabNexus\logs\" + (Split-Path $App -Leaf)); New-Item -ItemType Directory -Force $LogDir | Out-Null
$StdoutLog = Join-Path $LogDir 'agent-output.log'; $StderrLog = Join-Path $LogDir 'agent.log'
$Arguments = '"{0}" --config "{1}"' -f (Join-Path $App 'agent.py'), (Join-Path $App 'config.json')
Start-Process -FilePath $Python -ArgumentList $Arguments -WorkingDirectory $App -WindowStyle Hidden -RedirectStandardOutput $StdoutLog -RedirectStandardError $StderrLog
for ($Attempt = 0; $Attempt -lt 16; $Attempt++) {
  if (Find-LabNexusProcess $App) { Write-Host "Agent process running. Local logs: $StderrLog and $StdoutLog"; exit 0 }
  Start-Sleep -Milliseconds 500
}
throw "Agent process was not found after launch. Check local logs: $StderrLog and $StdoutLog"
