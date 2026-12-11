param(
    [Parameter(Mandatory = $true)][string]$ConfigPath,
    [Parameter(Mandatory = $true)][string]$ServerUrl
)

$ErrorActionPreference = 'Stop'
$ConfigPath = [System.IO.Path]::GetFullPath($ConfigPath)
$ConfigDir = [System.IO.Path]::GetDirectoryName($ConfigPath)
if (-not (Test-Path -LiteralPath $ConfigPath -PathType Leaf)) { throw 'The existing LabNexus agent config.json was not found.' }

$Uri = $null
if (-not [System.Uri]::TryCreate($ServerUrl, [System.UriKind]::Absolute, [ref]$Uri) -or
    $Uri.Scheme -ne 'https' -or $Uri.Port -ne 8000 -or $Uri.UserInfo -or $Uri.Query -or $Uri.Fragment) {
    throw 'ServerUrl must be a credential-free HTTPS URL on port 8000.'
}

$Config = Get-Content -LiteralPath $ConfigPath -Raw | ConvertFrom-Json
if (-not $Config.computer_code -or -not $Config.agent_token) {
    throw 'This migration is only for an already enrolled device with its existing credential. No file was changed.'
}
if (-not $Config.ca_bundle) { throw 'The existing trusted CA path is missing. No file was changed.' }
$CaPath = $Config.ca_bundle
if (-not [System.IO.Path]::IsPathRooted($CaPath)) { $CaPath = Join-Path $ConfigDir $CaPath }
if (-not (Test-Path -LiteralPath $CaPath -PathType Leaf)) { throw 'The existing trusted CA file was not found. No file was changed.' }

$Config.server_url = $Uri.GetLeftPart([System.UriPartial]::Authority).TrimEnd('/')
$TemporaryPath = Join-Path $ConfigDir ('.config-migration-' + [Guid]::NewGuid().ToString('N') + '.tmp')
$Json = ConvertTo-Json -InputObject $Config -Depth 20
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
try {
    [System.IO.File]::WriteAllText($TemporaryPath, ($Json + [Environment]::NewLine), $Utf8NoBom)
    [System.IO.File]::Replace($TemporaryPath, $ConfigPath, $null)
} finally {
    if (Test-Path -LiteralPath $TemporaryPath) { Remove-Item -LiteralPath $TemporaryPath -Force }
}

Write-Host "Updated only the server URL for $($Config.computer_code). The existing agent credential and trusted CA were preserved. Restart this device's LabNexus agent to reconnect."
