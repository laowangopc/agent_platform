#!/usr/bin/env sh
set -eu
for value in "${UAP_STUDIO_HOSTNAME:?required}" "${UAP_IDENTITY_HOSTNAME:?required}"; do
  case "$value" in *[!a-zA-Z0-9.-]*|'') echo 'Invalid TLS hostname' >&2; exit 1;; esac
done
[ "$UAP_STUDIO_HOSTNAME" != "$UAP_IDENTITY_HOSTNAME" ] || { echo 'Use independent Studio and identity hostnames' >&2; exit 1; }
case "${UAP_HTTPS_PORT:-443}" in *[!0-9]*|'') echo 'Invalid public HTTPS port' >&2; exit 1;; esac
for path in /etc/uap/tls/studio.crt /etc/uap/tls/studio.key /etc/uap/tls/identity.crt /etc/uap/tls/identity.key; do
  [ -s "$path" ] && [ -r "$path" ] || { echo 'TLS certificate/key must be readable by gateway UID 101' >&2; exit 1; }
done
mkdir -p /tmp/uap/observability/http.d /tmp/uap/observability/studio.d
case "${UAP_OBSERVABILITY_GATEWAY:-off}" in
  on) cp /etc/uap/observability/internal.conf /tmp/uap/observability/http.d/internal.conf
      cp /etc/uap/observability/locations.conf /tmp/uap/observability/studio.d/locations.conf;;
  off) ;;
  *) echo 'UAP_OBSERVABILITY_GATEWAY must be on or off' >&2; exit 1;;
esac
envsubst '${UAP_STUDIO_HOSTNAME} ${UAP_IDENTITY_HOSTNAME} ${UAP_HTTPS_PORT}' < /etc/uap/nginx.production.conf.template > /tmp/uap/nginx-production.conf
nginx -t -c /tmp/uap/nginx-production.conf
exec nginx -c /tmp/uap/nginx-production.conf -g 'daemon off;'
