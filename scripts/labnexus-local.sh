#!/bin/bash
# Shared implementation for the root-level LabNexus local service commands.
LN_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
LN_BACKEND_PY="$LN_ROOT/.venv/bin/python"
LN_AGENT_PY="$LN_ROOT/lab-agent/.venv/bin/python"
LN_FRONTEND_BIN="$LN_ROOT/frontend/node_modules/.bin/vite"
LN_SECRET_FILE="$LN_ROOT/.labnexus.secret"
LN_FRONTEND_URL="http://127.0.0.1:5173"
LN_BACKEND_URL="http://127.0.0.1:8000"
LN_BACKEND_BIND="127.0.0.1"
LN_BACKEND_READY_TIMEOUT_SECONDS="${LABNEXUS_BACKEND_READY_TIMEOUT_SECONDS:-180}"
LN_LAN_ENABLED=0
LN_LAN_ADDRESS=""
LN_LAN_INTERFACE=""
LN_NETWORK_PROFILE=""
LN_LAN_GATEWAY=""
LN_LAN_GATEWAY_MAC=""
LN_LAN_SSID=""
LN_LAN_SERVER_HOSTNAME=""
LN_LAN_LOCAL_HOSTNAME=""
LN_MDNS_STATUS="unavailable"
LN_LAN_FALLBACK_REASON=""
LN_LAN_APPROVAL_KIND=""
LN_SESSION_APPROVAL_FILE=""
LN_STARTED_NETWORK_GUARD=0
LN_CA_CERT=""
LN_TLS_ARGS=()
LN_CURL_TLS_ARGS=()
LN_DEVICE_CODE="DEV-MAC-01"
LN_BACKEND_LOG_MANAGED=0
LN_BACKEND_PID=""
LN_BACKEND_STACK_CAPTURED_PID=""
LN_FRONTEND_LOG_MANAGED=0
LN_AGENT_LOG_MANAGED=0
LN_AGENT_HEARTBEAT_CUTOFF_US=""
LN_STARTED_BACKEND=0
LN_STARTED_FRONTEND=0
LN_STARTED_AGENT=0
LN_HEALTH_HTTP_STATUS="000"
LN_HEALTH_TLS_VERIFY="unknown"
LN_HEALTH_PROBE_DETAIL="No health probe has run."

ln_capture_secret_environment() {
  LN_SUPPLIED_OPERATOR_TOKEN="${MONITORING_OPERATOR_TOKEN:-}"
  LN_SUPPLIED_AGENT_TOKEN="${LABNEXUS_AGENT_TOKEN:-}"
  LN_SUPPLIED_AI_API_KEY="${AI_API_KEY:-}"
  LN_SUPPLIED_GROQ_API_KEY="${GROQ_API_KEY:-}"
  LN_SUPPLIED_PREVIEW_USERNAME="${PREVIEW_AUTH_USERNAME:-}"
  LN_SUPPLIED_PREVIEW_PASSWORD="${PREVIEW_AUTH_PASSWORD:-}"
  export -n LN_SUPPLIED_OPERATOR_TOKEN LN_SUPPLIED_AGENT_TOKEN LN_SUPPLIED_AI_API_KEY LN_SUPPLIED_GROQ_API_KEY LN_SUPPLIED_PREVIEW_USERNAME LN_SUPPLIED_PREVIEW_PASSWORD 2>/dev/null || true
  unset MONITORING_OPERATOR_TOKEN LABNEXUS_AGENT_TOKEN AI_API_KEY OPENAI_API_KEY GROQ_API_KEY PREVIEW_AUTH_USERNAME PREVIEW_AUTH_PASSWORD
}

ln_init_paths() {
  local root_key
  root_key="$(printf '%s' "$LN_ROOT" | cksum | awk '{print $1}')"
  LN_STATE_DIR="$HOME/Library/Application Support/LabNexus/local/$root_key"
  LN_LOG_DIR="$HOME/Library/Logs/LabNexus/$root_key"
  (umask 077; mkdir -p "$LN_STATE_DIR" "$LN_LOG_DIR") || {
    echo "LabNexus: ERROR: Could not create private runtime and log directories." >&2
    return 1
  }
  chmod 700 "$LN_STATE_DIR" "$LN_LOG_DIR" 2>/dev/null || true
  LN_SESSION_APPROVAL_FILE="$LN_STATE_DIR/session-network.json"
}

ln_set_local_only_network() {
  LN_BACKEND_BIND="127.0.0.1"; LN_BACKEND_URL="http://127.0.0.1:8000"
  LN_LAN_ENABLED=0; LN_LAN_ADDRESS=""; LN_LAN_INTERFACE=""; LN_NETWORK_PROFILE=""; LN_LAN_GATEWAY=""; LN_LAN_GATEWAY_MAC=""; LN_LAN_SSID=""; LN_LAN_SERVER_HOSTNAME=""; LN_LAN_LOCAL_HOSTNAME=""; LN_MDNS_STATUS="unavailable"; LN_CA_CERT=""; LN_TLS_ARGS=(); LN_CURL_TLS_ARGS=(); LN_LAN_APPROVAL_KIND=""
}

ln_fallback_local_only() {
  local reason="$1"
  LN_LAN_FALLBACK_REASON="$reason"
  ln_set_local_only_network
  ln_note "Saved LAN monitoring configuration is unavailable ($reason). Starting local-only; remote agents will remain offline. Saved registrations, credentials, and LAN files were not deleted. To repair LAN mode, run ./configure-labnexus-lan.sh after connecting to the intended private network. To disable it permanently, stop LabNexus and run ./configure-labnexus-lan.sh --disable."
}

ln_current_lan_interface() {
  "$LN_BACKEND_PY" "$LN_ROOT/scripts/network_profiles.py" match "$1" 2>/dev/null
}

ln_current_temporary_network() {
  "$LN_BACKEND_PY" "$LN_ROOT/scripts/network_profiles.py" match-temporary "$1" 2>/dev/null
}

ln_validate_lan_tls() {
  local server_cert="$1" server_key="$2" ca_cert="$3" address="$4" hostname="$5" cert_public_key key_public_key
  [ -f "$server_cert" ] && [ ! -L "$server_cert" ] || return 1
  [ -f "$server_key" ] && [ ! -L "$server_key" ] || return 1
  [ -f "$ca_cert" ] && [ ! -L "$ca_cert" ] || return 1
  openssl verify -CAfile "$ca_cert" -verify_ip "$address" "$server_cert" >/dev/null 2>&1 || return 1
  openssl verify -CAfile "$ca_cert" -verify_hostname "$hostname" "$server_cert" >/dev/null 2>&1 || return 1
  cert_public_key="$(openssl x509 -in "$server_cert" -pubkey -noout 2>/dev/null)" || return 1
  key_public_key="$(openssl rsa -in "$server_key" -pubout 2>/dev/null)" || return 1
  [ -n "$cert_public_key" ] && [ "$cert_public_key" = "$key_public_key" ]
}

ln_issue_lan_server_certificate() {
  local address="$1" hostname="$2" tls_dir="$LN_STATE_DIR/tls"
  local key_tmp="$tls_dir/server.key.new.$$" cert_tmp="$tls_dir/server.crt.new.$$"
  local csr_tmp="$tls_dir/server.csr.new.$$" ext_tmp="$tls_dir/server.ext.new.$$"
  local ca_public ca_key_public
  umask 077
  [ -f "$tls_dir/ca.crt" ] && [ ! -L "$tls_dir/ca.crt" ] || { ln_error "The saved trusted LabNexus CA is missing; approve network profiles again only after reviewing the CA state."; return 1; }
  [ -f "$tls_dir/ca.key" ] && [ ! -L "$tls_dir/ca.key" ] || { ln_error "The saved private CA key is missing; no replacement CA was generated."; return 1; }
  ca_public="$(openssl x509 -in "$tls_dir/ca.crt" -pubkey -noout 2>/dev/null)" || return 1
  ca_key_public="$(openssl rsa -in "$tls_dir/ca.key" -pubout 2>/dev/null)" || return 1
  [ -n "$ca_public" ] && [ "$ca_public" = "$ca_key_public" ] || { ln_error "The saved CA key does not match its trusted certificate; no TLS material was replaced."; return 1; }
  openssl x509 -in "$tls_dir/ca.crt" -checkend 0 -noout >/dev/null 2>&1 || { ln_error "The saved trusted CA is expired; no replacement CA was generated."; return 1; }
  if [ -f "$tls_dir/server.crt" ] && ! openssl verify -no_check_time -CAfile "$tls_dir/ca.crt" "$tls_dir/server.crt" >/dev/null 2>&1; then
    ln_error "The existing server certificate is not signed by the saved CA; no trusted CA material was replaced."
    return 1
  fi
  if ln_validate_lan_tls "$tls_dir/server.crt" "$tls_dir/server.key" "$tls_dir/ca.crt" "$address" "$hostname"; then
    return 0
  fi
  # The DNS identity and trusted CA were verified above. A changed DHCP address
  # only requires adding its current IP SAN; agents continue to use the DNS SAN.
  openssl req -new -newkey rsa:3072 -nodes -keyout "$key_tmp" -out "$csr_tmp" -subj "/CN=$hostname" >/dev/null 2>&1 || { rm -f "$key_tmp" "$csr_tmp" "$ext_tmp" "$cert_tmp"; ln_error "Could not create a TLS server certificate for the approved network."; return 1; }
  cat > "$ext_tmp" <<EOF
subjectAltName=DNS:$hostname,IP:$address
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
EOF
  openssl x509 -req -in "$csr_tmp" -CA "$tls_dir/ca.crt" -CAkey "$tls_dir/ca.key" -CAcreateserial -out "$cert_tmp" -days 397 -sha256 -extfile "$ext_tmp" >/dev/null 2>&1 || { rm -f "$key_tmp" "$csr_tmp" "$ext_tmp" "$cert_tmp"; ln_error "Could not sign the TLS server certificate with the existing trusted CA."; return 1; }
  if ! openssl verify -CAfile "$tls_dir/ca.crt" -verify_hostname "$hostname" "$cert_tmp" >/dev/null 2>&1 || ! openssl verify -CAfile "$tls_dir/ca.crt" -verify_ip "$address" "$cert_tmp" >/dev/null 2>&1; then
    rm -f "$key_tmp" "$csr_tmp" "$ext_tmp" "$cert_tmp"
    ln_error "The generated TLS certificate failed identity or CA verification; it was discarded."
    return 1
  fi
  chmod 600 "$key_tmp"; chmod 644 "$cert_tmp"
  mv "$key_tmp" "$tls_dir/server.key" && mv "$cert_tmp" "$tls_dir/server.crt" || { rm -f "$key_tmp" "$cert_tmp"; ln_error "Could not install the verified TLS leaf certificate."; return 1; }
  rm -f "$csr_tmp" "$ext_tmp"
  ln_note "Issued a verified TLS leaf certificate for $hostname and the current approved DHCP address; the existing trusted CA was retained."
}

