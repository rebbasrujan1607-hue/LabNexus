#!/bin/bash
set -euo pipefail
set +x 2>/dev/null || true
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
source "$ROOT/scripts/labnexus-local.sh"
ln_init_paths

NETWORK_FILE="$LN_STATE_DIR/network.json"
PROFILE_TOOL="$ROOT/scripts/network_profiles.py"

if [ "${1:-}" = "--disable" ]; then
  [ "$#" -eq 1 ] || { echo 'Usage: ./configure-labnexus-lan.sh [--diagnose|--disable|--list]'; exit 2; }
  ln_require_command lsof
  if lsof -nP -iTCP:8000 -sTCP:LISTEN >/dev/null 2>&1; then
    echo 'Port 8000 is still in use. Run ./stop-labnexus.sh first; no configuration or service was changed.' >&2
    exit 1
  fi
  if [ -f "$NETWORK_FILE" ]; then
    printf 'Disable remote agent access while retaining approved profiles and TLS trust? [y/N] '
    IFS= read -r confirm < /dev/tty || { echo 'An interactive Terminal is required; no changes made.' >&2; exit 1; }
    case "$confirm" in y|Y) "$LN_BACKEND_PY" "$PROFILE_TOOL" disable "$NETWORK_FILE"; rm -f "$LN_SESSION_APPROVAL_FILE" "$LN_SESSION_APPROVAL_FILE.invalidated" ;; *) echo 'No changes made.'; exit 0 ;; esac
  else
    rm -f "$LN_SESSION_APPROVAL_FILE" "$LN_SESSION_APPROVAL_FILE.invalidated"
    echo 'Secure LAN monitoring is already disabled; any temporary approval was cleared.'
  fi
  echo 'Run ./start-labnexus.sh for local-only operation. Registrations, credentials, history, profiles and CA files remain intact.'
  exit 0
fi

if [ "${1:-}" = "--list" ]; then
  [ "$#" -eq 1 ] || { echo 'Usage: ./configure-labnexus-lan.sh [--diagnose|--disable|--list]'; exit 2; }
  if [ -f "$NETWORK_FILE" ]; then "$LN_BACKEND_PY" "$PROFILE_TOOL" list "$NETWORK_FILE"; else echo 'No approved Wi-Fi profiles; startup will be local-only.'; fi
  exit 0
fi
if [ "${1:-}" = "--diagnose" ]; then
  [ "$#" -eq 1 ] || { echo 'Usage: ./configure-labnexus-lan.sh [--diagnose|--disable|--list]'; exit 2; }
  "$LN_BACKEND_PY" "$PROFILE_TOOL" diagnose --profiles "$NETWORK_FILE" --temporary "$LN_SESSION_APPROVAL_FILE"
  exit $?
fi
[ "$#" -eq 0 ] || { echo 'Usage: ./configure-labnexus-lan.sh [--diagnose|--disable|--list]'; exit 2; }
for required in openssl lsof; do ln_require_command "$required"; done

if lsof -nP -iTCP:8000 -sTCP:LISTEN >/dev/null 2>&1; then
  echo 'Port 8000 is in use. Stop LabNexus with ./stop-labnexus.sh before changing its network profile; nothing was changed.' >&2
  exit 1
fi

identity="$("$LN_BACKEND_PY" "$PROFILE_TOOL" detect)" || {
  echo 'LabNexus could not verify the active Wi-Fi interface, route, private address and gateway. No approval was saved. Connect to the intended Wi-Fi and retry.' >&2
  exit 1
}
IFS=$'\034' read -r interface address gateway gateway_mac ssid bssid server_hostname mdns_status <<< "$identity"
printf 'Detected interface: %s\nPrivate IPv4: %s\nGateway: %s\nGateway MAC: %s\nWi-Fi name: %s\nBSSID: %s\nBonjour identity: %s (%s)\n' \
  "$interface" "$address" "$gateway" "$gateway_mac" "${ssid:-unavailable or redacted}" "${bssid:-unavailable or redacted}" "$server_hostname" "$mdns_status"
approval_mode="persistent"
if [ -n "$ssid" ]; then
  printf 'Approve this Wi-Fi network persistently? Enter a profile name (for example, Hostel Wi-Fi or Personal Hotspot), or leave empty to cancel: '
else
  echo 'macOS did not expose the Wi-Fi name. A permanent network profile cannot be created from interface/IP/gateway details alone.'
  printf 'Temporarily approve only this exact connection for up to 12 hours? The listener will close if its interface, IP, or gateway changes. Enter a session label or leave empty to cancel: '
  approval_mode="temporary"
