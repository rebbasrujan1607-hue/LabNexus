$App = Split-Path -Parent $MyInvocation.MyCommand.Path
$ErrorActionPreference = 'Stop'
$Python = Join-Path $App '.venv\Scripts\python.exe'
& $Python (Join-Path $App 'agent.py') --config (Join-Path $App 'config.json') --local-control stop
if ($LASTEXITCODE -ne 0) { throw 'Could not confirm agent shutdown. Leave the installation in place.' }
