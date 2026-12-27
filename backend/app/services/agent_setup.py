"""Build narrowly scoped, sensitive onboarding bundles for authorized local agents."""

import io
import hashlib
import json
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

from app.config import BACKEND_DIR


def build_agent_setup_package(*, pc_code: str, display_name: str, operating_system: str,
                              enrollment_token: str, server_url: str, ca_certificate_path: str | None,
                              check_interval_seconds: int, cloud: bool = False, computer_id: int | None = None) -> bytes:
    """Package only the read-only agent, one-use enrollment config and public TLS CA."""
    agent_root = BACKEND_DIR.parent / "lab-agent"
    config = {
        "server_url": server_url,
        "computer_code": pc_code,
        "display_name": display_name,
        "enrollment_token": enrollment_token,
        "check_interval_seconds": check_interval_seconds,
        "extended_monitoring_enabled": False,
        "application_icons_enabled": False,
        "ca_bundle": "labnexus-ca.pem",
    }
    if cloud:
        if computer_id is None or not server_url.startswith("https://"):
            raise ValueError("Cloud setup requires an HTTPS origin and a registered device.")
        config.pop("ca_bundle")
        if urlsplit(server_url).hostname in {"127.0.0.1", "::1", "localhost"}:
            config["cloud_isolated_test"] = True
        config.update(runtime_mode="cloud", expected_computer_id=computer_id,
                      installation_id=f"cloud-{hashlib.sha256(server_url.encode()).hexdigest()[:12]}-{computer_id}")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for filename in ("agent.py", "checks.py", "advanced.py", "windows_activity.py", "application_icons.py", "client.py", "config.py", "credential_store.py", "requirements.txt"):
            archive.write(agent_root / filename, filename)
        if not cloud:
            archive.write(agent_root / "Update-LabNexus-Server.ps1", "Update-LabNexus-Server.ps1")
        archive.writestr("config.json", json.dumps(config, indent=2) + "\n")
        if not cloud:
            archive.write(ca_certificate_path, "labnexus-ca.pem")
        instructions = _instructions(pc_code, display_name, operating_system, server_url)
        if cloud:
            instructions += "\nCloud Mode: public HTTPS certificate verification is mandatory. No LAN CA or LAN endpoint updater is included. This isolated-only package expires in 15 minutes. Stop the old agent before reinstalling a rotated package. Hosted activation is not approved. For a disposable loopback test with a private test CA, follow docs/CLOUD_MODE_PHASE5.md; never disable certificate verification.\n"
        archive.writestr("README-INSTALL.txt", instructions)
        _write_script(archive, "install-macos.command", _MAC_INSTALL, executable=True)
        _write_script(archive, "install-linux.sh", _LINUX_INSTALL, executable=True)
        archive.writestr("Install-LabNexus.ps1", _WINDOWS_INSTALL)
        archive.writestr("start-agent.sh", _UNIX_START)
        archive.writestr("stop-agent.sh", _UNIX_STOP)
        archive.writestr("status-agent.sh", _UNIX_STATUS)
        archive.writestr("uninstall-agent.sh", _UNIX_UNINSTALL)
        archive.write(agent_root / "windows" / "Start-LabNexus.ps1", "Start-LabNexus.ps1")
        archive.write(agent_root / "windows" / "Find-LabNexusProcess.ps1", "Find-LabNexusProcess.ps1")
        archive.write(agent_root / "windows" / "Stop-LabNexus.ps1", "Stop-LabNexus.ps1")
        archive.write(agent_root / "windows" / "Status-LabNexus.ps1", "Status-LabNexus.ps1")
        archive.writestr("Uninstall-LabNexus.ps1", _WINDOWS_UNINSTALL)
    return output.getvalue()


def _write_script(archive: zipfile.ZipFile, filename: str, content: str, *, executable: bool) -> None:
    info = zipfile.ZipInfo(filename)
    info.compress_type = zipfile.ZIP_DEFLATED
    if executable:
        info.external_attr = (0o100755 << 16)
    archive.writestr(info, content)


