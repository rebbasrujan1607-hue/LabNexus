#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)"
. "$ROOT/scripts/labnexus-local.sh"
TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/labnexus-readiness.XXXXXX")"
server_pid=""
cleanup() {
  if [ -n "$server_pid" ] && kill -0 "$server_pid" 2>/dev/null; then kill "$server_pid" 2>/dev/null || true; wait "$server_pid" 2>/dev/null || true; fi
  rm -rf "$TMP_ROOT"
}
trap cleanup EXIT

fail() { printf 'FAIL: %s\n' "$*" >&2; exit 1; }
pass() { printf 'PASS: %s\n' "$*"; }

LN_STATE_DIR="$TMP_ROOT/state"
LN_LOG_DIR="$TMP_ROOT/logs"
mkdir -p "$LN_STATE_DIR" "$LN_LOG_DIR"
LN_BACKEND_PID=""
LN_BACKEND_URL="http://127.0.0.1:8000"
LN_LAN_ENABLED=0
LN_CURL_TLS_ARGS=()
ln_process_matches_service() { [ "$2" = backend ] && kill -0 "$1" 2>/dev/null; }

# Backend preflight must not import FastAPI/SQLAlchemy/Uvicorn a second time.
# The real backend process is the authoritative dependency check.
PRECHECK_ROOT="$TMP_ROOT/precheck"
mkdir -p "$PRECHECK_ROOT/.venv" "$PRECHECK_ROOT/backend/app"
: > "$PRECHECK_ROOT/.venv/pyvenv.cfg"
: > "$PRECHECK_ROOT/backend/app/main.py"
cat > "$PRECHECK_ROOT/python" <<EOF
#!/bin/sh
touch "$TMP_ROOT/python-was-executed"
exit 97
EOF
chmod +x "$PRECHECK_ROOT/python"
saved_root="$LN_ROOT"
saved_python="$LN_BACKEND_PY"
LN_ROOT="$PRECHECK_ROOT"
LN_BACKEND_PY="$PRECHECK_ROOT/python"
ln_check_backend_environment || fail "lightweight backend preflight rejected a valid interpreter and entry point"
[ ! -e "$TMP_ROOT/python-was-executed" ] || fail "backend preflight executed Python imports redundantly"
LN_ROOT="$saved_root"
LN_BACKEND_PY="$saved_python"
pass "backend preflight checks files only and leaves imports to the real Uvicorn process"

# Simulate a machine with proxy variables that could capture loopback requests.
# This test ensures the real health probe passes curl's explicit bypass flags,
# then proves a transient connection refusal is retried until HTTP 200 arrives.
export HTTP_PROXY=http://127.0.0.1:9 HTTPS_PROXY=http://127.0.0.1:9 ALL_PROXY=http://127.0.0.1:9
export http_proxy="$HTTP_PROXY" https_proxy="$HTTPS_PROXY" all_proxy="$ALL_PROXY"
export NO_PROXY= no_proxy=
server_pid=""
sleep 10 &
server_pid=$!
LN_BACKEND_PID="$server_pid"
curl_attempts_file="$TMP_ROOT/curl-attempts"
printf '0\n' > "$curl_attempts_file"
curl() {
  case "$*" in *"--noproxy"*"*"*) ;; *) fail "health probe omitted curl proxy bypass" ;; esac
  curl_attempts="$(cat "$curl_attempts_file")"
  curl_attempts=$((curl_attempts + 1))
  printf '%s\n' "$curl_attempts" > "$curl_attempts_file"
  if [ "$curl_attempts" -eq 1 ]; then
    printf 'curl: (7) Failed to connect to 127.0.0.1 port 8000\nHTTP_STATUS=000; TLS_VERIFY=0\n'
    return 7
  fi
  printf 'HTTP_STATUS=200; TLS_VERIFY=0\n'
  return 0
}
started="$SECONDS"
if ! ln_wait_backend_round 8; then fail "delayed readiness simulation did not become healthy: $LN_HEALTH_PROBE_DETAIL"; fi
elapsed=$((SECONDS - started))
curl_attempts="$(cat "$curl_attempts_file")"
[ "$curl_attempts" -ge 2 ] && [ "$elapsed" -ge 1 ] || fail "health check did not wait and retry (attempts=$curl_attempts elapsed=$elapsed)"
[ "$LN_HEALTH_HTTP_STATUS" = 200 ] || fail "readiness returned unexpected HTTP status $LN_HEALTH_HTTP_STATUS"
pass "initial curl connection refusal is retried; delayed HTTP 200 succeeds with proxy bypass"

