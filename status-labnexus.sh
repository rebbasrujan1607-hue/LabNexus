#!/bin/bash
set -euo pipefail
set +x 2>/dev/null || true
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
source "$ROOT/scripts/labnexus-local.sh"
ln_status "$@"
