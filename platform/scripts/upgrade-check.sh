#!/usr/bin/env bash
set -Eeuo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
[[ $# == 3 && "$3" == '--schema-compatibility-reviewed' ]] || { echo 'Usage: upgrade-check.sh ENV_FILE BACKUP_DIRECTORY --schema-compatibility-reviewed' >&2; exit 2; }
uap_tool --env-file "$1" upgrade-check --bundle "$2" --schema-compatibility-reviewed
