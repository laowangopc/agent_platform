#!/usr/bin/env bash
set -Eeuo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
[[ $# == 6 && "$6" == '--schema-compatibility-reviewed' ]] || { echo 'Usage: upgrade.sh ENV_FILE BACKUP RELEASE NEW_CHECKPOINT RELEASE_MANIFEST_SHA256 --schema-compatibility-reviewed' >&2; exit 2; }
uap_tool --env-file "$1" upgrade --backup "$2" --release "$3" --output "$4" --confirm-release "$5" --schema-compatibility-reviewed