# Verified TLS LAN startup must use the full readiness window: simulate nine
# seconds of connection refusal before the listener becomes healthy.
LN_LAN_ENABLED=1
LN_CURL_TLS_ARGS=(--cacert "$TMP_ROOT/lan-ca.pem")
LN_BACKEND_PID=""
sleep 30 &
server_pid=$!
LN_BACKEND_PID="$server_pid"
lan_attempts_file="$TMP_ROOT/lan-curl-attempts"
printf '0\n' > "$lan_attempts_file"
curl() {
  case "$*" in *"--cacert $TMP_ROOT/lan-ca.pem"*) ;; *) fail "LAN readiness probe omitted the configured CA verification" ;; esac
  lan_attempts="$(cat "$lan_attempts_file")"
  lan_attempts=$((lan_attempts + 1))
  printf '%s\n' "$lan_attempts" > "$lan_attempts_file"
  if [ "$lan_attempts" -lt 10 ]; then
    printf 'curl: (7) Failed to connect to 192.168.0.16 port 8000\nHTTP_STATUS=000; TLS_VERIFY=0\n'
    return 7
  fi
  printf 'HTTP_STATUS=200; TLS_VERIFY=0\n'
  return 0
}
sleep() { SECONDS=$((SECONDS + ${1:-1})); }
started="$SECONDS"
if ! ln_wait_backend_round 180; then fail "LAN backend readiness fell back before delayed HTTP 200: $LN_HEALTH_PROBE_DETAIL"; fi
elapsed=$((SECONDS - started))
lan_attempts="$(cat "$lan_attempts_file")"
[ "$lan_attempts" -eq 10 ] && [ "$elapsed" -ge 9 ] || fail "LAN readiness did not wait through transient startup (attempts=$lan_attempts elapsed=$elapsed)"
[ "$LN_HEALTH_HTTP_STATUS" = 200 ] || fail "LAN readiness returned unexpected HTTP status $LN_HEALTH_HTTP_STATUS"
unset -f sleep
kill "$server_pid" 2>/dev/null || true
wait "$server_pid" 2>/dev/null || true
server_pid=""
LN_LAN_ENABLED=0
LN_CURL_TLS_ARGS=()
pass "verified-TLS LAN readiness retries connection refusal beyond eight seconds"

# Explicit certificate verification failures remain an immediate failure.
LN_LAN_ENABLED=1
sleep 10 &
server_pid=$!
LN_BACKEND_PID="$server_pid"
curl() { printf 'curl: (60) SSL certificate problem\nHTTP_STATUS=000; TLS_VERIFY=20\n'; return 60; }
if ln_wait_backend_round 180; then fail "a TLS certificate verification failure was accepted"; else result=$?; fi
[ "$result" -eq 1 ] || fail "TLS failure was not classified as an immediate configuration failure"
kill "$server_pid" 2>/dev/null || true
wait "$server_pid" 2>/dev/null || true
server_pid=""
LN_LAN_ENABLED=0
LN_CURL_TLS_ARGS=()
pass "LAN TLS verification failures remain fail-closed"

# A remote/security denial is not treated as a transient listener startup.
LN_LAN_ENABLED=1
saved_backend_process_state="$(declare -f ln_backend_process_state)"
ln_backend_process_state() { LN_BACKEND_PROCESS_DETAIL="Backend PID 123 remains running."; return 0; }
curl() { printf 'HTTP_STATUS=403; TLS_VERIFY=0\n'; return 22; }
if ln_wait_backend_round 180; then fail "an HTTP 403 security denial was accepted"; else result=$?; fi
[ "$result" -eq 1 ] || fail "HTTP 403 was not classified as a terminal LAN denial (result=$result status=$LN_HEALTH_HTTP_STATUS detail=$LN_BACKEND_PROCESS_DETAIL)"
eval "$saved_backend_process_state"
pass "LAN security denials remain terminal rather than being retried as startup delay"

