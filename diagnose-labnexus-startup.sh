#!/bin/bash
# One-run, credential-safe evidence collector for a failing local startup.
set -u
set +x 2>/dev/null || true
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
. "$ROOT/scripts/labnexus-local.sh"

say() { printf 'LabNexus diagnostic: %s\n' "$*"; }
fail() { say "ERROR: $*" >&2; exit 1; }

for command_name in ps lsof curl sed grep tail; do
  command -v "$command_name" >/dev/null 2>&1 || fail "required macOS command '$command_name' is unavailable; no startup was attempted."
done
if ! ps -p "$$" -o pid= >/dev/null 2>&1; then
  fail "process inspection is not permitted in this terminal environment; no startup was attempted. Run this script directly in macOS Terminal."
fi
[ -r /dev/tty ] || fail "an interactive Terminal is required so existing credentials can be entered privately if requested; no startup was attempted."

ln_init_paths || fail "could not initialize the private LabNexus runtime paths."
ln_load_network_configuration >/dev/null || fail "could not read the saved network mode."
DIAG_DIR="$(mktemp -d "${TMPDIR:-/tmp}/labnexus-startup-diagnostic.XXXXXX")" || fail "could not create a temporary diagnostic directory."
chmod 700 "$DIAG_DIR" 2>/dev/null || fail "could not restrict diagnostic directory permissions."
LAUNCH_OUTPUT="$DIAG_DIR/launcher.log"
TRACE_OUTPUT="$DIAG_DIR/process-and-socket.log"
: > "$TRACE_OUTPUT"
chmod 600 "$TRACE_OUTPUT"
BACKEND_LOG="$(ln_logfile backend)"
backend_log_start_lines=0
if [ -f "$BACKEND_LOG" ]; then backend_log_start_lines="$(wc -l < "$BACKEND_LOG" | tr -d ' ' )"; fi

say "Starting one normal headless launch attempt. The collector will not reset data, change credentials, or register devices; normal agent reporting may append diagnostic observations."
say "Monitoring backend URL: $LN_BACKEND_URL"
"$ROOT/start-labnexus.sh" --headless >"$LAUNCH_OUTPUT" 2>&1 </dev/tty &
LAUNCH_PID=$!