ln_load_network_configuration() {
  local network_file="$LN_STATE_DIR/network.json" mode owner selected_network fallback_reason approval_file _gateway _gateway_mac
  LN_LAN_FALLBACK_REASON=""
  fallback_reason=""
  ln_set_local_only_network
  approval_file="${LN_SESSION_APPROVAL_FILE:-$LN_STATE_DIR/session-network.json}"
  if [ ! -f "$network_file" ]; then
    if [ ! -f "$approval_file" ]; then return 0; fi
    fallback_reason="no persistent network profile is configured"
  elif [ -L "$network_file" ]; then
    fallback_reason="the saved network profile file is a symbolic link"
  else
    mode="$(stat -f '%Lp' "$network_file" 2>/dev/null || stat -c '%a' "$network_file" 2>/dev/null || true)"
    owner="$(stat -f '%u' "$network_file" 2>/dev/null || stat -c '%u' "$network_file" 2>/dev/null || true)"
    if [ -n "$owner" ] && [ "$owner" != "$(id -u)" ]; then
      fallback_reason="the network profile file is owned by another user"
    elif [ "$mode" != "600" ] && ! chmod 600 "$network_file"; then
      fallback_reason="the network profile permissions could not be secured"
    else
      local network_started="$SECONDS"
      ln_note "Startup stage BEGIN: approved Wi-Fi identity and current address validation"
      if selected_network="$(ln_current_lan_interface "$network_file")"; then
        ln_note "Startup stage END: approved Wi-Fi identity and current address validation elapsed=$((SECONDS - network_started))s result=0"
        IFS=$'\034' read -r LN_NETWORK_PROFILE LN_LAN_INTERFACE LN_LAN_ADDRESS LN_LAN_GATEWAY LN_LAN_GATEWAY_MAC LN_LAN_SSID LN_LAN_SERVER_HOSTNAME LN_LAN_LOCAL_HOSTNAME LN_MDNS_STATUS <<< "$selected_network"
        LN_LAN_APPROVAL_KIND="persistent"
      else
        ln_note "Startup stage END: approved Wi-Fi identity and current address validation elapsed=$((SECONDS - network_started))s result=unmatched-or-unavailable"
        fallback_reason="the current Wi-Fi profile is unapproved, could not be identified reliably, or the Mac's Bonjour identity changed"
      fi
    fi
  fi
  if [ -z "$LN_LAN_INTERFACE" ] && [ -f "$approval_file" ]; then
    if selected_network="$(ln_current_temporary_network "$approval_file")"; then
      IFS=$'\034' read -r LN_NETWORK_PROFILE LN_LAN_INTERFACE LN_LAN_ADDRESS LN_LAN_GATEWAY LN_LAN_GATEWAY_MAC LN_LAN_SSID LN_LAN_SERVER_HOSTNAME LN_LAN_LOCAL_HOSTNAME LN_MDNS_STATUS <<< "$selected_network"
      LN_LAN_APPROVAL_KIND="temporary"
      ln_note "Temporary operator-approved network session matched the current interface, address and gateway. A runtime guard will close the listener if they change."
      fallback_reason=""
    else
      fallback_reason="${fallback_reason:-the temporary network approval expired or its connection identity changed}"
    fi
  fi
  if [ -z "$LN_LAN_INTERFACE" ]; then
    [ -n "$fallback_reason" ] || fallback_reason="no approved network profile is available"
    if [ -f "${LN_STATE_DIR}/network.json.invalidated" ]; then
      fallback_reason="$(cat "${LN_STATE_DIR}/network.json.invalidated" 2>/dev/null || printf '%s' "$fallback_reason")"
    elif [ -f "${LN_STATE_DIR}/session-network.json.invalidated" ]; then
      fallback_reason="$(cat "${LN_STATE_DIR}/session-network.json.invalidated" 2>/dev/null || printf '%s' "$fallback_reason")"
    fi
    ln_fallback_local_only "$fallback_reason"
    return 0
  fi
  LN_CA_CERT="$LN_STATE_DIR/tls/ca.crt"
  local server_cert="$LN_STATE_DIR/tls/server.crt" server_key="$LN_STATE_DIR/tls/server.key"
  if [ "${1:-}" = "refresh" ]; then
    if ! ln_startup_stage "stable hostname and DHCP-address TLS certificate validation/refresh" ln_issue_lan_server_certificate "$LN_LAN_ADDRESS" "$LN_LAN_LOCAL_HOSTNAME"; then
      ln_fallback_local_only "the trusted CA, stable hostname certificate, or current DHCP-address certificate could not be verified"
      return 0
    fi
  elif ! ln_startup_stage "stable hostname and DHCP-address TLS certificate validation" ln_validate_lan_tls "$LN_STATE_DIR/tls/server.crt" "$LN_STATE_DIR/tls/server.key" "$LN_CA_CERT" "$LN_LAN_ADDRESS" "$LN_LAN_LOCAL_HOSTNAME"; then
    ln_fallback_local_only "the trusted CA, stable hostname certificate, or current DHCP-address certificate could not be verified"
    return 0
  fi
  mode="$(stat -f '%Lp' "$server_key" 2>/dev/null || stat -c '%a' "$server_key" 2>/dev/null || true)"
  if [ "$mode" != "600" ] && ! chmod 600 "$server_key"; then ln_fallback_local_only "the TLS private-key permissions could not be secured"; return 0; fi
  if [ "${1:-}" = "refresh" ]; then rm -f "$network_file.invalidated" "$approval_file.invalidated"; fi
  LN_BACKEND_BIND="$LN_LAN_ADDRESS"
  LN_BACKEND_URL="https://$LN_LAN_ADDRESS:8000"
  LN_TLS_ARGS=(--ssl-certfile "$server_cert" --ssl-keyfile "$server_key")
  LN_CURL_TLS_ARGS=(--cacert "$LN_CA_CERT")
  LN_LAN_ENABLED=1
  ln_note "Secure agent listener configured for profile '$LN_NETWORK_PROFILE' on $LN_LAN_INTERFACE ($LN_LAN_ADDRESS:8000); stable agent identity is $LN_LAN_SERVER_HOSTNAME; all remote non-agent routes remain blocked."
}

ln_timestamp() { date '+%Y-%m-%dT%H:%M:%S%z' 2>/dev/null || printf 'time-unavailable'; }
ln_error() { printf 'LabNexus: [%s] ERROR: %s\n' "$(ln_timestamp)" "$*" >&2; }
ln_note() { printf 'LabNexus: [%s] %s\n' "$(ln_timestamp)" "$*"; }

ln_startup_stage() {
  local stage="$1" started="$SECONDS" result=0
  shift
  ln_note "Startup stage BEGIN: $stage"
  "$@" || result=$?
  ln_note "Startup stage END: $stage elapsed=$((SECONDS - started))s result=$result"
  return "$result"
}

ln_validate_backend_ready_timeout() {
  local value="$LN_BACKEND_READY_TIMEOUT_SECONDS"
  case "$value" in
    ''|*[!0-9]*) ln_error "LABNEXUS_BACKEND_READY_TIMEOUT_SECONDS must be an integer from 30 through 600."; return 1 ;;
  esac
  while [ "${value#0}" != "$value" ]; do value="${value#0}"; done
  [ -n "$value" ] || value=0
  if [ "${#value}" -gt 3 ] || [ "$value" -lt 30 ] || [ "$value" -gt 600 ]; then
    ln_error "LABNEXUS_BACKEND_READY_TIMEOUT_SECONDS must be an integer from 30 through 600."
    return 1
  fi
  LN_BACKEND_READY_TIMEOUT_SECONDS="$value"
  ln_note "Backend health readiness window: ${LN_BACKEND_READY_TIMEOUT_SECONDS}s."
}
ln_pidfile() { printf '%s/%s.pid' "$LN_STATE_DIR" "$1"; }
ln_logfile() { printf '%s/%s.log' "$LN_LOG_DIR" "$1"; }

ln_require_command() {
  command -v "$1" >/dev/null 2>&1 || {
    ln_error "Required command '$1' was not found. Install it through the normal project setup, then retry."
    return 1
  }
}

ln_check_required_commands() {
  local failed=0 command_name
  for command_name in curl lsof ps python3 node npm git env; do
    ln_require_command "$command_name" || failed=1
  done
  [ "$failed" -eq 0 ]
}

ln_check_backend_environment() {
  [ -x "$LN_BACKEND_PY" ] || { ln_error "Backend environment missing at .venv. Create it and install backend/requirements.txt."; return 1; }
  [ -f "$LN_ROOT/.venv/pyvenv.cfg" ] || { ln_error "The backend Python environment is incomplete: .venv/pyvenv.cfg is missing."; return 1; }
  [ -f "$LN_ROOT/backend/app/main.py" ] || { ln_error "Backend entry point backend/app/main.py is missing."; return 1; }
  ln_note "Backend preflight is file-only; installed runtime packages are validated by the real Uvicorn process to avoid duplicate imports."
}

ln_check_agent_environment() {
  [ -x "$LN_AGENT_PY" ] || { ln_error "Agent environment missing at lab-agent/.venv. Create it and install lab-agent/requirements.txt."; return 1; }
  "$LN_AGENT_PY" -c 'import httpx, psutil' >/dev/null 2>&1 || {
    ln_error "httpx or psutil is missing from lab-agent/.venv. Reinstall lab-agent/requirements.txt."
    return 1
  }
}

ln_check_frontend_environment() {
  [ -x "$LN_FRONTEND_BIN" ] || { ln_error "Frontend dependencies missing. Run 'npm ci --prefix frontend'."; return 1; }
  "$LN_FRONTEND_BIN" --version >/dev/null 2>&1 || { ln_error "Vite cannot start. Run 'npm ci --prefix frontend'."; return 1; }
}