def _instructions(pc_code: str, display_name: str, operating_system: str, server_url: str) -> str:
    return f"""LabNexus monitoring setup\n\nDevice: {display_name} ({pc_code})\nTarget: {operating_system}\nSecure LabNexus agent address: {server_url}\n\nThis package contains a short-lived, single-use enrollment code. Treat the ZIP as a secret, do not email or forward it, and delete it after installation. It does not contain the central operator token, a database password, or an AI provider key. On first start, the agent exchanges the code over verified HTTPS for this device's own credential. That credential is saved locally in the per-user LabNexus application folder.\n\nThe read-only agent reports operating system, CPU, memory, root-volume storage, network reachability, and available software/service checks at the configured interval. It does not read personal files, capture audio, control the computer, or run commands received from LabNexus.\n\nmacOS: open install-macos.command. If macOS blocks an unnotarized downloaded script, do not override the warning; ask the LabNexus administrator for the approved installation route.\nWindows: right-click Install-LabNexus.ps1 and choose Run with PowerShell. Windows policy may require an administrator to approve running this local script; do not weaken system policy.\nLinux: run install-linux.sh from a terminal.\n\nPython 3.10 or newer and internet access to the configured Python package index are required because this package does not bundle an interpreter. Installation creates a per-user virtual environment. Optional auto-start is offered on macOS/Linux and uses the current user's login only.\n\nIf this code expires or was already used, ask the LabNexus operator to download a fresh setup package. Starting an already enrolled agent uses its saved device credential and does not consume enrollment again.\n"""


_MAC_INSTALL = r'''#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd -P)"
umask 077
CODE="$(python3 -c 'import json,sys,re;v=json.load(open(sys.argv[1]));c=v.get("installation_id",v["computer_code"]);assert re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}",c);print(c)' "$ROOT/config.json")"
echo "Read-only collection: operating system, CPU, RAM, root-volume storage, a single configured network connectivity probe, and supported software/service availability checks. The agent does not read personal files, record audio, control this computer, or accept remote commands."
read -r -p "I am authorized to configure monitoring for this computer. Continue? [y/N] " CONSENT
if [[ "$CONSENT" != "y" && "$CONSENT" != "Y" ]]; then echo "Cancelled before agent installation."; exit 0; fi
APP="$HOME/Library/Application Support/LabNexus/agents/$CODE"
LOGDIR="$HOME/Library/Logs/LabNexus/agents/$CODE"
mkdir -p "$APP" "$LOGDIR" "$HOME/Library/LaunchAgents"
chmod 700 "$APP" "$LOGDIR"
if [[ "$CODE" == cloud-* ]] && [ -e "$APP/.labnexus-agent.lock" ]; then
  python3 -c 'import fcntl,sys; f=open(sys.argv[1],"a+b"); fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)' "$APP/.labnexus-agent.lock" || { echo "Stop the existing agent before replacing its configuration."; exit 1; }
fi
python3 -m venv "$APP/.venv"
"$APP/.venv/bin/python" -m pip install --disable-pip-version-check -r "$ROOT/requirements.txt"
for file in agent.py checks.py advanced.py windows_activity.py application_icons.py client.py config.py credential_store.py requirements.txt config.json status-agent.sh uninstall-agent.sh; do cp "$ROOT/$file" "$APP/$file"; done
chmod 600 "$APP/config.json"
if [ -f "$ROOT/labnexus-ca.pem" ]; then cp "$ROOT/labnexus-ca.pem" "$APP/"; chmod 600 "$APP/labnexus-ca.pem"; fi
echo "Extended monitoring adds installed software, Python package names, process names, window presence and battery details. No window titles or contents are sent."
read -r -p "Enable extended monitoring on this authorized computer? [y/N] " EXTENDED
if [[ "$EXTENDED" == "y" || "$EXTENDED" == "Y" ]]; then
  python3 -c 'import json,sys; p=sys.argv[1]; v=json.load(open(p)); v["extended_monitoring_enabled"]=True; json.dump(v,open(p,"w"),indent=2)' "$APP/config.json"
fi
cat > "$APP/start-agent.sh" <<EOF
#!/bin/bash
set -euo pipefail
APP="$APP"
LOGDIR="$LOGDIR"
mkdir -p "\$LOGDIR"
if [ -f "\$APP/agent.pid" ] && kill -0 "\$(cat "\$APP/agent.pid")" 2>/dev/null; then echo "LabNexus agent already running."; exit 0; fi
nohup "\$APP/.venv/bin/python" "\$APP/agent.py" --config "\$APP/config.json" >>"\$LOGDIR/agent.log" 2>&1 </dev/null &
echo \$! > "\$APP/agent.pid"
echo "LabNexus agent started. Logs: \$LOGDIR/agent.log"
EOF
cat > "$APP/stop-agent.sh" <<EOF
#!/bin/bash
set -euo pipefail
APP="$APP"
if [ -f "\$APP/agent.pid" ]; then PID=\$(cat "\$APP/agent.pid"); CMD=\$(ps -p "\$PID" -o command= 2>/dev/null || true); case "\$CMD" in *"\$APP/agent.py"*) kill -TERM "\$PID"; rm -f "\$APP/agent.pid"; echo "LabNexus agent stopped.";; *) echo "PID does not identify this agent; left untouched."; exit 1;; esac; else echo "LabNexus agent is not running."; fi
EOF
# A Cloud installer must also stop a login-managed instance before rotation.
if [[ "$CODE" == cloud-* ]]; then cp "$ROOT/stop-agent.sh" "$APP/stop-agent.sh"; fi
chmod 700 "$APP/start-agent.sh" "$APP/stop-agent.sh" "$APP/status-agent.sh" "$APP/uninstall-agent.sh"
read -r -p "Start automatically at your next login? [y/N] " ANSWER
AUTO_START=0
if [[ "$ANSWER" == "y" || "$ANSWER" == "Y" ]]; then
  PLIST="$HOME/Library/LaunchAgents/org.labnexus.agent.$CODE.plist"
  cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd"><plist version="1.0"><dict><key>Label</key><string>org.labnexus.agent.$CODE</string><key>ProgramArguments</key><array><string>$APP/.venv/bin/python</string><string>$APP/agent.py</string><string>--config</string><string>$APP/config.json</string></array><key>RunAtLoad</key><true/><key>StandardOutPath</key><string>$LOGDIR/agent.log</string><key>StandardErrorPath</key><string>$LOGDIR/agent.log</string></dict></plist>
EOF
  chmod 600 "$PLIST"
  if launchctl bootstrap "gui/$(id -u)" "$PLIST" 2>/dev/null; then
    AUTO_START=1
    echo "Current-user login startup configured and the agent was started."
  else
    echo "Could not start the login service. The installed agent remains available through start-agent.sh."
  fi
fi
if [ "$AUTO_START" -eq 0 ]; then
  read -r -p "Start the read-only monitoring agent now? [y/N] " ANSWER
  if [[ "$ANSWER" == "y" || "$ANSWER" == "Y" ]]; then "$APP/start-agent.sh"; fi
else
  echo "Monitoring was started by the current-user login service."
fi
echo "Installation complete for $CODE."
'''

