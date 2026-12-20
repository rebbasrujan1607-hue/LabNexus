$App = Split-Path -Parent $MyInvocation.MyCommand.Path
$ErrorActionPreference = 'Stop'
. (Join-Path $App 'Find-LabNexusProcess.ps1')
$Process = Find-LabNexusProcess $App
if ($Process) { Write-Host 'Agent process running.' } else { Write-Host 'Agent process stopped.' }