# Process termination is detected independently from a still-starting process.
sleep 0.1 &
server_pid=$!
LN_BACKEND_PID="$server_pid"
wait "$server_pid" 2>/dev/null || true
server_pid=""
if ln_wait_backend_round 5; then fail "an exited backend PID was reported healthy"; else result=$?; fi
[ "$result" -eq 2 ] || fail "exited backend was not distinguished from a readiness timeout"
case "$LN_BACKEND_PROCESS_DETAIL" in *"exited before becoming healthy"*) ;; *) fail "wrong process-exit detail: $LN_BACKEND_PROCESS_DETAIL" ;; esac
pass "backend process exit is reported separately from transient readiness"

# A live but unhealthy process is polled until the configured deadline and
# retains the final HTTP diagnostic for the startup error message.
sleep 10 &
server_pid=$!
LN_BACKEND_PID="$server_pid"
ln_backend_health_probe() {
  LN_HEALTH_HTTP_STATUS=503
  LN_HEALTH_TLS_VERIFY=0
  LN_HEALTH_PROBE_DETAIL='curl exit 22: HTTP_STATUS=503; TLS_VERIFY=0'
  return 1
}
started="$SECONDS"
if ln_wait_backend_round 2; then fail "a persistent HTTP 503 was reported healthy"; else result=$?; fi
elapsed=$((SECONDS - started))
[ "$result" -eq 1 ] && [ "$elapsed" -ge 2 ] || fail "health deadline was not respected: result=$result elapsed=$elapsed"
[ "$LN_HEALTH_HTTP_STATUS" = 503 ] || fail "last health failure detail was lost"
kill "$server_pid" 2>/dev/null || true
wait "$server_pid" 2>/dev/null || true
server_pid=""
pass "a live unhealthy backend reports its last HTTP status at deadline"

# The startup allowance is configurable; the conservative default is 180s.
captured_deadline=""
ln_wait_backend_round() { captured_deadline="$1"; return 0; }
ln_wait_backend || fail "the configured backend readiness deadline did not reach the round checker"
[ "$captured_deadline" = 180 ] || fail "backend readiness deadline was $captured_deadline seconds, expected 180-second default"
pass "backend health deadline defaults to a conservative 180 seconds"

LN_BACKEND_READY_TIMEOUT_SECONDS=240
ln_validate_backend_ready_timeout || fail "a valid configured readiness timeout was rejected"
[ "$LN_BACKEND_READY_TIMEOUT_SECONDS" = 240 ] || fail "configured backend readiness deadline was not retained"
pass "backend readiness deadline accepts a valid environment override"

LN_BACKEND_READY_TIMEOUT_SECONDS=5
if ln_validate_backend_ready_timeout >/dev/null 2>&1; then fail "an unsafe readiness timeout below 30 seconds was accepted"; fi
LN_BACKEND_READY_TIMEOUT_SECONDS=180
pass "invalid backend readiness deadlines are rejected before startup"

# A live but unhealthy backend gets a private sample attempt before rollback.
LN_BACKEND_PID=987654
LN_BACKEND_STACK_CAPTURED_PID=""
sample() { printf 'sample pid=%s\n' "$1" > "$5"; }
ln_capture_backend_stack || fail "stack sample helper did not save a sample from the test sampler"
stack_file="$(ln_logfile backend).startup-stack-987654.txt"
[ -f "$stack_file" ] || fail "backend stack sample file was not created"
[ "$(stat -f '%Lp' "$stack_file" 2>/dev/null || stat -c '%a' "$stack_file")" = 600 ] || fail "backend stack sample permissions are not private"
rm -f "$stack_file"
pass "backend stack sample is captured to a private log file before rollback"

