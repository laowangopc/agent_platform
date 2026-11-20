#!/bin/sh
# Export selected Docker secrets as environment variables for images that cannot read secret files, then run the
# image's own entrypoint:   secret-env.sh VAR=SECRET_NAME [VAR=SECRET_NAME ...] -- original-entrypoint [args ...]
# Values exist only in this process tree; `docker inspect` shows no secret.
set -eu
while [ "$#" -gt 0 ] && [ "$1" != "--" ]; do
  name="${1%%=*}"; source="${1#*=}"
  case "$name" in ''|*[!A-Za-z0-9_]*) echo "secret-env: invalid variable name" >&2; exit 64;; esac
  case "$source" in ''|*[!A-Za-z0-9_]*) echo "secret-env: invalid secret name" >&2; exit 64;; esac
  [ -r "/run/secrets/$source" ] || { echo "secret-env: missing secret $source" >&2; exit 65; }
  value="$(cat "/run/secrets/$source")"
  export "$name=$value"
  shift
done
[ "${1:-}" = "--" ] || { echo "secret-env: expected -- before the entrypoint" >&2; exit 64; }
shift
exec "$@"
