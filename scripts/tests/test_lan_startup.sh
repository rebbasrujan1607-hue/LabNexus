#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)"
. "$ROOT/scripts/labnexus-local.sh"
TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/labnexus-lan-startup.XXXXXX")"
trap 'rm -rf "$TMP_ROOT"' EXIT

fail() { printf 'FAIL: %s\n' "$*" >&2; exit 1; }
pass() { printf 'PASS: %s\n' "$*"; }
capture_args() { printf 'COUNT=%s\n' "$#"; for arg in "$@"; do printf '<%s>\n' "$arg"; done; }

LN_STATE_DIR="$TMP_ROOT/state"
mkdir -p "$LN_STATE_DIR/tls"
chmod 700 "$LN_STATE_DIR" "$LN_STATE_DIR/tls"
NETWORK_FILE="$LN_STATE_DIR/network.json"
TEST_INTERFACE_AVAILABLE=1
TEST_CURRENT_ADDRESS="192.168.56.10"
TEST_HOSTNAME="lab-mac.local"
TEST_MDNS_STATUS="available"
TEST_ENDPOINT_HOST="$TEST_HOSTNAME"
ln_current_lan_interface() {
  [ "$TEST_INTERFACE_AVAILABLE" -eq 1 ] || return 1
  local saved_name saved_gateway saved_host saved_dns
  saved_name="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["profiles"][0]["ssid"])' "$1")"
  saved_gateway="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["profiles"][0]["gateway_mac"])' "$1")"
  saved_host="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["profiles"][0]["server_host"])' "$1")"
  saved_dns="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["profiles"][0]["server_hostname"])' "$1")"
  [ "$saved_name" = 'Hostel Wi-Fi' ] && [ "$saved_gateway" = 'aa:bb:cc:dd:ee:10' ] && [ "$saved_dns" = "$TEST_HOSTNAME" ] || return 1
  [ "$saved_host" = "$TEST_HOSTNAME" ] && [ "$TEST_MDNS_STATUS" = available ] || [ "$saved_host" = "$TEST_CURRENT_ADDRESS" ] || return 1
  printf 'Hostel Wi-Fi\034en0\034%s\034192.168.56.1\034aa:bb:cc:dd:ee:10\034Hostel Wi-Fi\034%s\034%s\034%s\n' "$TEST_CURRENT_ADDRESS" "$saved_host" "$TEST_HOSTNAME" "$TEST_MDNS_STATUS"
}

make_ca() {
  openssl req -x509 -newkey rsa:2048 -nodes -keyout "$LN_STATE_DIR/tls/ca.key" -out "$LN_STATE_DIR/tls/ca.crt" -days 3 -subj '/CN=LabNexus isolated test CA' -addext 'basicConstraints=critical,CA:TRUE' >/dev/null 2>&1
  chmod 600 "$LN_STATE_DIR/tls/ca.key"
}
make_server_certificate() {
  local san_address="$1"
  openssl req -new -newkey rsa:2048 -nodes -keyout "$LN_STATE_DIR/tls/server.key" -out "$TMP_ROOT/server.csr" -subj "/CN=$san_address" >/dev/null 2>&1
  cat > "$TMP_ROOT/server.ext" <<EOF
subjectAltName=DNS:$TEST_HOSTNAME,IP:$san_address
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
EOF
  openssl x509 -req -in "$TMP_ROOT/server.csr" -CA "$LN_STATE_DIR/tls/ca.crt" -CAkey "$LN_STATE_DIR/tls/ca.key" -CAcreateserial -out "$LN_STATE_DIR/tls/server.crt" -days 2 -sha256 -extfile "$TMP_ROOT/server.ext" >/dev/null 2>&1
  chmod 600 "$LN_STATE_DIR/tls/server.key"
}
write_network_config() {
  printf '{"schema_version":2,"enabled":true,"profiles":[{"name":"Hostel Wi-Fi","ssid":"Hostel Wi-Fi","gateway_mac":"aa:bb:cc:dd:ee:10","server_hostname":"%s","server_host":"%s"}]}\n' "$TEST_HOSTNAME" "$TEST_ENDPOINT_HOST" > "$NETWORK_FILE"
  chmod 600 "$NETWORK_FILE"
}