ln_check_dependencies() {
  ln_startup_stage "required executable checks" ln_check_required_commands || return $?
  ln_startup_stage "backend interpreter and entrypoint checks" ln_check_backend_environment || return $?
  ln_startup_stage "monitoring-agent virtual environment and imports" ln_check_agent_environment || return $?
  ln_startup_stage "frontend dependencies and Vite version" ln_check_frontend_environment || return $?
  ln_startup_stage "registered-agent configuration validation" ln_check_agent_configuration
}

ln_check_agent_configuration() {
  [ -f "$LN_ROOT/lab-agent/config.json" ] || {
    ln_error "Private lab-agent/config.json is missing. Restore the existing DEV-MAC-01 configuration; this launcher will not register a computer."
    return 1
  }
  "$LN_AGENT_PY" - "$LN_ROOT/lab-agent/config.json" "$LN_DEVICE_CODE" "$LN_LAN_ENABLED" "$LN_LAN_SERVER_HOSTNAME" <<'PY' >/dev/null 2>&1 || {
import json, sys
from pathlib import Path
from urllib.parse import urlsplit
settings = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
if settings.get("computer_code") != sys.argv[2]:
    raise SystemExit(2)
url = urlsplit(settings.get("server_url", ""))
local = url.scheme == "http" and url.hostname in {"127.0.0.1", "localhost", "::1"} and url.port == 8000
lan = sys.argv[3] == "1" and url.scheme == "https" and url.hostname == sys.argv[4] and url.port == 8000
if not local and not lan:
    raise SystemExit(3)
PY
    ln_error "lab-agent/config.json must target the existing DEV-MAC-01 and local backend at 127.0.0.1:8000. It was not changed."
    return 1
  }
}

ln_secret_file_check() {
  [ -e "$LN_SECRET_FILE" ] || return 0
  [ -f "$LN_SECRET_FILE" ] && [ ! -L "$LN_SECRET_FILE" ] || {
    ln_error "Local credential file must be a regular file, not a symlink: $LN_SECRET_FILE"
    return 1
  }
  local owner mode
  owner="$(stat -f '%u' "$LN_SECRET_FILE" 2>/dev/null || stat -c '%u' "$LN_SECRET_FILE" 2>/dev/null || true)"
  mode="$(stat -f '%Lp' "$LN_SECRET_FILE" 2>/dev/null || stat -c '%a' "$LN_SECRET_FILE" 2>/dev/null || true)"
  [ -z "$owner" ] || [ "$owner" = "$(id -u)" ] || { ln_error "Local credential file is not owned by the current user."; return 1; }
  if [ "$mode" != "600" ]; then
    chmod 600 "$LN_SECRET_FILE" || { ln_error "Could not restrict local credential file permissions."; return 1; }
  fi
  "$LN_BACKEND_PY" - "$LN_SECRET_FILE" <<'PY' >/dev/null 2>&1 || {
import json, sys
from pathlib import Path
value = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
if not isinstance(value, dict):
    raise SystemExit(1)
PY
    ln_error "The ignored local credential file is not valid JSON. Move it aside; no credential values were displayed."
    return 1
  }
}

ln_read_secret() {
  "$LN_BACKEND_PY" - "$LN_SECRET_FILE" "$1" <<'PY' 2>/dev/null || true
import json, sys
from pathlib import Path
path = Path(sys.argv[1])
if path.is_file():
    value = json.loads(path.read_text(encoding="utf-8")).get(sys.argv[2], "")
    if isinstance(value, str):
        sys.stdout.write(value)
PY
}

ln_read_dotenv_operator_token() {
  local env_file="$LN_ROOT/.env" mode owner
  [ -f "$env_file" ] && [ ! -L "$env_file" ] || return 0
  mode="$(stat -f '%Lp' "$env_file" 2>/dev/null || stat -c '%a' "$env_file" 2>/dev/null || true)"
  owner="$(stat -f '%u' "$env_file" 2>/dev/null || stat -c '%u' "$env_file" 2>/dev/null || true)"
  if { [ "$mode" != "600" ] && [ "$mode" != "400" ]; } || { [ -n "$owner" ] && [ "$owner" != "$(id -u)" ]; }; then
    ln_note "Ignoring operator credentials in .env because its permissions are not owner-only; secure the file or enter the token when prompted."
    return 0
  fi
  (cd "$LN_ROOT" && "$LN_BACKEND_PY" -c 'from dotenv import dotenv_values; import sys; value=dotenv_values(".env").get("MONITORING_OPERATOR_TOKEN", ""); sys.stdout.write(value or "")' 2>/dev/null) || true
}

ln_read_config_agent_token() {
  local config_file="$LN_ROOT/lab-agent/config.json" mode owner
  mode="$(stat -f '%Lp' "$config_file" 2>/dev/null || stat -c '%a' "$config_file" 2>/dev/null || true)"
  owner="$(stat -f '%u' "$config_file" 2>/dev/null || stat -c '%u' "$config_file" 2>/dev/null || true)"
  if { [ "$mode" != "600" ] && [ "$mode" != "400" ]; } || { [ -n "$owner" ] && [ "$owner" != "$(id -u)" ]; }; then
    "$LN_AGENT_PY" - "$config_file" <<'PY' >/dev/null 2>&1
import json, sys
from pathlib import Path
raise SystemExit(0 if json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")).get("agent_token") else 1)
PY
    local has_token=$?
    if [ "$has_token" -eq 0 ]; then ln_note "Ignoring the agent token in config.json because its permissions are not owner-only; secure the file or enter the existing token when prompted."; fi
    return 0
  fi
  "$LN_AGENT_PY" - "$config_file" <<'PY' 2>/dev/null || true
import json, sys
from pathlib import Path
value = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")).get("agent_token", "")
if isinstance(value, str):
    sys.stdout.write(value)
PY
}

ln_prompt_hidden() {
  local prompt="$1" value
  if ! { exec 9<>/dev/tty; } 2>/dev/null; then
    ln_error "No interactive Terminal is available for the missing credential prompt. Run ./start-labnexus.sh from macOS Terminal."
    return 1
  fi
  printf '%s' "$prompt" >&9
  if ! IFS= read -r -s -u 9 value; then
    printf '\n' >&9
    exec 9>&-
    ln_error "Could not read the credential. No value was stored."
    return 1
  fi
  printf '\n' >&9
  exec 9>&-
  printf '%s' "$value"
}

ln_save_secrets() {
  git -C "$LN_ROOT" check-ignore -q -- .labnexus.secret || {
    ln_error "Credentials were not saved: .labnexus.secret is not ignored by Git. Keep .gitignore intact and add a suitable ignore rule before retrying."
    return 1
  }
  printf '%s\0%s\0' "$LN_OPERATOR_TOKEN" "$LN_AGENT_TOKEN" | "$LN_BACKEND_PY" -c '
import json, os, sys, tempfile
path = sys.argv[1]
parts = sys.stdin.buffer.read().split(b"\0")
if len(parts) < 3 or not parts[0] or not parts[1]:
    raise SystemExit(2)
data = {"monitoring_operator_token": parts[0].decode(), "agent_token": parts[1].decode()}
fd, temporary = tempfile.mkstemp(prefix=".labnexus-secret-", dir=os.path.dirname(path))
try:
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as output:
        json.dump(data, output)
        output.write("\n")
    os.replace(temporary, path)
    os.chmod(path, 0o600)
except Exception:
    try: os.unlink(temporary)
    except OSError: pass
    raise
' "$LN_SECRET_FILE" || { ln_error "Could not save local credentials securely; no credential values were displayed."; return 1; }
}

ln_prepare_credentials() {
  local supplied_operator supplied_agent lookup_started
  ln_startup_stage "private local credential file validation" ln_secret_file_check || return 1
  supplied_operator="${LN_SUPPLIED_OPERATOR_TOKEN:-}"
  supplied_agent="${LN_SUPPLIED_AGENT_TOKEN:-}"
  export -n MONITORING_OPERATOR_TOKEN LABNEXUS_AGENT_TOKEN LN_OPERATOR_TOKEN LN_AGENT_TOKEN 2>/dev/null || true
  LN_OPERATOR_TOKEN="$supplied_operator"
  if [ -n "$LN_OPERATOR_TOKEN" ]; then ln_note "Operator credential source: inherited environment (value hidden)."; fi
  if [ -z "$LN_OPERATOR_TOKEN" ]; then
    lookup_started="$SECONDS"
    ln_note "Startup stage BEGIN: existing operator credential lookup in protected .env"
    LN_OPERATOR_TOKEN="$(ln_read_dotenv_operator_token)"
    ln_note "Startup stage END: existing operator credential lookup in protected .env elapsed=$((SECONDS - lookup_started))s"
    [ -z "$LN_OPERATOR_TOKEN" ] || ln_note "Operator credential source: protected .env (value hidden)."
  fi
  if [ -z "$LN_OPERATOR_TOKEN" ]; then
    lookup_started="$SECONDS"
    ln_note "Startup stage BEGIN: existing operator credential lookup in private local file"
    LN_OPERATOR_TOKEN="$(ln_read_secret monitoring_operator_token)"
    ln_note "Startup stage END: existing operator credential lookup in private local file elapsed=$((SECONDS - lookup_started))s"
    [ -z "$LN_OPERATOR_TOKEN" ] || ln_note "Operator credential source: private local file (value hidden)."
  fi
  LN_AGENT_TOKEN="$supplied_agent"
  if [ -n "$LN_AGENT_TOKEN" ]; then ln_note "DEV-MAC-01 credential source: inherited environment (value hidden)."; fi
  if [ -z "$LN_AGENT_TOKEN" ]; then
    lookup_started="$SECONDS"
    ln_note "Startup stage BEGIN: existing DEV-MAC-01 credential lookup in agent configuration"
    LN_AGENT_TOKEN="$(ln_read_config_agent_token)"
    ln_note "Startup stage END: existing DEV-MAC-01 credential lookup in agent configuration elapsed=$((SECONDS - lookup_started))s"
    [ -z "$LN_AGENT_TOKEN" ] || ln_note "DEV-MAC-01 credential source: existing agent configuration (value hidden)."
  fi
  if [ -z "$LN_AGENT_TOKEN" ]; then
    lookup_started="$SECONDS"
    ln_note "Startup stage BEGIN: existing DEV-MAC-01 credential lookup in private local file"
    LN_AGENT_TOKEN="$(ln_read_secret agent_token)"
    ln_note "Startup stage END: existing DEV-MAC-01 credential lookup in private local file elapsed=$((SECONDS - lookup_started))s"
    [ -z "$LN_AGENT_TOKEN" ] || ln_note "DEV-MAC-01 credential source: private local file (value hidden)."
  fi
  local prompted=0
  if [ -z "$LN_OPERATOR_TOKEN" ]; then
    ln_note "Waiting for hidden entry of the existing operator credential."
    LN_OPERATOR_TOKEN="$(ln_prompt_hidden 'Enter the existing LabNexus monitoring operator token (input hidden): ')" || return 1
    [ -n "$LN_OPERATOR_TOKEN" ] || { ln_error "Operator token cannot be empty."; return 1; }
    prompted=1
  fi
  if [ -z "$LN_AGENT_TOKEN" ]; then
    ln_note "Waiting for hidden entry of the existing DEV-MAC-01 credential."
    LN_AGENT_TOKEN="$(ln_prompt_hidden 'Enter the existing DEV-MAC-01 agent token (input hidden; no new token will be generated): ')" || return 1
    [ -n "$LN_AGENT_TOKEN" ] || { ln_error "Agent token cannot be empty."; return 1; }
    prompted=1
  fi
  if [ "$prompted" -eq 1 ]; then
    ln_startup_stage "secure save of existing credentials" ln_save_secrets || return 1
    ln_note "Credentials saved in a private, Git-ignored file with owner-only permissions."
  fi
  export -n LN_OPERATOR_TOKEN LN_AGENT_TOKEN 2>/dev/null || true
}

ln_process_matches_service() {
  local pid="$1" service="$2" command cwd expected
  case "$pid" in ''|*[!0-9]*) return 1 ;; esac
  kill -0 "$pid" 2>/dev/null || return 1
  command="$(ps -p "$pid" -o command= 2>/dev/null)" || return 2
  [ -n "$command" ] || return 2
  case "$service" in
    backend) case "$command" in *uvicorn*app.main:app*) ;; *) return 1 ;; esac; expected="$LN_ROOT" ;;
    frontend) case "$command" in *vite*) ;; *) return 1 ;; esac; expected="$LN_ROOT/frontend" ;;
    agent) case "$command" in *agent.py*--config*config.json*) ;; *) return 1 ;; esac; expected="$LN_ROOT/lab-agent" ;;
    network_guard)
      case "$command" in
        *network_profiles.py*watch-temporary*"$LN_SESSION_APPROVAL_FILE"*|*network_profiles.py*watch-profile*"$LN_STATE_DIR/network.json"*) ;;
        *) return 1 ;;
      esac
      expected="$LN_ROOT"
      ;;
    *) return 1 ;;
  esac
  cwd="$(lsof -a -p "$pid" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p' | head -n 1)"
  [ -n "$cwd" ] || return 2
  [ "$cwd" = "$expected" ]
}

