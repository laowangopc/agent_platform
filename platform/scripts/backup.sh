#!/usr/bin/env bash
set -Eeuo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
[[ $# == 2 ]] || { echo 'Usage: backup.sh ENV_FILE NEW_BACKUP_DIRECTORY' >&2; exit 2; }
uap_tool --env-file "$1" backup --output "$2"