_LINUX_INSTALL = r'''#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd -P)"
umask 077
CODE="$(python3 -c 'import json,sys,re;v=json.load(open(sys.argv[1]));c=v.get("installation_id",v["computer_code"]);assert re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}",c);print(c)' "$ROOT/config.json")"
echo "Read-only collection: operating system, CPU, RAM, root-volume storage, a single configured network connectivity probe, and supported software/service availability checks. No personal files or remote commands are used."
read -r -p "I am authorized to configure monitoring for this computer. Continue? [y/N] " CONSENT
if [[ "$CONSENT" != "y" && "$CONSENT" != "Y" ]]; then echo "Cancelled before agent installation."; exit 0; fi
APP="${XDG_DATA_HOME:-$HOME/.local/share}/labnexus/agents/$CODE"
LOGDIR="${XDG_STATE_HOME:-$HOME/.local/state}/labnexus/agents/$CODE"
mkdir -p "$APP" "$LOGDIR"; chmod 700 "$APP" "$LOGDIR"
if [[ "$CODE" == cloud-* ]] && [ -e "$APP/.labnexus-agent.lock" ]; then
  python3 -c 'import fcntl,sys; f=open(sys.argv[1],"a+b"); fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)' "$APP/.labnexus-agent.lock" || { echo "Stop the existing agent before replacing its configuration."; exit 1; }
fi
python3 -m venv "$APP/.venv"
"$APP/.venv/bin/python" -m pip install --disable-pip-version-check -r "$ROOT/requirements.txt"
cp "$ROOT"/{agent.py,checks.py,advanced.py,windows_activity.py,application_icons.py,client.py,config.py,credential_store.py,requirements.txt,config.json} "$APP/"
chmod 600 "$APP/config.json"
if [ -f "$ROOT/labnexus-ca.pem" ]; then cp "$ROOT/labnexus-ca.pem" "$APP/"; chmod 600 "$APP/labnexus-ca.pem"; fi
echo "Extended monitoring adds software, Python package and process names, window presence and battery details. No window titles or contents are sent."
read -r -p "Enable extended monitoring on this authorized computer? [y/N] " EXTENDED
if [[ "$EXTENDED" == "y" || "$EXTENDED" == "Y" ]]; then
  python3 -c 'import json,sys; p=sys.argv[1]; v=json.load(open(p)); v["extended_monitoring_enabled"]=True; json.dump(v,open(p,"w"),indent=2)' "$APP/config.json"
fi
cp "$ROOT"/{start-agent.sh,stop-agent.sh,status-agent.sh,uninstall-agent.sh} "$APP/"
chmod 700 "$APP"/*.sh
read -r -p "Start automatically at your next login? [y/N] " ANSWER
AUTO_START=0
if [[ "$ANSWER" == "y" || "$ANSWER" == "Y" ]]; then
 mkdir -p "$HOME/.config/systemd/user"
 cat > "$HOME/.config/systemd/user/labnexus-agent-$CODE.service" <<EOF
[Unit]
Description=LabNexus read-only monitoring agent for $CODE
[Service]
ExecStart=$APP/.venv/bin/python $APP/agent.py --config $APP/config.json
Restart=on-failure
[Install]
WantedBy=default.target
EOF
 if systemctl --user daemon-reload && systemctl --user enable --now "labnexus-agent-$CODE.service"; then AUTO_START=1; else echo "Could not start the user service. Use start-agent.sh after checking your Linux user-service configuration."; fi
fi
if [ "$AUTO_START" -eq 0 ]; then
 read -r -p "Start the read-only monitoring agent now? [y/N] " ANSWER
 if [[ "$ANSWER" == "y" || "$ANSWER" == "Y" ]]; then "$APP/start-agent.sh"; fi
else
 echo "Monitoring was started by the current-user service."
fi
echo "Installation complete for $CODE."
'''