ln_loopback_listener() {
  local pid="$1" port="$2" names address
  names="$(lsof -a -p "$pid" -nP -iTCP:"$port" -sTCP:LISTEN -Fn 2>/dev/null | sed -n 's/^n//p')"
  [ -n "$names" ] || return 2
  while IFS= read -r address; do
    if [ "$port" = "8000" ] && [ "$LN_LAN_ENABLED" -eq 1 ]; then
      case "$address" in
        *"$LN_BACKEND_BIND:$port"|*"[$LN_BACKEND_BIND]:$port"|*"127.0.0.1:$port"|*"localhost:$port"|*"[::1]:$port"|*"::1:$port") ;;
        *) return 1 ;;
      esac
    else
      case "$address" in *"127.0.0.1:$port"|*"localhost:$port"|*"[::1]:$port"|*"::1:$port") ;; *) return 1 ;; esac
    fi
  done <<EOF
$names
EOF
}

ln_find_process_by_scan() {
  local service="$1" table line pid command
  table="$(ps -Ao pid=,command= 2>/dev/null)" || return 2
  [ -n "$table" ] || return 2
  while IFS= read -r line; do
    line="${line#"${line%%[![:space:]]*}"}"
    pid="${line%% *}"
    command="${line#* }"
    case "$service:$command" in
      backend:*uvicorn*app.main:app*) ;;
      frontend:*vite*) ;;
      agent:*agent.py*--config*config.json*) ;;
      network_guard:*network_profiles.py*watch-temporary*|network_guard:*network_profiles.py*watch-profile*) ;;
      *) continue ;;
    esac
    if ln_process_matches_service "$pid" "$service"; then printf '%s\n' "$pid"; return 0; else
      local match_result=$?
      [ "$match_result" -ne 2 ] || return 2
    fi
  done <<EOF
$table
EOF
  return 1
}

ln_find_existing_service() {
  local service="$1" port="${2:-}" file candidate pids pid
  LN_FOUND_PID=""
  LN_FOUND_MANAGED=0
  file="$(ln_pidfile "$service")"
  if [ -f "$file" ]; then
    candidate="$(cat "$file" 2>/dev/null || true)"
    if ln_process_matches_service "$candidate" "$service"; then
      LN_FOUND_PID="$candidate"; LN_FOUND_MANAGED=1; return 0
    else
      local match_result=$?
      [ "$match_result" -ne 2 ] || return 2
    fi
    rm -f "$file"
  fi
  if [ -n "$port" ]; then
    pids="$(lsof -nP -tiTCP:"$port" -sTCP:LISTEN 2>/dev/null || true)"
    for pid in $pids; do
      if ln_process_matches_service "$pid" "$service"; then
        LN_FOUND_PID="$pid"; LN_FOUND_MANAGED=0; return 0
      else
        local match_result=$?
        [ "$match_result" -ne 2 ] || return 2
      fi
    done
    [ -z "$pids" ] || return 3
  fi
  if candidate="$(ln_find_process_by_scan "$service" 2>/dev/null)"; then
    if [ -n "$candidate" ]; then LN_FOUND_PID="$candidate"; return 0; fi
  else
    local scan_result=$?
    [ "$scan_result" -ne 2 ] || return 2
  fi
  return 1
}

ln_check_service_ports() {
  local port service pids pid found
  for service in backend frontend; do
    if [ "$service" = backend ]; then port=8000; else port=5173; fi
    local port_check_started="$SECONDS"
    ln_note "Startup stage BEGIN: ownership check for port $port"
    pids="$(lsof -nP -tiTCP:"$port" -sTCP:LISTEN 2>/dev/null || true)"
    ln_note "Startup stage END: ownership check for port $port elapsed=$((SECONDS - port_check_started))s"
    [ -n "$pids" ] || continue
    found=0
    for pid in $pids; do
      if ln_process_matches_service "$pid" "$service"; then
        if ! ln_loopback_listener "$pid" "$port"; then
          ln_error "Verified LabNexus $service PID $pid is not listening only on the configured local interface for port $port. It will not be reused or stopped. Inspect the listener, then retry."
          return 1
        fi
        found=1
        ln_note "$service service already runs on the configured local listener on port $port (PID $pid); it will be reused and not stopped unless managed by this launcher."
      fi
    done
    if [ "$found" -eq 0 ]; then
      ln_error "Port $port is occupied by a process that cannot be verified as this LabNexus service. Nothing was terminated. Inspect it with: lsof -nP -iTCP:$port -sTCP:LISTEN. Stop or reconfigure it yourself, then retry."
      return 1
    fi
  done
}

ln_check_duplicate_agent_process() {
  if ! ps -Ao pid=,command= >/dev/null 2>&1; then
    ln_error "Process inspection is unavailable, so the launcher cannot safely prevent duplicate agent processes. Run from a normal macOS Terminal session."
    return 1
  fi
  if ln_find_existing_service agent ""; then
    ln_note "The DEV-MAC-01 monitoring agent already runs (PID $LN_FOUND_PID); it will not be duplicated."
  else
    local scan_result=$?
    [ "$scan_result" -ne 2 ] || {
      ln_error "Could not safely inspect the existing process list for a duplicate agent; no services were started."
      return 1
    }
  fi
}

ln_preflight_ports() {
  ln_startup_stage "fixed-port ownership checks (8000 and 5173)" ln_check_service_ports || return $?
  ln_startup_stage "duplicate monitoring-agent detection" ln_check_duplicate_agent_process
}

ln_save_pid() {
  local service="$1" pid="$2" file
  file="$(ln_pidfile "$service")"
  (umask 077; printf '%s\n' "$pid" > "$file.tmp" && mv "$file.tmp" "$file") || return 1
  chmod 600 "$file" 2>/dev/null || true
}