# Frontend readiness must verify the proxied API rather than only the Vite
# document shell, retry briefly, and validate the healthy database response.
LN_FRONTEND_URL="http://127.0.0.1:5173"
LN_FRONTEND_PROBE_DETAIL=""
frontend_attempts=0
frontend_attempts_file="$TMP_ROOT/frontend-attempts"
printf '0\n' > "$frontend_attempts_file"
curl() {
  case "$*" in *"--noproxy"*"*"*) ;; *) fail "frontend proxy probe omitted proxy bypass" ;; esac
  case "$*" in *"--max-time 3"*|*"--max-time 2"*|*"--max-time 1"*) ;; *) fail "frontend proxy probe omitted a bounded request timeout" ;; esac
  case "$*" in *"/api/health"*) ;; *) fail "frontend readiness did not use the /api/health proxy" ;; esac
  frontend_attempts="$(cat "$frontend_attempts_file")"
  frontend_attempts=$((frontend_attempts + 1))
  printf '%s\n' "$frontend_attempts" > "$frontend_attempts_file"
  if [ "$frontend_attempts" -eq 1 ]; then
    printf '{"status":"starting","application":"LabNexus","database":"connected"}\nLABNEXUS_HTTP_STATUS=200\n'
  else
    printf '{"status":"healthy","application":"LabNexus","database":"connected"}\nLABNEXUS_HTTP_STATUS=200\n'
  fi
  return 0
}
if ! ln_wait_frontend; then fail "frontend readiness did not accept a healthy proxied response: $LN_FRONTEND_PROBE_DETAIL"; fi
frontend_attempts="$(cat "$frontend_attempts_file")"
[ "$frontend_attempts" -eq 2 ] || fail "frontend readiness did not retry transient unhealthy response (attempts=$frontend_attempts)"
pass "frontend readiness retries and accepts only a healthy proxied API response"

# The heartbeat source must use the directory record timestamp, not just its
# derived Online flag.
ln_device_directory() {
  printf '{"items":[{"pc_code":"OTHER","connection_status":"online","last_seen_at":"2026-12-04T00:00:00+00:00"},{"pc_code":"DEV-MAC-01","connection_status":"online","last_seen_at":"2026-12-04T00:00:00.123456+00:00"}]}\n'
  return 0
}
heartbeat_state="$(ln_device_heartbeat_state)" || fail "could not read the device heartbeat timestamp from the directory response"
expected_heartbeat_us="$("$LN_BACKEND_PY" -c 'from datetime import datetime, timezone; print(int(datetime.fromisoformat("2026-12-04T00:00:00.123456+00:00").timestamp()*1000000))')"
[ "$heartbeat_state" = "Online|$expected_heartbeat_us" ] || fail "heartbeat timestamp parsing returned an unexpected result: $heartbeat_state"
pass "heartbeat verification reads the selected device's authenticated last-seen timestamp"

# Online state alone is insufficient after an agent restart: the timestamp
# must be newer than the time recorded immediately before the process launch.
LN_AGENT_HEARTBEAT_CUTOFF_US=1000
heartbeat_checks=0
heartbeat_checks_file="$TMP_ROOT/heartbeat-checks"
printf '0\n' > "$heartbeat_checks_file"
ln_device_heartbeat_state() {
  heartbeat_checks="$(cat "$heartbeat_checks_file")"
  heartbeat_checks=$((heartbeat_checks + 1))
  printf '%s\n' "$heartbeat_checks" > "$heartbeat_checks_file"
  if [ "$heartbeat_checks" -eq 1 ]; then printf 'Online|999\n'; else printf 'Online|1001\n'; fi
}
ln_wait_agent_connection || fail "fresh heartbeat verification did not succeed"
heartbeat_checks="$(cat "$heartbeat_checks_file")"
[ "$heartbeat_checks" -eq 2 ] || fail "an earlier Online heartbeat was accepted (checks=$heartbeat_checks)"
pass "agent verification rejects old Online state and requires a fresh authenticated heartbeat"

# Terminal log viewing is optional and must not depend on enumerating tabs,
# which can raise -1728 when Terminal closes a window during a query.
if grep -Fq 'tabs of windowRef' "$ROOT/scripts/labnexus-local.sh"; then fail "log-window reuse still enumerates race-prone Terminal tabs"; fi
grep -Fq 'set windowsSnapshot to name of every window' "$ROOT/scripts/labnexus-local.sh" || fail "log-window reuse does not use the guarded window-name snapshot"
grep -Fq 'ln_open_log_terminals || true' "$ROOT/scripts/labnexus-local.sh" || fail "Terminal automation failure can affect service startup"
pass "log-window reuse avoids tab enumeration and remains optional to service startup"

printf 'All backend readiness checks passed.\n'
