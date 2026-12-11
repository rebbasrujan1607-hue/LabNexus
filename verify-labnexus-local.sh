#!/bin/bash
# One-command, three-cycle local release check. Uses the existing database and credentials.
set -u
set +x 2>/dev/null || true
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
. "$ROOT/scripts/labnexus-local.sh"

say() { printf 'LabNexus verification: [%s] %s\n' "$(ln_timestamp)" "$*"; }
fail() { say "FAIL: $*" >&2; exit 1; }

for command_name in ps lsof curl; do
  command -v "$command_name" >/dev/null 2>&1 || fail "required command '$command_name' is missing; no services were changed."
done
ps -p "$$" -o pid= >/dev/null 2>&1 || fail "process inspection is unavailable here; run this command from macOS Terminal. No services were changed."

ln_init_paths || fail "could not initialize the private runtime paths."
ln_load_network_configuration >/dev/null || fail "could not read the current network configuration."
say "Will exercise three complete start/health/agent/stop cycles using backend URL $LN_BACKEND_URL."
say "LAN configuration is not changed. The existing database and credentials are reused; the running agent may append normal diagnostic observations."

temporary="$(mktemp -d "${TMPDIR:-/tmp}/labnexus-local-verification.XXXXXX")" || fail "could not create private temporary files."
chmod 700 "$temporary" 2>/dev/null || fail "could not secure temporary files."
active=0
cleanup() {
  if [ "$active" -eq 1 ]; then
    say "Stopping only services managed by the in-progress verification cycle."
    "$ROOT/stop-labnexus.sh" >/dev/null 2>&1 || true
  fi
  rm -rf "$temporary"
}
trap cleanup EXIT

stop_managed() {
  "$ROOT/stop-labnexus.sh" || return 1
}

assert_ports_clear() {
  local port listeners
  for port in 8000 5173; do
    listeners="$(lsof -nP -iTCP:"$port" -sTCP:LISTEN 2>/dev/null || true)"
    [ -z "$listeners" ] || { say "Port $port still has a listener after shutdown; leaving it untouched."; return 1; }
  done
}

assert_agent_stopped() {
  if ln_find_existing_service agent ""; then
    say "Monitoring agent PID $LN_FOUND_PID remains after shutdown; leaving it untouched."
    return 1
  else
    local result=$?
    [ "$result" -eq 1 ] || { say "Could not confirm the monitoring agent has stopped."; return 1; }
  fi
}

assert_service_listener() {
  local service="$1" port="$2" pid found=0
  local listeners
  listeners="$(lsof -nP -tiTCP:"$port" -sTCP:LISTEN 2>/dev/null || true)"
  [ -n "$listeners" ] || { say "$service has no TCP listener on port $port."; return 1; }
  for pid in $listeners; do
    if ln_process_matches_service "$pid" "$service" && ln_loopback_listener "$pid" "$port"; then found=1; fi
  done
  [ "$found" -eq 1 ] || { say "Port $port is not owned by the expected local LabNexus $service process."; return 1; }
}

assert_http_200() {
  local label="$1" url="$2" output_file="$3" code
  if [ "$label" = "backend" ]; then
    code="$(curl --noproxy '*' ${LN_CURL_TLS_ARGS[@]+"${LN_CURL_TLS_ARGS[@]}"} --silent --show-error --output "$output_file" --write-out '%{http_code}' --max-time 3 "$url" 2>&1)" || { say "$label health request failed: $code"; return 1; }
  else
    code="$(curl --noproxy '*' --silent --show-error --output "$output_file" --write-out '%{http_code}' --max-time 3 "$url" 2>&1)" || { say "$label health request failed: $code"; return 1; }
  fi
  [ "$code" = 200 ] || { say "$label returned HTTP $code, expected 200."; return 1; }
  "$LN_BACKEND_PY" - "$output_file" <<'PY'
import json, sys
from pathlib import Path
data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
if data.get("status") != "healthy" or data.get("database") != "connected":
    raise SystemExit(1)
PY
}

assert_devices_preserved_and_online() {
  local devices_file="$temporary/devices.json" status
  curl --noproxy '*' ${LN_CURL_TLS_ARGS[@]+"${LN_CURL_TLS_ARGS[@]}"} --silent --show-error --fail --max-time 4 --output "$devices_file" "$LN_BACKEND_URL/api/monitoring/devices" || return 1
  "$LN_BACKEND_PY" - "$devices_file" <<'PY'
import json, sys
items = json.load(open(sys.argv[1], encoding="utf-8")).get("items", [])
by_code = {item.get("pc_code"): item for item in items}
if "DEV-MAC-01" not in by_code or "SAT-MAC-02" not in by_code:
    raise SystemExit("existing DEV-MAC-01 or SAT-MAC-02 registration is missing")
if by_code["DEV-MAC-01"].get("connection_status") != "online":
    raise SystemExit("DEV-MAC-01 has not reported an Online heartbeat")
PY
  status="$(ln_device_connection_status 2>/dev/null)" || return 1
  [ "$status" = Online ]
}

# Stop only previously managed services first. If an unmanaged process still
# occupies either fixed port, fail safely instead of terminating it.
stop_managed || fail "could not stop a previously managed LabNexus instance safely."
active=0
assert_ports_clear || fail "a fixed port is occupied by a process not stopped by LabNexus; it was left untouched."
assert_agent_stopped || fail "a monitoring agent is still running or could not be inspected; it was left untouched."

cycle=1
while [ "$cycle" -le 3 ]; do
  say "Cycle $cycle/3: starting LabNexus."
  active=1
  "$ROOT/start-labnexus.sh" --headless || fail "startup failed in cycle $cycle; launcher diagnostics and rollback output above are authoritative."

  ln_init_paths || fail "could not resolve runtime paths after startup."
  ln_load_network_configuration >/dev/null || fail "could not resolve backend URL after startup."
  assert_service_listener backend 8000 || fail "backend listener check failed in cycle $cycle."
  assert_http_200 "backend" "$LN_BACKEND_URL/api/health" "$temporary/backend-health.json" || fail "backend health failed in cycle $cycle."
  assert_service_listener frontend 5173 || fail "frontend listener check failed in cycle $cycle."
  assert_http_200 "frontend proxy" "$LN_FRONTEND_URL/api/health" "$temporary/frontend-health.json" || fail "Vite-to-FastAPI health proxy failed in cycle $cycle."
  assert_devices_preserved_and_online || fail "existing device registration or DEV-MAC-01 heartbeat check failed in cycle $cycle."
  say "Cycle $cycle/3: backend, frontend proxy, DEV-MAC-01 Online and both device registrations verified."

  say "Cycle $cycle/3: stopping LabNexus."
  stop_managed || fail "graceful shutdown failed in cycle $cycle."
  active=0
  assert_ports_clear || fail "a LabNexus port remains open after cycle $cycle shutdown."
  assert_agent_stopped || fail "a monitoring agent remains after cycle $cycle shutdown."
  cycle=$((cycle + 1))
done

say "PASS: three consecutive start, health, device-heartbeat and graceful-stop cycles completed."
