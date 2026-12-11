#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)"
. "$ROOT/scripts/labnexus-local.sh"

fail() { printf 'FAIL: %s\n' "$*" >&2; exit 1; }
pass() { printf 'PASS: %s\n' "$*"; }

grep -F '${LN_TLS_ARGS[@]+"${LN_TLS_ARGS[@]}"}' "$ROOT/scripts/labnexus-local.sh" >/dev/null || fail "backend launch no longer uses the Bash 3.2-safe TLS expansion"
[ "$(grep -Fc '${LN_CURL_TLS_ARGS[@]+"${LN_CURL_TLS_ARGS[@]}"}' "$ROOT/scripts/labnexus-local.sh")" -eq 4 ] || fail "curl call sites no longer use the Bash 3.2-safe CA expansion"

capture_args() {
  printf 'COUNT=%s\n' "$#"
  for arg in "$@"; do printf '<%s>\n' "$arg"; done
}

# Exercise the guarded expansion used by the startup helper under macOS Bash 3.2.
LN_TLS_ARGS=()
empty_tls="$(capture_args ${LN_TLS_ARGS[@]+"${LN_TLS_ARGS[@]}"})"
[ "$empty_tls" = 'COUNT=0' ] || fail "empty Uvicorn TLS arguments expanded unexpectedly: $empty_tls"
LN_CURL_TLS_ARGS=()
empty_curl="$(capture_args ${LN_CURL_TLS_ARGS[@]+"${LN_CURL_TLS_ARGS[@]}"})"
[ "$empty_curl" = 'COUNT=0' ] || fail "empty curl CA arguments expanded unexpectedly: $empty_curl"
pass "empty TLS arrays are safe with set -u"

LN_TLS_ARGS=(--ssl-certfile "/tmp/labnexus server cert.pem" --ssl-keyfile "/tmp/labnexus server key.pem")
populated_tls="$(capture_args ${LN_TLS_ARGS[@]+"${LN_TLS_ARGS[@]}"})"
expected_tls=$(printf 'COUNT=4\n<--ssl-certfile>\n</tmp/labnexus server cert.pem>\n<--ssl-keyfile>\n</tmp/labnexus server key.pem>')
[ "$populated_tls" = "$expected_tls" ] || fail "Uvicorn TLS arguments were not preserved as four arguments: $populated_tls"
LN_CURL_TLS_ARGS=(--cacert "/tmp/labnexus CA.pem")
populated_curl="$(capture_args ${LN_CURL_TLS_ARGS[@]+"${LN_CURL_TLS_ARGS[@]}"})"
expected_curl=$(printf 'COUNT=2\n<--cacert>\n</tmp/labnexus CA.pem>')
[ "$populated_curl" = "$expected_curl" ] || fail "curl CA arguments were not preserved as two arguments: $populated_curl"
pass "populated TLS arrays preserve option/value boundaries"

# Rollback acts only on processes this invocation started, in reverse order.
rollback_calls=""
ln_stop_one() { rollback_calls="${rollback_calls:+$rollback_calls }$1"; return 0; }
LN_STARTED_BACKEND=1
LN_STARTED_FRONTEND=1
LN_STARTED_AGENT=1
ln_rollback_partial_start >/dev/null
[ "$rollback_calls" = "agent frontend backend" ] || fail "rollback order was '$rollback_calls'"
[ "$LN_STARTED_BACKEND$LN_STARTED_FRONTEND$LN_STARTED_AGENT" = "000" ] || fail "successful rollback retained a started flag"
pass "partial startup rollback stops only newly launched services in reverse order"

rollback_calls=""
LN_STARTED_BACKEND=0
LN_STARTED_FRONTEND=0
LN_STARTED_AGENT=0
ln_start_exit_cleanup 1 >/dev/null
[ -z "$rollback_calls" ] || fail "rollback touched services that this run did not start"
pass "startup exit cleanup leaves pre-existing services untouched"