# No saved LAN configuration means deterministic local-only mode, independent of Wi-Fi.
ln_load_network_configuration >/dev/null
[ "$LN_LAN_ENABLED" -eq 0 ] && [ "$LN_BACKEND_URL" = 'http://127.0.0.1:8000' ] || fail "missing LAN config did not select local-only mode"
empty_tls="$(capture_args ${LN_TLS_ARGS[@]+"${LN_TLS_ARGS[@]}"})"
empty_curl="$(capture_args ${LN_CURL_TLS_ARGS[@]+"${LN_CURL_TLS_ARGS[@]}"})"
[ "$empty_tls" = 'COUNT=0' ] && [ "$empty_curl" = 'COUNT=0' ] || fail "local-only mode retained TLS options"
pass "local-only mode requires no network or TLS configuration"

# A trusted CA and matching DNS/IP SANs enable LAN mode.
make_ca
make_server_certificate "$TEST_CURRENT_ADDRESS"
write_network_config "$TEST_CURRENT_ADDRESS"
ln_load_network_configuration >/dev/null
[ "$LN_LAN_ENABLED" -eq 1 ] && [ "$LN_BACKEND_URL" = "https://$TEST_CURRENT_ADDRESS:8000" ] && [ "$LN_LAN_SERVER_HOSTNAME" = "$TEST_HOSTNAME" ] || fail "valid LAN TLS configuration was not accepted"
lan_tls="$(capture_args ${LN_TLS_ARGS[@]+"${LN_TLS_ARGS[@]}"})"
lan_curl="$(capture_args ${LN_CURL_TLS_ARGS[@]+"${LN_CURL_TLS_ARGS[@]}"})"
case "$lan_tls" in *"<--ssl-certfile>"*"<--ssl-keyfile>"*) ;; *) fail "Uvicorn TLS arguments were not configured" ;; esac
case "$lan_curl" in *"<--cacert>"*) ;; *) fail "curl CA verification was not configured" ;; esac
pass "valid LAN certificate and CA enable verified TLS options"

# Disconnected/unknown networks fail closed. DHCP address changes renew only
# the leaf under the same CA, while agents retain their stable DNS identity.
TEST_INTERFACE_AVAILABLE=0
ln_load_network_configuration >/dev/null
[ "$LN_LAN_ENABLED" -eq 0 ] && [ "$LN_BACKEND_URL" = 'http://127.0.0.1:8000' ] && [ -f "$NETWORK_FILE" ] || fail "disconnected interface did not fall back while preserving config"
TEST_INTERFACE_AVAILABLE=1
TEST_CURRENT_ADDRESS="192.168.56.11"
ln_load_network_configuration refresh >/dev/null
[ "$LN_LAN_ENABLED" -eq 1 ] && [ "$LN_LAN_ADDRESS" = "$TEST_CURRENT_ADDRESS" ] && [ "$LN_LAN_SERVER_HOSTNAME" = "$TEST_HOSTNAME" ] || fail "DHCP address change did not renew the verified TLS leaf while retaining hostname identity"
openssl verify -CAfile "$LN_STATE_DIR/tls/ca.crt" -verify_ip "$TEST_CURRENT_ADDRESS" "$LN_STATE_DIR/tls/server.crt" >/dev/null 2>&1 || fail "renewed TLS leaf lacks the current DHCP address SAN"
TEST_CURRENT_ADDRESS="192.168.56.10"
make_server_certificate "192.168.56.11"
ln_load_network_configuration >/dev/null
[ "$LN_LAN_ENABLED" -eq 0 ] && [ -f "$NETWORK_FILE" ] || fail "stale IP SAN was accepted without startup certificate refresh"
pass "unknown/disconnected networks fall back; DHCP changes retain hostname and refresh the leaf under the existing CA"

# A wrong CA trust anchor and a key mismatch are detected before server launch.
openssl req -x509 -newkey rsa:2048 -nodes -keyout "$TMP_ROOT/other-ca.key" -out "$TMP_ROOT/other-ca.crt" -days 2 -subj '/CN=Different test CA' >/dev/null 2>&1
cp "$LN_STATE_DIR/tls/ca.crt" "$TMP_ROOT/valid-ca.crt"
make_server_certificate "$TEST_CURRENT_ADDRESS"
cp "$TMP_ROOT/other-ca.crt" "$LN_STATE_DIR/tls/ca.crt"
ln_load_network_configuration >/dev/null
[ "$LN_LAN_ENABLED" -eq 0 ] || fail "untrusted certificate was accepted"
cp "$TMP_ROOT/valid-ca.crt" "$LN_STATE_DIR/tls/ca.crt"
make_server_certificate "$TEST_CURRENT_ADDRESS"
openssl genrsa -out "$TMP_ROOT/unmatched.key" 2048 >/dev/null 2>&1
cp "$TMP_ROOT/unmatched.key" "$LN_STATE_DIR/tls/server.key"
chmod 600 "$LN_STATE_DIR/tls/server.key"
ln_load_network_configuration >/dev/null
[ "$LN_LAN_ENABLED" -eq 0 ] || fail "certificate/private-key mismatch was accepted"
pass "untrusted CA and mismatched private key are rejected before launch"

