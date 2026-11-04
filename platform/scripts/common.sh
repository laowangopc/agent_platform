#!/usr/bin/env bash
set -Eeuo pipefail
UAP_SCRIPT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
command -v python3 >/dev/null || { echo 'python3 is required' >&2; exit 1; }
uap_tool() { python3 "$UAP_SCRIPT_ROOT/deploy_tool.py" "$@"; }
