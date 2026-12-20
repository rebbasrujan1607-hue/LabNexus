function Find-LabNexusProcess {
  param([string]$App)
  $Script = [regex]::Escape([IO.Path]::GetFullPath((Join-Path $App 'agent.py')))
  $Config = [regex]::Escape([IO.Path]::GetFullPath((Join-Path $App 'config.json')))
  # Match complete arguments, including quoted paths; never interpret path characters as wildcards.
  $Pattern = '^\s*(?:"[^"]+"|\S+)\s+(?:"' + $Script + '"|' + $Script + ')\s+--config\s+(?:"' + $Config + '"|' + $Config + ')(?:\s|$)'
  Get-CimInstance Win32_Process -Filter "Name = 'python.exe' OR Name = 'pythonw.exe'" -ErrorAction Stop |
    Where-Object { $_.CommandLine -and [regex]::IsMatch($_.CommandLine, $Pattern, 'IgnoreCase') }
}
