#!/bin/sh
# Alertmanager for the --observability overlay (ADR 0007). Alerts are always visible in the Alertmanager UI. They are
# also delivered to a webhook when the Docker secret UAP_ALERT_WEBHOOK_URL holds a URL (set it in the environment file;
# an empty value means "UI only").
set -eu
config=/alertmanager/alertmanager.yml
if [ -s /run/secrets/UAP_ALERT_WEBHOOK_URL ]; then
  cat > "$config" <<'YAML'
route:
  receiver: webhook
  group_by: [alertname, job]
  group_wait: 30s
  group_interval: 5m
  repeat_interval: 4h
receivers:
  - name: webhook
    webhook_configs:
      - url_file: /run/secrets/UAP_ALERT_WEBHOOK_URL
        send_resolved: true
YAML
else
  cat > "$config" <<'YAML'
route:
  receiver: ui-only
  group_by: [alertname, job]
receivers:
  - name: ui-only
YAML
fi
exec /bin/alertmanager --config.file="$config" --storage.path=/alertmanager --web.listen-address=:9093 --cluster.listen-address=
