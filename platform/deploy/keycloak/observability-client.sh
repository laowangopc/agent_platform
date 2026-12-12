#!/bin/bash
# Registers (or brings up to date) the confidential Keycloak client oauth2-proxy uses for /observability/.
# Runs on every start of the --production --observability overlay (service observability-client), so new and existing
# deployments get the same client without a manual step. Secrets arrive as environment variables from secret-env.sh;
# none is written to a file or printed.
#   KC_ADMIN_PASSWORD     the Keycloak master administrator password (UAP_KEYCLOAK_ADMIN_PASSWORD)
#   CLIENT_SECRET         the client secret oauth2-proxy presents (UAP_OBSERVABILITY_CLIENT_SECRET)
set -euo pipefail
kcadm=/opt/keycloak/bin/kcadm.sh
config=$(mktemp)
trap 'rm -f "$config"' EXIT
# The values are embedded in JSON below; only plain characters are accepted.
[[ "$CLIENT_SECRET" =~ ^[A-Za-z0-9_-]{24,128}$ ]] || { echo "observability-client: invalid client secret format" >&2; exit 64; }
[[ "$UAP_PUBLIC_STUDIO_URL" =~ ^https://[A-Za-z0-9.-]+(:[0-9]{1,5})?$ ]] || { echo "observability-client: invalid UAP_PUBLIC_STUDIO_URL" >&2; exit 64; }
for attempt in $(seq 1 60); do
  if "$kcadm" config credentials --config "$config" --server http://keycloak:8080 --realm master \
       --user "$KC_BOOTSTRAP_ADMIN_USERNAME" --password "$KC_ADMIN_PASSWORD" >/dev/null 2>&1; then break; fi
  [ "$attempt" -lt 60 ] || { echo "observability-client: cannot sign in to Keycloak" >&2; exit 69; }
  sleep 2
done
client='{"clientId":"uap-observability","name":"UAP monitoring (Grafana, Jaeger)","enabled":true,"protocol":"openid-connect",
 "publicClient":false,"clientAuthenticatorType":"client-secret","secret":"'"$CLIENT_SECRET"'",
 "standardFlowEnabled":true,"directAccessGrantsEnabled":false,"implicitFlowEnabled":false,"serviceAccountsEnabled":false,
 "redirectUris":["'"$UAP_PUBLIC_STUDIO_URL"'/oauth2/callback"],"webOrigins":["'"$UAP_PUBLIC_STUDIO_URL"'"],
 "attributes":{"pkce.code.challenge.method":"S256","post.logout.redirect.uris":"'"$UAP_PUBLIC_STUDIO_URL"'/*"}}'
id=$("$kcadm" get clients --config "$config" -r uap -q clientId=uap-observability --fields id --format csv --noquotes)
if [ -z "$id" ]; then
  "$kcadm" create clients --config "$config" -r uap -f - <<<"$client" >/dev/null
  id=$("$kcadm" get clients --config "$config" -r uap -q clientId=uap-observability --fields id --format csv --noquotes)
  echo "observability-client: created uap-observability"
else
  "$kcadm" update "clients/$id" --config "$config" -r uap -f - <<<"$client"
  echo "observability-client: updated uap-observability"
fi
# The same claims as the Studio client: Core accepts the token only with the uap-core audience and a tenant.
mappers=$("$kcadm" get "clients/$id/protocol-mappers/models" --config "$config" -r uap --fields name --format csv --noquotes)
mapper() {
  grep -qx "$1" <<<"$mappers" || "$kcadm" create "clients/$id/protocol-mappers/models" --config "$config" -r uap -f - <<<"$2" >/dev/null
}
mapper tenant '{"name":"tenant","protocol":"openid-connect","protocolMapper":"oidc-usermodel-attribute-mapper","config":{"user.attribute":"tenant_id","claim.name":"tenant_id","jsonType.label":"String","id.token.claim":"true","access.token.claim":"true","userinfo.token.claim":"true"}}'
mapper roles '{"name":"roles","protocol":"openid-connect","protocolMapper":"oidc-usermodel-realm-role-mapper","config":{"claim.name":"roles","jsonType.label":"String","multivalued":"true","access.token.claim":"true","id.token.claim":"true"}}'
mapper uap-core-audience '{"name":"uap-core-audience","protocol":"openid-connect","protocolMapper":"oidc-audience-mapper","config":{"included.custom.audience":"uap-core","access.token.claim":"true","id.token.claim":"false"}}'
echo "observability-client: ready"
