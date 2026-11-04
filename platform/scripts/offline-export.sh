#!/usr/bin/env bash
set -Eeuo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
[[ $# == 4 ]] || { echo 'Usage: offline-export.sh ENV_FILE NEW_OUTPUT_DIRECTORY INVENTORY_DIRECTORY QUALIFICATION_REPORT' >&2; exit 2; }
uap_tool --env-file "$1" images-export --output "$2" --inventory "$3" --qualification "$4"
