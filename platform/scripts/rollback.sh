#!/usr/bin/env bash
set -Eeuo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
[[ $# == 4 ]] || { echo 'Usage: rollback.sh ORIGINAL_ENV_FILE BACKUP_DIRECTORY NEW_PROJECT EXACT_BACKUP_ID' >&2; exit 2; }
uap_tool --env-file "$1" --project "$3" rollback --bundle "$2" --confirm-backup "$4"