_UNIX_START = r'''#!/bin/bash
set -euo pipefail
APP="$(cd "$(dirname "$0")" && pwd -P)"
LOGDIR="${XDG_STATE_HOME:-$HOME/.local/state}/labnexus/agents/$(basename "$APP")"
mkdir -p "$LOGDIR"
if [ -f "$APP/agent.pid" ] && kill -0 "$(cat "$APP/agent.pid")" 2>/dev/null; then
 PID="$(cat "$APP/agent.pid")"; CMD="$(ps -p "$PID" -o command= 2>/dev/null || true)"
 case "$CMD" in *"$APP/agent.py"*) echo "LabNexus agent already running."; exit 0;; esac
 rm -f "$APP/agent.pid"
fi
nohup "$APP/.venv/bin/python" "$APP/agent.py" --config "$APP/config.json" >>"$LOGDIR/agent.log" 2>&1 </dev/null & echo $! > "$APP/agent.pid"
echo "Started; local log: $LOGDIR/agent.log"
'''
_UNIX_STOP = r'''#!/bin/bash
set -euo pipefail
APP="$(cd "$(dirname "$0")" && pwd -P)"
CODE="$(basename "$APP")"
if command -v systemctl >/dev/null 2>&1 && systemctl --user is-active --quiet "labnexus-agent-$CODE.service" 2>/dev/null; then systemctl --user stop "labnexus-agent-$CODE.service"; fi
if command -v launchctl >/dev/null 2>&1; then launchctl bootout "gui/$(id -u)" "$HOME/Library/LaunchAgents/org.labnexus.agent.$CODE.plist" 2>/dev/null || true; fi
if [ -f "$APP/agent.pid" ]; then PID="$(cat "$APP/agent.pid")"; CMD="$(ps -p "$PID" -o command= 2>/dev/null || true)"; case "$CMD" in *"$APP/agent.py"*) kill -TERM "$PID"; rm -f "$APP/agent.pid"; echo "Stopped.";; *) echo "PID mismatch; left process untouched."; exit 1;; esac; else echo "Not running."; fi
'''
_UNIX_STATUS = r'''#!/bin/bash
APP="$(cd "$(dirname "$0")" && pwd -P)"
CODE="$(basename "$APP")"
if command -v systemctl >/dev/null 2>&1 && systemctl --user is-active --quiet "labnexus-agent-$CODE.service" 2>/dev/null; then echo "Agent process running (user service)."; exit 0; fi
if command -v launchctl >/dev/null 2>&1 && launchctl list "org.labnexus.agent.$CODE" >/dev/null 2>&1; then echo "Agent process running (login service)."; exit 0; fi
if [ -f "$APP/agent.pid" ] && kill -0 "$(cat "$APP/agent.pid")" 2>/dev/null; then PID="$(cat "$APP/agent.pid")"; CMD="$(ps -p "$PID" -o command= 2>/dev/null || true)"; case "$CMD" in *"$APP/agent.py"*) echo "Agent process running."; exit 0;; esac; fi
echo "Agent process stopped."
'''
_UNIX_UNINSTALL = r'''#!/bin/bash
set -euo pipefail
APP="$(cd "$(dirname "$0")" && pwd -P)"
"$APP/stop-agent.sh" || true
read -r -p "Remove this user's LabNexus agent files and local credential? [y/N] " ANSWER
if [[ "$ANSWER" == "y" || "$ANSWER" == "Y" ]]; then
  CODE="$(basename "$APP")"
  PLIST="$HOME/Library/LaunchAgents/org.labnexus.agent.$CODE.plist"
  launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
  rm -f "$PLIST"
  if command -v systemctl >/dev/null 2>&1; then systemctl --user disable --now "labnexus-agent-$CODE.service" 2>/dev/null || true; rm -f "$HOME/.config/systemd/user/labnexus-agent-$CODE.service"; systemctl --user daemon-reload 2>/dev/null || true; fi
  case "$APP" in
    "$HOME/Library/Application Support/LabNexus/agents/"*|"$HOME/.local/share/labnexus/agents/"*) rm -rf "$APP";;
    *) echo "Unexpected install path; no files removed."; exit 1;;
  esac
  echo "Agent application files removed. Logs are retained."
else echo "Cancelled."; fi
'''

