#!/usr/bin/env bash
set -Eeuo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
[[ $# == 2 ]] || { echo 'Usage: offline-import.sh ENV_FILE BUNDLE_DIRECTORY' >&2; exit 2; }
uap_tool verify --bundle "$2"
uap_tool --env-file "$1" images-import --bundle "$2"
