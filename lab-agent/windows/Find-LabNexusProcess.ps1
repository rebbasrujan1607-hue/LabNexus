function Find-LabNexusProcess {
  param([string]$App)
  $Python = Join-Path $App '.venv\Scripts\python.exe'
  & $Python (Join-Path $App 'agent.py') --config (Join-Path $App 'config.json') --local-control status | Out-Null
  if ($LASTEXITCODE -eq 3) { return $true }
  if ($LASTEXITCODE -ne 0) { throw 'Could not verify the agent lock.' }
  return $false
}