# Probe diagnostics include status/TLS metadata, never the response body.
curl() { printf 'curl: (60) certificate verify failed\nHTTP_STATUS=000; TLS_VERIFY=1'; return 60; }
if ln_backend_health_probe; then fail "TLS-failed health probe was reported healthy"; fi
[ "$LN_HEALTH_HTTP_STATUS" = "000" ] && [ "$LN_HEALTH_TLS_VERIFY" = "1" ] && [[ "$LN_HEALTH_PROBE_DETAIL" == *'curl exit 60:'* ]] || fail "TLS failure details were not captured"
curl() { printf 'curl: (22) HTTP response\nHTTP_STATUS=403; TLS_VERIFY=0'; return 22; }
if ln_backend_health_probe; then fail "HTTP 403 health probe was reported healthy"; fi
[ "$LN_HEALTH_HTTP_STATUS" = "403" ] && [ "$LN_HEALTH_TLS_VERIFY" = "0" ] || fail "HTTP response metadata was not captured"
pass "health failures retain curl error, HTTP status, and TLS verification result"

rollback_service=""
ln_stop_one() { rollback_service="$1"; return 0; }
ln_start_backend() { LN_STARTED_BACKEND=1; LN_BACKEND_LOG_MANAGED=1; return 0; }
ln_wait_backend_round() {
  if [ "$LN_LAN_ENABLED" -eq 1 ]; then
    LN_HEALTH_HTTP_STATUS="403"; LN_HEALTH_TLS_VERIFY="0"; LN_HEALTH_PROBE_DETAIL='curl exit 22: HTTP_STATUS=403; TLS_VERIFY=0'; return 1
  fi
  LN_HEALTH_HTTP_STATUS="200"; LN_HEALTH_TLS_VERIFY="0"; LN_HEALTH_PROBE_DETAIL='HTTP 200; TLS verify result 0'; return 0
}
LN_LAN_ENABLED=1
LN_BACKEND_URL='https://192.168.56.10:8000'
LN_STARTED_BACKEND=1
ln_wait_backend >/dev/null
[ "$LN_LAN_ENABLED" -eq 0 ] && [ "$LN_BACKEND_URL" = 'http://127.0.0.1:8000' ] && [ "$rollback_service" = backend ] && [ "$LN_STARTED_BACKEND" -eq 1 ] || fail "LAN probe failure did not safely restart the backend locally"
rollback_service=""
ln_wait_backend_round() { LN_HEALTH_HTTP_STATUS="503"; LN_HEALTH_TLS_VERIFY="0"; LN_HEALTH_PROBE_DETAIL='curl exit 22: HTTP_STATUS=503; TLS_VERIFY=0'; return 1; }
LN_LAN_ENABLED=1
LN_STARTED_BACKEND=0
LN_BACKEND_URL='https://192.168.56.10:8000'
if ln_wait_backend >/dev/null 2>&1; then fail "database/application health error was hidden by LAN fallback"; fi
[ "$LN_LAN_ENABLED" -eq 1 ] && [ -z "$rollback_service" ] || fail "HTTP 503 should fail explicitly without changing network mode"
pass "LAN transport/access errors fall back locally; database HTTP 503 remains visible"