fi
IFS= read -r profile_name < /dev/tty || { echo 'An interactive Terminal is required; no changes made.' >&2; exit 1; }
[ -n "$profile_name" ] || { echo 'No changes made.'; exit 0; }
if [ "$mdns_status" = "available" ]; then
  server_host="$server_hostname"
  printf 'Agent endpoint hostname [%s] (press Enter to use it, or enter %s for the manual IP fallback): ' "$server_hostname" "$address"
else
  server_host="$address"
  printf 'Bonjour was not verified on this Wi-Fi. Enter the current IP endpoint %s for manual fallback, or leave empty to cancel: ' "$address"
fi
IFS= read -r endpoint_choice < /dev/tty || { echo 'An interactive Terminal is required; no changes made.' >&2; exit 1; }
if [ -n "$endpoint_choice" ]; then server_host="$endpoint_choice"; fi
[ "$server_host" = "$server_hostname" ] || [ "$server_host" = "$address" ] || { echo 'Choose only the detected Bonjour hostname or current private IP; no changes made.' >&2; exit 1; }
[ "$server_host" != "$server_hostname" ] || [ "$mdns_status" = "available" ] || { echo 'Bonjour hostname verification failed. Use the displayed current-IP fallback or cancel.' >&2; exit 1; }

mkdir -p "$LN_STATE_DIR/tls"
chmod 700 "$LN_STATE_DIR" "$LN_STATE_DIR/tls"
ca_cert="$LN_STATE_DIR/tls/ca.crt"
ca_key="$LN_STATE_DIR/tls/ca.key"
if [ -e "$ca_cert" ] || [ -e "$ca_key" ]; then
  [ -f "$ca_cert" ] && [ -f "$ca_key" ] && [ ! -L "$ca_cert" ] && [ ! -L "$ca_key" ] || {
    echo 'Only part of the existing trusted CA is present. It was left untouched; recover the CA securely before continuing.' >&2
    exit 1
  }
else
  umask 077
  openssl req -x509 -newkey rsa:3072 -nodes -keyout "$ca_key" -out "$ca_cert" -days 1825 -subj "/CN=LabNexus Local Monitoring CA" -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign"
  chmod 600 "$ca_key"; chmod 644 "$ca_cert"
fi

ln_issue_lan_server_certificate "$address" "$server_hostname"
if [ "$approval_mode" = "temporary" ]; then
  "$LN_BACKEND_PY" "$PROFILE_TOOL" approve-temporary "$LN_SESSION_APPROVAL_FILE" "$profile_name" "$server_host" \
    --expected "$interface" "$address" "$gateway" "$gateway_mac" "$ssid" "$server_hostname"
  rm -f "$NETWORK_FILE".invalidated
else
  "$LN_BACKEND_PY" "$PROFILE_TOOL" approve "$NETWORK_FILE" "$profile_name" "$server_host" \
    --expected "$interface" "$address" "$gateway" "$gateway_mac" "$ssid" "$server_hostname"
  rm -f "$LN_SESSION_APPROVAL_FILE" "$LN_SESSION_APPROVAL_FILE.invalidated"
fi

echo
if [ "$approval_mode" = "temporary" ]; then
  echo "Temporarily approved '$profile_name' for this exact interface/address/gateway session (maximum 12 hours). A runtime guard stops the TLS backend when the observed connection changes. This is not a persistent approved profile."
else
  echo "Persistently approved network profile '$profile_name'. Its selector uses the Wi-Fi name and gateway hardware address; interface and DHCP IP are detected each startup."
fi
echo "Agent server identity: https://$server_host:8000"
if [ "$server_host" = "$address" ]; then
  echo 'Manual IP fallback selected: if this connection receives a different address later, stop LabNexus, approve the current connection again, and update existing agent config.json server_url values without changing their agent_token or CA file.'
fi
echo "Current dashboard remains local at http://127.0.0.1:5173."
echo 'The profile is a network selector, not authentication; TLS identity and per-device credentials still protect agents.'
echo 'No Wi-Fi password, firewall setting, router setting or port forwarding was changed.'
echo 'Allow inbound TCP 8000 only on this approved private Wi-Fi when macOS asks. Keep the dashboard and backend routes off public networks.'
echo 'Stop, then run ./start-labnexus.sh to activate this profile.'
echo 'Remote agents must trust the existing public CA certificate; never copy the private CA key.'
