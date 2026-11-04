#!/usr/bin/env sh
set -eu
issuer="${UAP_OIDC_ISSUER:-http://localhost:8180/realms/uap}"
client="${UAP_OIDC_CLIENT_ID:-uap-studio}"
redirect="${UAP_OIDC_REDIRECT_URI:-http://localhost:8080/}"
for value in "$issuer" "$redirect"; do
  case "$value" in http://*|https://*) ;; *) echo 'OIDC URL requires http or https' >&2; exit 1;; esac
  case "$value" in *[!a-zA-Z0-9:/._~-]*) echo 'OIDC URL contains unsupported characters' >&2; exit 1;; esac
done
case "$client" in *[!a-zA-Z0-9._-]*|'') echo 'Invalid OIDC client ID' >&2; exit 1;; esac
mkdir -p /tmp/uap
printf '{"authMode":"oidc","issuer":"%s","clientId":"%s","redirectUri":"%s"}\n' "$issuer" "$client" "$redirect" > /tmp/uap/config.json
exec nginx -g 'daemon off;'