ln_start_backend() {
  local pid result launch_started
  launch_started="$SECONDS"
  ln_note "Backend launch configuration: interpreter=$LN_BACKEND_PY cwd=$LN_ROOT app_dir=$LN_ROOT/backend bind=$LN_BACKEND_BIND port=8000 mode=$([ "$LN_LAN_ENABLED" -eq 1 ] && printf 'verified-TLS-LAN' || printf 'local-only')"
  if ln_find_existing_service backend 8000; then
    LN_BACKEND_LOG_MANAGED="$LN_FOUND_MANAGED"
    LN_BACKEND_PID="$LN_FOUND_PID"
    ln_note "Backend process reused: pid=$LN_BACKEND_PID managed=$LN_FOUND_MANAGED"
    return 0
  else result=$?; fi
  [ "$result" -ne 3 ] || { ln_error "Port 8000 is occupied by an unverified process."; return 1; }
  [ "$result" -ne 2 ] || { ln_error "Could not safely inspect a possible existing backend process; no duplicate was started."; return 1; }
  ( cd "$LN_ROOT"
    umask 077
    unset LABNEXUS_AGENT_TOKEN LN_AGENT_TOKEN
    export APP_ENV=development
    if [ "$LN_LAN_ENABLED" -eq 1 ]; then
      export MONITORING_LAN_ENABLED=true
      export MONITORING_LAN_ADDRESS="$LN_LAN_ADDRESS"
      export MONITORING_LAN_SERVER_HOSTNAME="$LN_LAN_SERVER_HOSTNAME"
      export MONITORING_LAN_CERTIFICATE_PATH="$LN_STATE_DIR/tls/server.crt"
      export MONITORING_LAN_PRIVATE_KEY_PATH="$LN_STATE_DIR/tls/server.key"
      export MONITORING_LAN_CA_CERTIFICATE_PATH="$LN_CA_CERT"
    else
      export MONITORING_LAN_ENABLED=false
      unset MONITORING_LAN_ADDRESS MONITORING_LAN_SERVER_HOSTNAME MONITORING_LAN_CERTIFICATE_PATH MONITORING_LAN_PRIVATE_KEY_PATH MONITORING_LAN_CA_CERTIFICATE_PATH
    fi
    export MONITORING_OPERATOR_TOKEN="$LN_OPERATOR_TOKEN"
    [ -z "${LN_SUPPLIED_AI_API_KEY:-}" ] || export AI_API_KEY="$LN_SUPPLIED_AI_API_KEY"
    [ -z "${LN_SUPPLIED_GROQ_API_KEY:-}" ] || export GROQ_API_KEY="$LN_SUPPLIED_GROQ_API_KEY"
    [ -z "${LN_SUPPLIED_PREVIEW_USERNAME:-}" ] || export PREVIEW_AUTH_USERNAME="$LN_SUPPLIED_PREVIEW_USERNAME"
    [ -z "${LN_SUPPLIED_PREVIEW_PASSWORD:-}" ] || export PREVIEW_AUTH_PASSWORD="$LN_SUPPLIED_PREVIEW_PASSWORD"
    export PYTHONPATH="$LN_ROOT/backend${PYTHONPATH:+:$PYTHONPATH}"
    ln_note "Backend process creation beginning with the project virtual-environment interpreter."
    nohup "$LN_BACKEND_PY" -m uvicorn app.main:app --app-dir "$LN_ROOT/backend" --host "$LN_BACKEND_BIND" --port 8000 --no-access-log ${LN_TLS_ARGS[@]+"${LN_TLS_ARGS[@]}"} >>"$(ln_logfile backend)" 2>&1 </dev/null &
    pid=$!
    ln_note "Backend child spawned: pid=$pid; writing its private PID record."
    if ! ln_save_pid backend "$pid"; then kill -TERM "$pid" 2>/dev/null || true; return 1; fi
    ln_note "Backend PID record written: pid=$pid."
  ) || return 1
  LN_BACKEND_PID="$(cat "$(ln_pidfile backend)" 2>/dev/null || true)"
  LN_BACKEND_LOG_MANAGED=1
  LN_STARTED_BACKEND=1
  ln_note "Starting FastAPI backend; pid=$LN_BACKEND_PID launch-stage-elapsed=$((SECONDS - launch_started))s log=$(ln_logfile backend)"
}

ln_start_network_guard() {
  [ "$LN_LAN_ENABLED" -eq 1 ] || return 0
  local pid result
  if [ "$LN_BACKEND_LOG_MANAGED" -ne 1 ] && [ "$LN_STARTED_BACKEND" -ne 1 ]; then
    ln_error "Secure LAN monitoring requires a backend process managed by this launcher; an unmanaged listener will not be guarded or stopped."
    return 1
  fi
  if ln_find_existing_service network_guard ""; then
    LN_STARTED_NETWORK_GUARD=0
    ln_note "Approved-network runtime guard already runs as PID $LN_FOUND_PID."
    return 0
  else result=$?; fi
  [ "$result" -ne 2 ] || { ln_error "Could not safely inspect an existing temporary network guard."; return 1; }
  ( cd "$LN_ROOT"
    if [ "$LN_LAN_APPROVAL_KIND" = "temporary" ]; then
      nohup "$LN_BACKEND_PY" "$LN_ROOT/scripts/network_profiles.py" watch-temporary "$LN_SESSION_APPROVAL_FILE" "$LN_BACKEND_PID" "$LN_ROOT" >>"$(ln_logfile network_guard)" 2>&1 </dev/null &
    else
      nohup "$LN_BACKEND_PY" "$LN_ROOT/scripts/network_profiles.py" watch-profile "$LN_STATE_DIR/network.json" "$LN_BACKEND_PID" "$LN_ROOT" "$LN_LAN_INTERFACE" "$LN_LAN_ADDRESS" "$LN_LAN_GATEWAY" "$LN_LAN_GATEWAY_MAC" "$LN_LAN_SSID" "$LN_LAN_LOCAL_HOSTNAME" "$LN_NETWORK_PROFILE" >>"$(ln_logfile network_guard)" 2>&1 </dev/null &
    fi
    pid=$!
    if ! ln_save_pid network_guard "$pid"; then kill -TERM "$pid" 2>/dev/null || true; return 1; fi
  ) || return 1
  pid="$(cat "$(ln_pidfile network_guard)" 2>/dev/null || true)"
  if ! ln_process_matches_service "$pid" network_guard; then
    kill -TERM "$pid" 2>/dev/null || true
    rm -f "$(ln_pidfile network_guard)"
    ln_error "Approved-network runtime guard did not remain active; LAN startup was rejected."
    return 1
  fi
  LN_STARTED_NETWORK_GUARD=1
  ln_note "Approved-network runtime guard started as PID $pid; interface/address/profile changes close the verified TLS listener."
}

ln_backend_health_probe() {
  local output result
  if output="$(curl --noproxy '*' ${LN_CURL_TLS_ARGS[@]+"${LN_CURL_TLS_ARGS[@]}"} --silent --show-error --fail --output /dev/null --write-out 'HTTP_STATUS=%{http_code}; TLS_VERIFY=%{ssl_verify_result}' --max-time 2 "$LN_BACKEND_URL/api/health" 2>&1)"; then
    result=0
  else
    result=$?
  fi
  LN_HEALTH_HTTP_STATUS="$(printf '%s\n' "$output" | sed -n 's/.*HTTP_STATUS=\([0-9][0-9][0-9]\).*/\1/p' | tail -n 1)"
  LN_HEALTH_TLS_VERIFY="$(printf '%s\n' "$output" | sed -n 's/.*TLS_VERIFY=\([0-9][0-9]*\).*/\1/p' | tail -n 1)"
  [ -n "$LN_HEALTH_HTTP_STATUS" ] || LN_HEALTH_HTTP_STATUS="000"
  [ -n "$LN_HEALTH_TLS_VERIFY" ] || LN_HEALTH_TLS_VERIFY="unavailable"
  if [ "$result" -eq 0 ]; then
    LN_HEALTH_PROBE_DETAIL="HTTP $LN_HEALTH_HTTP_STATUS; TLS verify result $LN_HEALTH_TLS_VERIFY"
    return 0
  fi
  LN_HEALTH_PROBE_DETAIL="curl exit $result: $output"
  return 1
}

ln_backend_process_state() {
  local pid result
  pid="${LN_BACKEND_PID:-}"
  if [ -z "$pid" ] && [ -f "$(ln_pidfile backend)" ]; then pid="$(cat "$(ln_pidfile backend)" 2>/dev/null || true)"; fi
  case "$pid" in ''|*[!0-9]*) LN_BACKEND_PROCESS_DETAIL="No valid backend PID was recorded."; return 1 ;; esac
  if ! kill -0 "$pid" 2>/dev/null; then
    LN_BACKEND_PROCESS_DETAIL="Backend process PID $pid exited before becoming healthy."
    return 1
  fi
  if ln_process_matches_service "$pid" backend; then
    LN_BACKEND_PROCESS_DETAIL="Backend PID $pid remains running."
    return 0
  else result=$?; fi
  if [ "$result" -eq 2 ]; then
    LN_BACKEND_PROCESS_DETAIL="Backend PID $pid is still present, but its process identity is not yet available."
    return 2
  fi
  LN_BACKEND_PROCESS_DETAIL="PID $pid is present but no longer matches the expected LabNexus Uvicorn backend."
  return 1
}

ln_capture_backend_stack() {
  local pid="${LN_BACKEND_PID:-}" stack_file
  case "$pid" in ''|*[!0-9]*) return 1 ;; esac
  [ "$LN_BACKEND_STACK_CAPTURED_PID" != "$pid" ] || return 0
  LN_BACKEND_STACK_CAPTURED_PID="$pid"
  if ! command -v sample >/dev/null 2>&1; then
    ln_note "macOS process stack sampling is unavailable; backend PID $pid remains alive without readiness."
    return 1
  fi
  stack_file="$(ln_logfile backend).startup-stack-$pid.txt"
  if (umask 077; sample "$pid" 1 1 -file "$stack_file" >/dev/null 2>&1); then
    chmod 600 "$stack_file" 2>/dev/null || true
    ln_note "Captured a private macOS startup stack sample for backend PID $pid: $stack_file"
    return 0
  fi
  rm -f "$stack_file"
  ln_note "Could not capture a macOS stack sample for backend PID $pid (sampling permission or process exit)."
  return 1
}

ln_wait_backend_round() {
  local max_seconds="$1" started elapsed process_result last_progress=0
  started="$SECONDS"
  while :; do
    elapsed=$((SECONDS - started))
    [ "$elapsed" -lt "$max_seconds" ] || break
    if ln_backend_process_state; then
      :
    else
      process_result=$?
      [ "$process_result" -ne 1 ] || return 2
    fi
    if ln_backend_health_probe; then
      ln_note "Backend health check passed at $LN_BACKEND_URL/api/health ($LN_HEALTH_PROBE_DETAIL)."
      return 0
    fi
    elapsed=$((SECONDS - started))
    if [ "$elapsed" -ge $((last_progress + 10)) ] && [ "$elapsed" -lt "$max_seconds" ]; then
      ln_note "Backend is still initializing; elapsed=${elapsed}s of ${max_seconds}s, PID detail: $LN_BACKEND_PROCESS_DETAIL, last health probe: $LN_HEALTH_PROBE_DETAIL."
      last_progress="$elapsed"
    fi
    if [ "$LN_LAN_ENABLED" -eq 1 ]; then
      case "$LN_HEALTH_HTTP_STATUS" in
        403) return 1 ;;
        000)
          case "$LN_HEALTH_PROBE_DETAIL" in
            *"curl exit 60:"*|*"curl exit 35:"*|*"curl exit 77:"*) return 1 ;;
          esac
          # Connection refusal, reset, and timeout can occur while Uvicorn is
          # still importing the app. Keep retrying for the configured readiness
          # window; only explicit TLS verification/handshake errors above are
          # treated as an immediate LAN configuration failure.
          ;;
      esac
    fi
    elapsed=$((SECONDS - started))
    [ "$elapsed" -lt "$max_seconds" ] || break
    sleep 1
  done
  return 1
}

