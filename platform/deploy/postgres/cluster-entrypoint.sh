#!/bin/sh
# PostgreSQL on the main host of a cross-host deployment (compose.multi-host.yaml; delivery manual §8.3.2).
# 1. Writes cluster-hba.conf with the subnet of the postgres-publish network: the only network of this container with a
#    default route (backend is internal). Without one PostgreSQL does not start.
# 2. Copies the cluster CA, certificate, key and CRL with the owner and mode PostgreSQL requires.
# 3. Hands over to the image's own entrypoint.
# With --copy-only it repeats step 2 alone: uapctl cluster-refresh runs that in the live container, then reloads PostgreSQL.
set -eu
copy_tls_files() {
  install -o postgres -g postgres -m 0600 /run/uap-cluster/key.pem /var/lib/postgresql/cluster-key.pem
  install -o postgres -g postgres -m 0644 /run/uap-cluster/cert.pem /var/lib/postgresql/cluster-cert.pem
  install -o postgres -g postgres -m 0644 /run/uap-cluster/ca.pem /var/lib/postgresql/cluster-ca.pem
  install -o postgres -g postgres -m 0644 /run/uap-cluster/crl.pem /var/lib/postgresql/cluster-crl.pem
}
if [ "${1:-}" = --copy-only ]; then copy_tls_files; exit 0; fi
# /proc/net/route holds IPv4 addresses and masks as little-endian hex.
subnet=$(awk '
  function byte(s, i,   d) { d = "0123456789ABCDEF"; return (index(d, substr(s, i, 1)) - 1) * 16 + index(d, substr(s, i + 1, 1)) - 1 }
  function ip(s) { s = toupper(s); return byte(s, 7) "." byte(s, 5) "." byte(s, 3) "." byte(s, 1) }
  function bits(s,   i, v, n, b) { s = toupper(s); n = 0
    for (i = 1; i <= 8; i += 2) { v = byte(s, i); for (b = 128; b >= 1; b /= 2) if (v >= b) { n++; v -= b } }
    return n }
  NR > 1 && $2 == "00000000" && $8 == "00000000" && device == "" { device = $1 }
  NR > 1 && $2 != "00000000" && $3 == "00000000" { net[$1] = $2; mask[$1] = $8 }
  END { if (device != "" && (device in net)) print ip(net[device]) "/" bits(mask[device]) }
' /proc/net/route)
case "$subnet" in
  [0-9]*.[0-9]*.[0-9]*.[0-9]*/[0-9]*) ;;
  *) echo 'No default route: postgres must be attached to the postgres-publish network' >&2; exit 1 ;;
esac
[ "${subnet##*/}" -ge 8 ] || { echo "Refusing an implausibly wide publish subnet: $subnet" >&2; exit 1; }
sed "s#@POSTGRES_PUBLISH_SUBNET@#$subnet#g" /etc/uap/cluster-hba.conf > /var/lib/postgresql/cluster-hba.conf
chown postgres:postgres /var/lib/postgresql/cluster-hba.conf
chmod 0644 /var/lib/postgresql/cluster-hba.conf
copy_tls_files
echo "Cluster TLS: clients in $subnet (postgres-publish) and outside the container networks need TLS and a cluster certificate"
exec docker-entrypoint.sh "$@"