sample=0
collector_started="$SECONDS"
last_backend_pid=""
backend_pid_seen_at=0
stack_sampled_pid=""
while kill -0 "$LAUNCH_PID" 2>/dev/null; do
  sample=$((sample + 1))
  {
    printf '\n--- sample %s (%s; launch elapsed %ss) ---\n' "$sample" "$(date '+%H:%M:%S' 2>/dev/null || date)" "$((SECONDS - collector_started))"
    if [ -f "$(ln_pidfile backend)" ]; then
      backend_pid="$(cat "$(ln_pidfile backend)" 2>/dev/null || true)"
      case "$backend_pid" in
        ''|*[!0-9]*) printf 'backend PID record: invalid or not fully written\n' ;;
        *)
          if [ "$backend_pid" != "$last_backend_pid" ]; then
            last_backend_pid="$backend_pid"
            backend_pid_seen_at="$SECONDS"
            stack_sampled_pid=""
          fi
          printf 'backend PID record: %s\n' "$backend_pid"
          ps -p "$backend_pid" -o pid=,ppid=,pgid=,stat=,etime=,command= 2>&1 | sed -E 's/((token|password|secret|api[_-]?key)[^=[:space:]]*[[:space:]]*[:=][[:space:]]*)[^[:space:]",}]+/\1[REDACTED]/Ig'
          printf 'TCP sockets owned by backend PID:\n'
          lsof -nP -a -p "$backend_pid" -iTCP 2>&1 || true
          ;;
      esac
    else
      printf 'backend PID record: not created yet\n'
    fi
    printf 'port 8000 listener:\n'
    listener_output="$(lsof -nP -iTCP:8000 -sTCP:LISTEN 2>&1)" || true
    if [ -n "$listener_output" ]; then printf '%s\n' "$listener_output"; else printf 'No listener output (or lsof access denied).\n'; fi
    case "$listener_output" in *LISTEN*) listener_present=1 ;; *) listener_present=0 ;; esac
    printf 'new backend lifecycle events since this attempt began:\n'
    if [ -f "$BACKEND_LOG" ]; then
      tail -n +$((backend_log_start_lines + 1)) "$BACKEND_LOG" 2>/dev/null | grep -E 'Started server process|Waiting for application startup|Application startup complete|Uvicorn running|Shutting down|Application shutdown complete|Finished server process' | tail -n 6 || printf 'None recorded yet.\n'
    else
      printf 'Backend log not created yet.\n'
    fi
    if [ -n "$last_backend_pid" ] && [ "$stack_sampled_pid" != "$last_backend_pid" ] && [ "$((SECONDS - backend_pid_seen_at))" -ge 5 ] && [ "$listener_present" -eq 0 ]; then
      stack_sampled_pid="$last_backend_pid"
      if command -v sample >/dev/null 2>&1; then
        stack_file="$DIAG_DIR/stack-$last_backend_pid.txt"
        if sample "$last_backend_pid" 1 1 -file "$stack_file" >/dev/null 2>&1; then
          chmod 600 "$stack_file" 2>/dev/null || true
          printf 'macOS process stack sample captured for PID %s: %s\n' "$last_backend_pid" "$stack_file"
        else
          printf 'macOS process stack sample for PID %s was unavailable (permissions or process exit).\n' "$last_backend_pid"
        fi
      else
        printf 'macOS sample utility is unavailable; no process stack was captured.\n'
      fi
    fi
    printf 'direct health probe: '
    if probe="$(curl --noproxy '*' ${LN_CURL_TLS_ARGS[@]+"${LN_CURL_TLS_ARGS[@]}"} --silent --show-error --fail --output /dev/null --write-out 'HTTP_STATUS=%{http_code}; TLS_VERIFY=%{ssl_verify_result}' --max-time 1 "$LN_BACKEND_URL/api/health" 2>&1)"; then
      printf '%s\n' "$probe"
    else
      probe_status=$?
      printf 'curl exit %s: %s\n' "$probe_status" "$probe"
    fi
  } >> "$TRACE_OUTPUT" 2>&1
  if [ $((sample % 10)) -eq 0 ]; then say "Startup still running; evidence samples=$sample elapsed=$((SECONDS - collector_started))s."; fi
  sleep 0.5
done

if wait "$LAUNCH_PID"; then LAUNCH_RESULT=0; else LAUNCH_RESULT=$?; fi

SAFE_LAUNCH_OUTPUT="$DIAG_DIR/launcher-redacted.log"
awk '
  tolower($0) ~ /(token|password|secret|api[_-]?key)/ { print "[REDACTED: credential-like line]"; next }
  { print }
' "$LAUNCH_OUTPUT" > "$SAFE_LAUNCH_OUTPUT"
chmod 600 "$SAFE_LAUNCH_OUTPUT" 2>/dev/null || true
rm -f "$LAUNCH_OUTPUT"

printf '\n===== Launcher output (credential-like lines redacted) =====\n'
cat "$SAFE_LAUNCH_OUTPUT"

printf '\n===== PID, process-group, socket, and direct health evidence =====\n'
cat "$TRACE_OUTPUT"

printf '\n===== Backend lifecycle lines =====\n'
if [ -f "$(ln_logfile backend)" ]; then
  grep -E 'Started server process|Waiting for application startup|Application startup complete|Uvicorn running|Shutting down|Application shutdown complete|Finished server process|Traceback|ERROR|Error:|Exception|address already in use' "$(ln_logfile backend)" | tail -n 80 | awk '
    tolower($0) ~ /(token|password|secret|api[_-]?key)/ { print "[REDACTED: credential-like log line]"; next }
    { print }
  '
else
  printf 'Backend log was not created.\n'
fi

say "Evidence collection complete. Actual launcher exit code: $LAUNCH_RESULT. This is separate from the collector's observation duration."
say "Credential-redacted report files retained in: $DIAG_DIR"
if [ "$LAUNCH_RESULT" -eq 0 ]; then
  say "Startup succeeded; services were left running as the normal start command does."
else
  say "No process was killed by this collector; startup rollback remains the launcher's responsibility."
fi
exit "$LAUNCH_RESULT"