ln_wait_backend() {
  local round_result
  if ln_wait_backend_round "$LN_BACKEND_READY_TIMEOUT_SECONDS"; then return 0; else round_result=$?; fi
  if [ "$round_result" -eq 2 ]; then
    ln_error "$LN_BACKEND_PROCESS_DETAIL Last health probe: $LN_HEALTH_PROBE_DETAIL (HTTP $LN_HEALTH_HTTP_STATUS; TLS verify result $LN_HEALTH_TLS_VERIFY). Review $(ln_logfile backend)."
    return 1
  fi
  if [ "$LN_LAN_ENABLED" -eq 1 ]; then
    if [ "$LN_HEALTH_HTTP_STATUS" != "000" ] && [ "$LN_HEALTH_HTTP_STATUS" != "403" ]; then
      ln_error "LAN health probe reached the backend but it returned HTTP $LN_HEALTH_HTTP_STATUS (TLS verify result $LN_HEALTH_TLS_VERIFY). This is an application/database health failure, so LAN mode was not hidden by fallback. Review $(ln_logfile backend)."
      return 1
    fi
    ln_note "LAN health probe failed: $LN_HEALTH_PROBE_DETAIL (HTTP $LN_HEALTH_HTTP_STATUS; TLS verify result $LN_HEALTH_TLS_VERIFY). Falling back to local-only mode; no TLS verification is being bypassed."
    if [ "$LN_STARTED_BACKEND" -eq 1 ]; then
      if ln_backend_process_state; then ln_capture_backend_stack || true; fi
      ln_stop_one backend || { ln_error "Could not safely stop the failed LAN backend; it was left managed and local-only fallback was not started."; return 1; }
      LN_STARTED_BACKEND=0
    fi
    LN_BACKEND_LOG_MANAGED=0
    ln_set_local_only_network
    ln_note "Restarting FastAPI on 127.0.0.1:8000. Remote agents are disabled; registered computers and credentials remain unchanged."
    ln_start_backend || return 1
    if ln_wait_backend_round "$LN_BACKEND_READY_TIMEOUT_SECONDS"; then
      ln_note "Local-only mode is ready. To restore remote agents, connect to the intended private network and run ./configure-labnexus-lan.sh."
      return 0
    fi
    if ln_backend_process_state; then ln_capture_backend_stack || true; fi
    ln_error "Local-only backend readiness failed after ${LN_BACKEND_READY_TIMEOUT_SECONDS}s: $LN_HEALTH_PROBE_DETAIL (HTTP $LN_HEALTH_HTTP_STATUS; TLS verify result $LN_HEALTH_TLS_VERIFY). Review $(ln_logfile backend)."
    return 1
  fi
  if ln_backend_process_state; then ln_capture_backend_stack || true; fi
  ln_error "Backend readiness deadline expired after ${LN_BACKEND_READY_TIMEOUT_SECONDS}s at $LN_BACKEND_URL/api/health. $LN_BACKEND_PROCESS_DETAIL Last probe: $LN_HEALTH_PROBE_DETAIL (HTTP $LN_HEALTH_HTTP_STATUS; TLS verify result $LN_HEALTH_TLS_VERIFY). Review $(ln_logfile backend)."
  return 1
}

# Supply the existing operator credential via curl's stdin, never process arguments.
ln_device_directory() {
  local token
  token="${LN_OPERATOR_TOKEN:-${LN_SUPPLIED_OPERATOR_TOKEN:-}}"
  [ -n "$token" ] || token="$(ln_read_secret monitoring_operator_token)"
  [ -n "$token" ] || token="$(ln_read_dotenv_operator_token)"
  [ -n "$token" ] || return 1
  printf '%s' "$token" | "$LN_BACKEND_PY" -c 'import json,sys; print("header = " + json.dumps("Authorization: Bearer " + sys.stdin.read()))' |
    curl --config - --noproxy '*' ${LN_CURL_TLS_ARGS[@]+"${LN_CURL_TLS_ARGS[@]}"} --silent --show-error --fail --max-time 4 "$LN_BACKEND_URL/api/monitoring/devices"
}

ln_device_connection_status() {
  local response
  response="$(ln_device_directory 2>/dev/null)" || return 1
  printf '%s' "$response" | "$LN_BACKEND_PY" -c '
import json, sys
for item in json.load(sys.stdin).get("items", []):
    if item.get("pc_code") == "DEV-MAC-01":
        print(item.get("connection_status", "unknown").capitalize())
        raise SystemExit(0)
raise SystemExit(4)
' 2>/dev/null
}

ln_require_registered_device() {
  local status
  status="$(ln_device_connection_status 2>/dev/null)" || {
    ln_error "DEV-MAC-01 is absent from the local monitoring directory. The launcher will not register or replace it; restore the existing database/configuration, then retry."
    return 1
  }
  ln_note "Existing registered device DEV-MAC-01 found (currently $status)."
}

ln_start_frontend() {
  local pid result
  if ln_find_existing_service frontend 5173; then
    LN_FRONTEND_LOG_MANAGED="$LN_FOUND_MANAGED"
    return 0
  else result=$?; fi
  [ "$result" -ne 3 ] || { ln_error "Port 5173 is occupied by a process that is not a verified LabNexus Vite frontend."; return 1; }
  [ "$result" -ne 2 ] || { ln_error "Could not safely inspect a possible existing frontend process; no duplicate was started."; return 1; }
  ( cd "$LN_ROOT/frontend"
    umask 077
    if [ -n "$LN_CA_CERT" ]; then
      nohup env -i PATH="$PATH" HOME="$HOME" TMPDIR="${TMPDIR:-/tmp}" VITE_BACKEND_TARGET="$LN_BACKEND_URL" NODE_EXTRA_CA_CERTS="$LN_CA_CERT" "$LN_FRONTEND_BIN" --host 127.0.0.1 --port 5173 --strictPort >>"$(ln_logfile frontend)" 2>&1 </dev/null &
    else
      nohup env -i PATH="$PATH" HOME="$HOME" TMPDIR="${TMPDIR:-/tmp}" VITE_BACKEND_TARGET="$LN_BACKEND_URL" "$LN_FRONTEND_BIN" --host 127.0.0.1 --port 5173 --strictPort >>"$(ln_logfile frontend)" 2>&1 </dev/null &
    fi
    pid=$!
    if ! ln_save_pid frontend "$pid"; then kill -TERM "$pid" 2>/dev/null || true; return 1; fi
  ) || return 1
  LN_FRONTEND_LOG_MANAGED=1
  LN_STARTED_FRONTEND=1
  ln_note "Starting Vite frontend; log: $(ln_logfile frontend)"
}

ln_wait_frontend() {
  local started="$SECONDS" elapsed remaining request_timeout
  while :; do
    elapsed=$((SECONDS - started))
    [ "$elapsed" -lt 30 ] || break
    remaining=$((30 - elapsed))
    request_timeout=3
    [ "$remaining" -ge "$request_timeout" ] || request_timeout="$remaining"
    if ln_frontend_health_probe "$request_timeout"; then
      ln_note "Frontend API proxy is healthy at $LN_FRONTEND_URL/api/health ($LN_FRONTEND_PROBE_DETAIL)."
      return 0
    fi
    elapsed=$((SECONDS - started))
    [ "$elapsed" -lt 30 ] || break
    sleep 1
  done
  ln_error "Frontend API proxy did not return a healthy response within 30 seconds. Last probe: $LN_FRONTEND_PROBE_DETAIL. Review $(ln_logfile frontend); port 5173 is strict and will not move to 5174."
  return 1
}

ln_frontend_health_probe() {
  local request_timeout="$1" output result http_status body valid
  if output="$(curl --noproxy '*' --silent --show-error --write-out '\nLABNEXUS_HTTP_STATUS=%{http_code}' --max-time "$request_timeout" "$LN_FRONTEND_URL/api/health" 2>&1)"; then
    result=0
  else
    result=$?
  fi
  http_status="$(printf '%s\n' "$output" | sed -n 's/^LABNEXUS_HTTP_STATUS=\([0-9][0-9][0-9]\)$/\1/p' | tail -n 1)"
  [ -n "$http_status" ] || http_status=000
  body="$(printf '%s\n' "$output" | sed '$d')"
  valid=1
  if [ "$result" -eq 0 ] && [ "$http_status" = 200 ]; then
    if printf '%s' "$body" | "$LN_BACKEND_PY" -c 'import json,sys; x=json.load(sys.stdin); raise SystemExit(0 if x.get("status") == "healthy" and x.get("application") == "LabNexus" and x.get("database") == "connected" else 1)' >/dev/null 2>&1; then
      valid=0
    fi
  fi
  if [ "$valid" -eq 0 ]; then
    LN_FRONTEND_PROBE_DETAIL="HTTP 200; healthy application and connected database"
    return 0
  fi
  LN_FRONTEND_PROBE_DETAIL="curl exit $result; HTTP $http_status; expected healthy LabNexus response with connected database"
  return 1
}

ln_start_agent() {
  local pid result heartbeat_cutoff
  if ln_find_existing_service agent ""; then
    LN_AGENT_LOG_MANAGED="$LN_FOUND_MANAGED"
    return 0
  else result=$?; fi
  [ "$result" -ne 2 ] || { ln_error "Could not safely inspect whether the monitoring agent is already running; no duplicate was started."; return 1; }
  heartbeat_cutoff="$("$LN_BACKEND_PY" -c 'from datetime import datetime, timezone; print(int(datetime.now(timezone.utc).timestamp() * 1000000))')" || {
    ln_error "Could not record the agent restart time for fresh heartbeat verification."
    return 1
  }
  case "$heartbeat_cutoff" in ''|*[!0-9]*) ln_error "Could not record a valid agent restart time for fresh heartbeat verification."; return 1 ;; esac
  ( cd "$LN_ROOT/lab-agent"
    umask 077
    unset MONITORING_OPERATOR_TOKEN LN_OPERATOR_TOKEN AI_API_KEY OPENAI_API_KEY PREVIEW_AUTH_USERNAME PREVIEW_AUTH_PASSWORD
    export LABNEXUS_AGENT_TOKEN="$LN_AGENT_TOKEN"
    export LABNEXUS_SERVER_URL="$LN_BACKEND_URL"
    export LABNEXUS_COMPUTER_CODE="$LN_DEVICE_CODE"
    if [ -n "$LN_CA_CERT" ]; then export LABNEXUS_CA_BUNDLE="$LN_CA_CERT"; else unset LABNEXUS_CA_BUNDLE; fi
    nohup "$LN_AGENT_PY" agent.py --config config.json >>"$(ln_logfile agent)" 2>&1 </dev/null &
    pid=$!
    if ! ln_save_pid agent "$pid"; then kill -TERM "$pid" 2>/dev/null || true; return 1; fi
  ) || return 1
  LN_AGENT_LOG_MANAGED=1
  LN_STARTED_AGENT=1
  LN_AGENT_HEARTBEAT_CUTOFF_US="$heartbeat_cutoff"
  ln_note "Starting the existing DEV-MAC-01 agent; log: $(ln_logfile agent)"
}