_WINDOWS_INSTALL = r'''$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Config = Get-Content (Join-Path $Root 'config.json') | ConvertFrom-Json
Write-Host 'Read-only collection: OS, CPU, RAM, root-volume storage, one configured network probe, and supported software/service checks. No personal files or remote commands are used.'
$Consent = Read-Host 'I am authorized to configure monitoring for this computer. Continue? [y/N]'
if ($Consent -notmatch '^(y|Y)$') { Write-Host 'Cancelled before agent installation.'; exit 0 }
$Instance = if ($Config.installation_id) { $Config.installation_id } else { $Config.computer_code }
if ($Instance -notmatch '^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$') { throw 'Invalid agent installation identity.' }
$App = Join-Path $env:LOCALAPPDATA ("LabNexus\agents\" + $Instance)
$LogDir = Join-Path $env:LOCALAPPDATA ("LabNexus\logs\" + $Instance)
New-Item -ItemType Directory -Force -Path $App,$LogDir | Out-Null
if ($Config.runtime_mode -eq 'cloud') {
  # Remove inherited and explicit permissions by installing a fresh protected DACL.
  $Identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
  $Acl = New-Object System.Security.AccessControl.DirectorySecurity
  $Acl.SetAccessRuleProtection($true, $false)
  $Rule = [System.Security.AccessControl.FileSystemAccessRule]::new($Identity, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
  $Acl.AddAccessRule($Rule)
  Set-Acl -LiteralPath $App -AclObject $Acl
  if (Test-Path (Join-Path $App 'Find-LabNexusProcess.ps1')) {
    . (Join-Path $App 'Find-LabNexusProcess.ps1')
    if (Find-LabNexusProcess $App) { throw 'Stop the existing agent before replacing its configuration.' }
  }
} else {
  try { icacls $App /inheritance:r /grant:r "$($env:USERNAME):(OI)(CI)F" | Out-Null } catch { Write-Warning 'Could not tighten folder permissions. Use a private Windows user account and contact the administrator.' }
}
py -3 -m venv (Join-Path $App '.venv')
& (Join-Path $App '.venv\Scripts\python.exe') -m pip install --disable-pip-version-check -r (Join-Path $Root 'requirements.txt')
Copy-Item (Join-Path $Root 'agent.py'),(Join-Path $Root 'checks.py'),(Join-Path $Root 'advanced.py'),(Join-Path $Root 'application_icons.py'),(Join-Path $Root 'client.py'),(Join-Path $Root 'config.py'),(Join-Path $Root 'credential_store.py'),(Join-Path $Root 'requirements.txt'),(Join-Path $Root 'config.json'),(Join-Path $Root 'Start-LabNexus.ps1'),(Join-Path $Root 'Stop-LabNexus.ps1'),(Join-Path $Root 'Status-LabNexus.ps1'),(Join-Path $Root 'Uninstall-LabNexus.ps1') -Destination $App -Force
foreach ($Optional in @('labnexus-ca.pem','Update-LabNexus-Server.ps1')) { if (Test-Path (Join-Path $Root $Optional)) { Copy-Item (Join-Path $Root $Optional) -Destination $App -Force } }
if ($Config.runtime_mode -eq 'cloud') {
  $Private = Join-Path $App 'config.json'
  $PrivateAcl = New-Object System.Security.AccessControl.FileSecurity
  $PrivateAcl.SetAccessRuleProtection($true, $false)
  $PrivateAcl.AddAccessRule([System.Security.AccessControl.FileSystemAccessRule]::new($Identity, 'FullControl', 'Allow'))
  Set-Acl -LiteralPath $Private -AclObject $PrivateAcl
}
Copy-Item (Join-Path $Root 'windows_activity.py'),(Join-Path $Root 'Find-LabNexusProcess.ps1') -Destination $App -Force
Write-Host 'Extended monitoring adds software, Python package and process names, window presence and battery details. No window titles or contents are sent.'
$Extended = Read-Host 'Enable extended monitoring on this authorized computer? [y/N]'
if ($Extended -match '^(y|Y)$') {
  $Config.extended_monitoring_enabled = $true
  Write-Host 'Optional application icons send installed application artwork to LabNexus. Confirm permission to collect and use that artwork.'
  $Icons = Read-Host 'Separately authorize native application icon collection? [y/N]'
  if ($Icons -match '^(y|Y)$') { $Config.application_icons_enabled = $true }
  $ConfigPath = Join-Path $App 'config.json'
  [System.IO.File]::WriteAllText($ConfigPath, ($Config | ConvertTo-Json -Depth 10), (New-Object System.Text.UTF8Encoding $false))
}
Write-Host "Installed for $($Config.computer_code). Start with Start-LabNexus.ps1."
$Answer = Read-Host 'Start the read-only monitoring agent now? [y/N]'
if ($Answer -match '^(y|Y)$') { & (Join-Path $App 'Start-LabNexus.ps1') }
$Answer = Read-Host 'Add current-user login startup? [y/N]'
if ($Answer -match '^(y|Y)$') {
  $Startup = [Environment]::GetFolderPath('Startup')
  $Launcher = Join-Path $Startup ("LabNexus-" + $Instance + '.cmd')
  "powershell.exe -NoProfile -File `"$App\Start-LabNexus.ps1`"" | Set-Content -Encoding ASCII $Launcher
}
'''
_WINDOWS_UNINSTALL = r'''$ErrorActionPreference = 'Stop'
$App = Split-Path -Parent $MyInvocation.MyCommand.Path
& (Join-Path $App 'Stop-LabNexus.ps1')
$Answer = Read-Host 'Remove this user’s LabNexus agent files and local credential? [y/N]'
if ($Answer -match '^(y|Y)$') { $Expected = Join-Path $env:LOCALAPPDATA 'LabNexus\agents'; if ($App.StartsWith($Expected,[StringComparison]::OrdinalIgnoreCase)) { $Code = Split-Path $App -Leaf; $Startup = [Environment]::GetFolderPath('Startup'); Remove-Item -LiteralPath (Join-Path $Startup ("LabNexus-" + $Code + '.cmd')) -Force -ErrorAction SilentlyContinue; Remove-Item -LiteralPath $App -Recurse -Force; Write-Host 'Agent files removed; logs retained.' } else { throw 'Unexpected install path; nothing removed.' } } else { Write-Host 'Cancelled.' }
'''
