#!/bin/bash
set -euo pipefail
set +x 2>/dev/null || true
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
source "$ROOT/scripts/labnexus-local.sh"
trap 'ln_start_exit_cleanup "$?"' EXIT
ln_start "$@"