ln_device_heartbeat_state() {
  local response
  response="$(ln_device_directory 2>/dev/null)" || return 1
  printf '%s' "$response" | "$LN_BACKEND_PY" -c '
import json, sys
from datetime import datetime
for item in json.load(sys.stdin).get("items", []):
    if item.get("pc_code") == "DEV-MAC-01":
        value = item.get("last_seen_at")
        if not value:
            print("Offline|")
            raise SystemExit(0)
        try:
            seen = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if seen.tzinfo is None:
                raise ValueError("timestamp has no timezone")
            connection = item.get("connection_status", "unknown").capitalize()
            print(f"{connection}|{int(seen.timestamp()*1000000)}")
        except (TypeError, ValueError, OverflowError):
            raise SystemExit(3)
        raise SystemExit(0)
raise SystemExit(4)
' 2>/dev/null
}

ln_wait_agent_connection() {
  local started="$SECONDS" elapsed state status last_seen
  while :; do
    state="$(ln_device_heartbeat_state 2>/dev/null || true)"
    status="${state%%|*}"
    last_seen="${state#*|}"
    if [ "$status" = Online ] && {
      [ -z "$LN_AGENT_HEARTBEAT_CUTOFF_US" ] || {
        case "$last_seen" in ''|*[!0-9]*) false ;; *) [ "$last_seen" -gt "$LN_AGENT_HEARTBEAT_CUTOFF_US" ] ;; esac
      }
    }; then
      if [ -n "$LN_AGENT_HEARTBEAT_CUTOFF_US" ]; then
        ln_note "DEV-MAC-01 sent a fresh authenticated heartbeat after this agent start."
      else
        ln_note "DEV-MAC-01 authenticated heartbeat is Online."
      fi
      return 0
    fi
    elapsed=$((SECONDS - started))
    [ "$elapsed" -lt 30 ] || break
    sleep 1
  done
  if [ -n "$LN_AGENT_HEARTBEAT_CUTOFF_US" ]; then
    ln_note "No fresh authenticated DEV-MAC-01 heartbeat was observed within 30 seconds after agent start (latest state: ${status:-unavailable}). Check the agent log and existing token/configuration. No new credential or registration was created."
  else
    ln_note "DEV-MAC-01 is not currently Online (latest state: ${status:-unavailable}). Check its log and existing token/configuration. No new credential or registration was created."
  fi
  return 1
}

ln_open_log_terminals() {
  local backend_log frontend_log agent_log
  local -a applescript_args
  unset MONITORING_OPERATOR_TOKEN LABNEXUS_AGENT_TOKEN LN_OPERATOR_TOKEN LN_AGENT_TOKEN AI_API_KEY OPENAI_API_KEY PREVIEW_AUTH_USERNAME PREVIEW_AUTH_PASSWORD
  backend_log="$(ln_logfile backend)"; frontend_log="$(ln_logfile frontend)"; agent_log="$(ln_logfile agent)"
  if [ -n "${LABNEXUS_HEADLESS:-}" ]; then
    ln_note "Headless mode: separate service logs are in $LN_LOG_DIR."
    return 1
  fi
  applescript_args=(osascript -)
  if [ "$LN_BACKEND_LOG_MANAGED" -eq 1 ]; then applescript_args+=("LabNexus backend" "$backend_log"); fi
  if [ "$LN_FRONTEND_LOG_MANAGED" -eq 1 ]; then applescript_args+=("LabNexus frontend" "$frontend_log"); fi
  if [ "$LN_AGENT_LOG_MANAGED" -eq 1 ]; then applescript_args+=("LabNexus monitoring agent" "$agent_log"); fi
  if [ "${#applescript_args[@]}" -eq 1 ]; then
    ln_note "All services were already running outside this launcher; their existing Terminal sessions retain their logs."
    return 1
  fi
  if command -v osascript >/dev/null 2>&1 && "${applescript_args[@]}" <<'APPLESCRIPT'
on run argv
  tell application "Terminal"
    set automationFailed to false
    activate
    repeat with i from 1 to (count argv) by 2
      set serviceName to item i of argv
      set logPath to item (i + 1) of argv
      set alreadyOpen to false
      try
        set windowsSnapshot to name of every window
        repeat with windowNameRef in windowsSnapshot
          try
            if (contents of windowNameRef as text) contains serviceName then set alreadyOpen to true
          end try
        end repeat
      end try
      if not alreadyOpen then
        set shellCommand to "printf '\\033]0;%s\\007' " & quoted form of serviceName & "; tail -n 80 -F " & quoted form of logPath
        try
          do script shellCommand
        on error
          -- Log-window automation is optional; never affect the managed services.
          set automationFailed to true
          set alreadyOpen to true
        end try
      end if
    end repeat
    if automationFailed then error "Terminal log-window automation was unavailable."
  end tell
end run
APPLESCRIPT
  then
    ln_note "Managed Terminal log windows are open or already present for the backend, frontend and monitoring agent."
    return 0
  fi
  ln_note "Terminal automation unavailable. Services remain active; managed service logs are in $LN_LOG_DIR. Existing manually started services keep their original log windows."
  return 1
}

ln_rollback_partial_start() {
  local failed=0
  if [ "$LN_STARTED_AGENT" -eq 0 ] && [ "$LN_STARTED_FRONTEND" -eq 0 ] && [ "$LN_STARTED_BACKEND" -eq 0 ] && [ "$LN_STARTED_NETWORK_GUARD" -eq 0 ]; then
    return 0
  fi
  if [ "$LN_STARTED_AGENT" -eq 1 ]; then
    if ln_stop_one agent; then LN_STARTED_AGENT=0; else failed=1; fi
  fi
  if [ "$LN_STARTED_NETWORK_GUARD" -eq 1 ]; then
    if ln_stop_one network_guard; then LN_STARTED_NETWORK_GUARD=0; else failed=1; fi
  fi
  if [ "$LN_STARTED_FRONTEND" -eq 1 ]; then
    if ln_stop_one frontend; then LN_STARTED_FRONTEND=0; else failed=1; fi
  fi
  if [ "$LN_STARTED_BACKEND" -eq 1 ]; then
    if ln_stop_one backend; then LN_STARTED_BACKEND=0; else failed=1; fi
  fi
  if [ "$failed" -eq 0 ]; then
    ln_note "Partial startup was rolled back; previously running services were left untouched."
  else
    ln_error "Startup failed and at least one newly launched service could not be stopped safely. Run ./status-labnexus.sh and inspect its PID record/log before retrying."
  fi
  return "$failed"
}

ln_start_exit_cleanup() {
  local exit_status="${1:-$?}"
  if [ "$exit_status" -ne 0 ]; then ln_rollback_partial_start || true; fi
}

ln_start() {
  local arg result startup_started
  startup_started="$SECONDS"
  LN_STARTED_BACKEND=0; LN_STARTED_FRONTEND=0; LN_STARTED_AGENT=0; LN_STARTED_NETWORK_GUARD=0
  for arg in "$@"; do
    case "$arg" in
      --headless) LABNEXUS_HEADLESS=1 ;;
      -h|--help)
        echo "Usage: ./start-labnexus.sh [--headless]"
        echo "--headless skips Terminal windows and browser launch; logs stay in separate files."
        return 0
        ;;
      *) ln_error "Unknown option: $arg"; return 2 ;;
    esac
  done
  ln_note "Startup attempt BEGIN: launcher_pid=$$ headless=${LABNEXUS_HEADLESS:-false}"
  ln_startup_stage "backend readiness timeout validation" ln_validate_backend_ready_timeout || return $?
  ln_startup_stage "credential environment capture" ln_capture_secret_environment || return $?
  ln_startup_stage "private runtime and log path setup" ln_init_paths || return $?
  ln_startup_stage "approved network profile and TLS validation" ln_load_network_configuration refresh || return $?
  ln_startup_stage "Python, agent and frontend preflight checks" ln_check_dependencies || return $?
  ln_startup_stage "port ownership and duplicate-process checks" ln_preflight_ports || return $?
  ln_startup_stage "secure credential loading" ln_prepare_credentials || return $?
  ln_startup_stage "backend process creation and PID recording" ln_start_backend || { result=$?; ln_rollback_partial_start || true; return "$result"; }
  ln_startup_stage "approved network runtime guard" ln_start_network_guard || { result=$?; ln_rollback_partial_start || true; return "$result"; }
  ln_startup_stage "backend health readiness" ln_wait_backend || { result=$?; ln_rollback_partial_start || true; return "$result"; }
  ln_startup_stage "registered device lookup" ln_require_registered_device || { result=$?; ln_rollback_partial_start || true; return "$result"; }
  ln_startup_stage "frontend process creation" ln_start_frontend || { result=$?; ln_rollback_partial_start || true; return "$result"; }
  ln_startup_stage "frontend readiness" ln_wait_frontend || { result=$?; ln_rollback_partial_start || true; return "$result"; }
  ln_startup_stage "existing monitoring agent process creation" ln_start_agent || { result=$?; ln_rollback_partial_start || true; return "$result"; }
  ln_startup_stage "monitoring agent heartbeat verification" ln_wait_agent_connection || true
  ln_open_log_terminals || true
  if [ -z "${LABNEXUS_HEADLESS:-}" ]; then
    if open "$LN_FRONTEND_URL" >/dev/null 2>&1; then ln_note "Opened $LN_FRONTEND_URL in the default browser."; else ln_note "Open $LN_FRONTEND_URL manually; the frontend is ready."; fi
  fi
  ln_note "Startup attempt END: all LabNexus local services were started or safely reused; total-elapsed=$((SECONDS - startup_started))s"
}

