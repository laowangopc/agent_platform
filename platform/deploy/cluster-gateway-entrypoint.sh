#!/usr/bin/env sh
# Cross-host TLS gateway (delivery manual §8.3.2). Every byte between hosts goes through it with mutual TLS:
#   main         this host's Temporal, MinIO, Core and semantic service, for the Workers on secondary hosts
#   worker-host  this secondary host: Core's calls to its Worker, and its Workers' calls to the main host
set -eu
for path in /run/uap-cluster/ca.pem /run/uap-cluster/cert.pem /run/uap-cluster/key.pem /run/uap-cluster/crl.pem; do
  [ -s "$path" ] && [ -r "$path" ] || { echo "Cluster TLS file missing or unreadable by the gateway: $path" >&2; exit 1; }
done
case "${UAP_CLUSTER_GATEWAY_ROLE:-}" in
  main) cp /etc/uap/cluster-gateway.main.conf.template /tmp/cluster-gateway.conf ;;
  worker-host)
    case "${UAP_CLUSTER_BIND_IP:-}" in *[!0-9.]*|'') echo 'Invalid UAP_CLUSTER_BIND_IP' >&2; exit 1;; esac
    case "${UAP_CLUSTER_TLS_NAME:-}" in *[!a-zA-Z0-9.-]*|'') echo 'Invalid UAP_CLUSTER_TLS_NAME' >&2; exit 1;; esac
    envsubst '${UAP_CLUSTER_BIND_IP} ${UAP_CLUSTER_TLS_NAME}' < /etc/uap/cluster-gateway.worker-host.conf.template > /tmp/cluster-gateway.conf ;;
  *) echo 'UAP_CLUSTER_GATEWAY_ROLE must be main or worker-host' >&2; exit 1 ;;
esac
nginx -t -c /tmp/cluster-gateway.conf
exec nginx -c /tmp/cluster-gateway.conf -g 'daemon off;'