# A local-only fallback backend remains a valid LabNexus listener even while
# saved LAN mode is still configured. This allows repeated start/status calls
# without treating the owned loopback listener as an unrelated port conflict.
LN_LAN_ENABLED=1
LN_BACKEND_BIND="$TEST_CURRENT_ADDRESS"
mock_lsof_address="127.0.0.1:8000"
lsof() {
  case " $* " in
    *" -Fn "*) printf 'n%s\n' "$mock_lsof_address" ;;
    *" -tiTCP:8000 "*) printf '4242\n' ;;
    *) return 1 ;;
  esac
}
ln_process_matches_service() { [ "$1" = "4242" ] && [ "$2" = backend ]; }
ln_loopback_listener 4242 8000 || fail "loopback backend was rejected while LAN settings remain saved"
mock_lsof_address="$TEST_CURRENT_ADDRESS:8000"
ln_loopback_listener 4242 8000 || fail "configured secure LAN backend was rejected"
mock_lsof_address="203.0.113.9:8000"
if ln_loopback_listener 4242 8000; then fail "unrelated public listener was accepted"; fi
pass "repeat-start listener checks accept owned loopback or configured LAN only"

# SSID-redacted macOS networks can use an explicitly approved, private
# temporary lease only. Shell startup validates its exact connection tuple and
# refuses to arm a guard around an unmanaged backend process.
SESSION_FILE="$LN_STATE_DIR/session-network.json"
printf '{"schema_version":1,"approval_type":"temporary"}\n' > "$SESSION_FILE"
chmod 600 "$SESSION_FILE"
LN_SESSION_APPROVAL_FILE="$SESSION_FILE"
ln_current_lan_interface() { return 1; }
ln_current_temporary_network() {
  printf 'Temporary Hostel Session\034en0\034%s\034192.168.56.1\034aa:bb:cc:dd:ee:10\034\034%s\034%s\034available\n' \
    "$TEST_CURRENT_ADDRESS" "$TEST_HOSTNAME" "$TEST_HOSTNAME"
}
TEST_CURRENT_ADDRESS="192.168.56.10"
make_server_certificate "$TEST_CURRENT_ADDRESS"
ln_load_network_configuration refresh >/dev/null
[ "$LN_LAN_ENABLED" -eq 1 ] && [ "$LN_LAN_APPROVAL_KIND" = temporary ] && [ "$LN_LAN_ADDRESS" = "$TEST_CURRENT_ADDRESS" ] || fail "explicit temporary approval did not enable the verified current connection"
LN_STARTED_BACKEND=0; LN_BACKEND_LOG_MANAGED=0
if ln_start_network_guard >/dev/null 2>&1; then fail "temporary approval guard accepted an unmanaged backend"; fi
pass "temporary operator approval is accepted only for its current connection and managed backend"

# The status command must recognize a healthy loopback backend when the LAN
# health URL fails, without deleting the saved LAN configuration.
status_calls=0
ln_init_paths() { LN_FRONTEND_URL='http://127.0.0.1:5173'; LN_STATE_DIR="$TMP_ROOT/state"; LN_LOG_DIR="$TMP_ROOT/logs"; return 0; }
ln_load_network_configuration() {
  ln_set_local_only_network
  LN_LAN_ENABLED=1; LN_LAN_ADDRESS="$TEST_CURRENT_ADDRESS"; LN_LAN_INTERFACE=en0
  LN_BACKEND_BIND="$TEST_CURRENT_ADDRESS"; LN_BACKEND_URL="https://$TEST_CURRENT_ADDRESS:8000"
  LN_CURL_TLS_ARGS=(--cacert "$LN_STATE_DIR/tls/ca.crt")
  LN_TLS_ARGS=(--ssl-certfile "$LN_STATE_DIR/tls/server.crt" --ssl-keyfile "$LN_STATE_DIR/tls/server.key")
  LN_DEVICE_CODE=DEV-MAC-01
  return 0
}
curl() {
  status_calls=$((status_calls + 1))
  case "$*" in
    *"https://$TEST_CURRENT_ADDRESS:8000/api/health"*) return 22 ;;
    *"http://127.0.0.1:8000/api/health"*) return 0 ;;
    *"http://127.0.0.1:5173"*) return 0 ;;
    *) return 22 ;;
  esac
}
ln_status_one() { printf 'Stopped\n'; return 1; }
ln_device_connection_status() { printf 'Offline\n'; }
status_output="$(ln_status)" || fail "status command failed for a healthy local fallback backend"
case "$status_output" in
  *'Network mode: local-only fallback; saved LAN settings retained; remote agents disabled'*'Backend (127.0.0.1:8000): Running (health endpoint responds)'*) ;;
  *) fail "status did not report the active local fallback accurately: $status_output" ;;
esac
[ -f "$NETWORK_FILE" ] || fail "status removed saved LAN configuration"
pass "status reports healthy local fallback and preserves LAN configuration"

printf 'All LAN startup checks passed.\n'