ln_stop_one() {
  local service="$1" pidfile pid attempt result
  pidfile="$(ln_pidfile "$service")"
  [ -f "$pidfile" ] || { ln_note "$service: no process managed by this launcher."; return 0; }
  pid="$(cat "$pidfile" 2>/dev/null || true)"
  if ln_process_matches_service "$pid" "$service"; then
    :
  else
    result=$?
    if [ "$result" -eq 2 ]; then
      ln_error "$service PID $pid cannot be safely inspected; it was left running and its PID record was retained."
      return 1
    fi
    rm -f "$pidfile"
    ln_note "$service: stale or mismatched PID record removed; no process was signalled."
    return 0
  fi
  kill -TERM "$pid" 2>/dev/null || { ln_error "$service: could not gracefully stop verified managed PID $pid."; return 1; }
  for attempt in $(seq 1 20); do
    if ! ln_process_matches_service "$pid" "$service"; then
      rm -f "$pidfile"
      ln_note "$service stopped gracefully."
      return 0
    fi
    sleep 1
  done
  ln_error "$service PID $pid did not exit within 20 seconds. It was not force-killed; inspect $(ln_logfile "$service")."
  return 1
}

ln_stop() {
  unset MONITORING_OPERATOR_TOKEN LABNEXUS_AGENT_TOKEN LN_OPERATOR_TOKEN LN_AGENT_TOKEN AI_API_KEY OPENAI_API_KEY PREVIEW_AUTH_USERNAME PREVIEW_AUTH_PASSWORD
  ln_init_paths || return 1
  local failed=0
  ln_stop_one network_guard || failed=1
  ln_stop_one agent || failed=1
  ln_stop_one frontend || failed=1
  ln_stop_one backend || failed=1
  if [ "$failed" -eq 0 ]; then
    if [ -f "$LN_SESSION_APPROVAL_FILE" ] && ! lsof -nP -iTCP:8000 -sTCP:LISTEN >/dev/null 2>&1; then
      rm -f "$LN_SESSION_APPROVAL_FILE"
      ln_note "Temporary network approval expired with this LabNexus session."
    fi
    ln_note "Managed services are stopped. Database files and registrations were not touched."
  fi
  return "$failed"
}

ln_status_one() {
  local service="$1" port="${2:-}" pid managed pids result
  if [ -n "$port" ]; then
    pids="$(lsof -nP -tiTCP:"$port" -sTCP:LISTEN 2>/dev/null || true)"
    if [ -z "$pids" ]; then printf 'Stopped\n'; return 1; fi
    for pid in $pids; do
      if ln_process_matches_service "$pid" "$service"; then
        if ! ln_loopback_listener "$pid" "$port"; then
          printf 'Unknown (port %s is not confirmed loopback-only)\n' "$port"
          return 2
        fi
        if [ -f "$(ln_pidfile "$service")" ] && [ "$(cat "$(ln_pidfile "$service")" 2>/dev/null || true)" = "$pid" ]; then
          printf 'Running (managed, PID %s)\n' "$pid"
        else
          printf 'Running (already present, PID %s; not managed here)\n' "$pid"
        fi
        return 0
      fi
    done
    printf 'Unknown (port %s occupied by another/unverified process)\n' "$port"
    return 2
  fi
  if ln_find_existing_service "$service" "$port"; then
    pid="$LN_FOUND_PID"; managed="$LN_FOUND_MANAGED"
    if [ "$managed" -eq 1 ]; then printf 'Running (managed, PID %s)\n' "$pid"; else printf 'Running (already present, PID %s; not managed here)\n' "$pid"; fi
    return 0
  else
    result=$?
    if [ "$result" -eq 2 ]; then printf 'Unknown (process could not be safely inspected)\n'; return 2; fi
  fi
  printf 'Stopped\n'
  return 1
}

ln_status() {
  unset MONITORING_OPERATOR_TOKEN LABNEXUS_AGENT_TOKEN LN_OPERATOR_TOKEN LN_AGENT_TOKEN AI_API_KEY OPENAI_API_KEY PREVIEW_AUTH_USERNAME PREVIEW_AUTH_PASSWORD
  ln_init_paths || return 1
  ln_load_network_configuration || return 1
  local backend_healthy frontend_ready local_fallback detected_profile detected_interface detected_address detected_agent_host detected_dns_host detected_mdns detected_identity detected_approval_kind _detected_interface _detected_address _detected_ssid _detected_gateway _detected_gateway_mac _detected_bssid
  backend_healthy=0
  frontend_ready=0
  local_fallback=0
  detected_profile="$LN_NETWORK_PROFILE"; detected_interface="$LN_LAN_INTERFACE"; detected_address="$LN_LAN_ADDRESS"; detected_agent_host="$LN_LAN_SERVER_HOSTNAME"; detected_dns_host="$LN_LAN_LOCAL_HOSTNAME"; detected_mdns="$LN_MDNS_STATUS"; detected_approval_kind="$LN_LAN_APPROVAL_KIND"
  # Status is read-only: when no profile is active, still report the current
  # Wi-Fi identity/address without enabling a listener or approving a profile.
  if [ -z "$detected_interface" ] && [ -x "$LN_BACKEND_PY" ]; then
    detected_identity="$("$LN_BACKEND_PY" "$LN_ROOT/scripts/network_profiles.py" detect 2>/dev/null || true)"
    if [ -n "$detected_identity" ]; then
      IFS=$'\034' read -r _detected_interface _detected_address _detected_gateway _detected_gateway_mac _detected_ssid _detected_bssid detected_dns_host detected_mdns <<< "$detected_identity"
      detected_interface="$_detected_interface"
      detected_address="$_detected_address"
    fi
  fi
  curl --noproxy '*' ${LN_CURL_TLS_ARGS[@]+"${LN_CURL_TLS_ARGS[@]}"} --silent --show-error --fail --max-time 2 "$LN_BACKEND_URL/api/health" >/dev/null 2>&1 && backend_healthy=1 || true
  if [ "$backend_healthy" -eq 0 ] && [ "$LN_LAN_ENABLED" -eq 1 ]; then
    ln_set_local_only_network
    if curl --noproxy '*' --silent --show-error --fail --max-time 2 "$LN_BACKEND_URL/api/health" >/dev/null 2>&1; then
      backend_healthy=1
      local_fallback=1
      LN_LAN_FALLBACK_REASON="The configured secure LAN listener is not responding; the current backend is reachable only through loopback."
    else
      ln_load_network_configuration >/dev/null || true
    fi
  fi
  curl --noproxy '*' --silent --show-error --fail --max-time 2 "$LN_FRONTEND_URL" >/dev/null 2>&1 && frontend_ready=1 || true
  printf 'LabNexus local status\n'
  printf 'Detected network profile: %s\n' "${detected_profile:-none / not approved}"
  if [ "$detected_approval_kind" = "temporary" ]; then printf 'Approval: temporary session; expires at stop, connection change, or 12 hours\n'; fi
  printf 'Current interface and private IP: %s / %s\n' "${detected_interface:-unavailable}" "${detected_address:-unavailable}"
  if [ -n "$detected_agent_host" ] && [ "$detected_agent_host" = "$detected_address" ]; then
    printf 'Stable server identity: Bonjour hostname not selected (manual IP fallback)\n'
    printf 'Agent endpoint: https://%s:8000 (DHCP-sensitive)\n' "$detected_agent_host"
  elif [ -n "$detected_agent_host" ]; then
    printf 'Stable server identity: %s\n' "$detected_agent_host"
    printf 'Agent endpoint: https://%s:8000\n' "$detected_agent_host"
  elif [ -n "$detected_dns_host" ]; then
    printf 'Stable server identity: %s (not active in local-only mode)\n' "$detected_dns_host"
    printf 'Agent endpoint: inactive\n'
  else
    printf 'Stable server identity: unavailable while local-only\n'
    printf 'Agent endpoint: inactive\n'
  fi
  if [ "$detected_mdns" = "available" ]; then printf 'Discovery: Bonjour/mDNS hostname resolved to this Mac\n'
  elif [ "$detected_mdns" = "unavailable" ] && [ "$detected_agent_host" = "$detected_address" ]; then printf 'Discovery: Bonjour/mDNS unavailable; explicit manual IP endpoint selected\n'
  elif [ -n "$detected_dns_host" ]; then printf 'Discovery: Bonjour/mDNS unavailable; no secure LAN listener is active\n'
  else printf 'Discovery: not active\n'; fi
  if [ "$LN_LAN_ENABLED" -eq 1 ]; then printf 'TLS status: CA chain, stable hostname and current address verified\n'; else printf 'TLS status: LAN TLS not active\n'; fi
  if [ -n "$LN_LAN_FALLBACK_REASON" ]; then printf 'LAN fallback reason: %s\n' "$LN_LAN_FALLBACK_REASON"; fi
  if [ "$local_fallback" -eq 1 ]; then
    printf 'Network mode: local-only fallback; saved LAN settings retained; remote agents disabled\n'
  elif [ "$LN_LAN_ENABLED" -eq 1 ] && [ "$backend_healthy" -eq 1 ]; then
    printf 'Network mode: secure LAN agent listener on %s\n' "$LN_LAN_ADDRESS"
  elif [ "$LN_LAN_ENABLED" -eq 1 ]; then
    printf 'Network mode: approved LAN profile is ready, but the listener health check is unavailable at %s\n' "$LN_LAN_ADDRESS"
  else
    printf 'Network mode: local-only\n'
  fi
  printf 'Backend (%s:8000): ' "$LN_BACKEND_BIND"
  if [ "$backend_healthy" -eq 1 ]; then printf 'Running (health endpoint responds)\n'; else ln_status_one backend 8000 || true; fi
  if [ "$backend_healthy" -eq 1 ]; then printf 'Backend health: healthy\n'; else printf 'Backend health: unavailable\n'; fi
  printf 'Frontend: '
  if [ "$frontend_ready" -eq 1 ]; then printf 'Running (page responds)\n'; else ln_status_one frontend 5173 || true; fi
  printf 'Frontend URL: %s\n' "$LN_FRONTEND_URL"
  printf 'Monitoring agent: '
  ln_status_one agent "" || true
  local device_status
  device_status="$(ln_device_connection_status 2>/dev/null)" || device_status="Unavailable (backend or local directory unavailable)"
  printf 'Registered monitoring device %s: %s\n' "$LN_DEVICE_CODE" "$device_status"
  printf 'Service logs: %s\n' "$LN_LOG_DIR"
}
