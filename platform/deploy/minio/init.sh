#!/usr/bin/env sh
set -eu
umask 077
export MC_CONFIG_DIR=/tmp/mc
# Credentials come from Docker secret files; existing environment variables remain a local fallback.
if [ -r /run/secrets/UAP_MINIO_PASSWORD ]; then MINIO_ROOT_PASSWORD="$(cat /run/secrets/UAP_MINIO_PASSWORD)"; fi
if [ -r /run/secrets/UAP_S3_SECRET_KEY ]; then UAP_S3_SECRET_KEY="$(cat /run/secrets/UAP_S3_SECRET_KEY)"; fi
: "${MINIO_ROOT_PASSWORD:?missing MinIO root password}" "${UAP_S3_SECRET_KEY:?missing application secret key}"
attempt=0
until mc alias set local "$UAP_S3_ENDPOINT" "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null 2>&1 && mc ready local >/dev/null 2>&1; do
  attempt=$((attempt + 1))
  [ "$attempt" -lt 60 ] || { echo 'MinIO was not ready; storage initialization failed' >&2; exit 1; }
  sleep 2
done
case "$UAP_S3_BUCKET" in *[!a-z0-9.-]*|'') echo 'Invalid bucket name' >&2; exit 1;; esac
mc mb --ignore-existing "local/$UAP_S3_BUCKET" >/dev/null
mc version enable "local/$UAP_S3_BUCKET" >/dev/null
cat > /tmp/uap-storage-policy.json <<EOF
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":["s3:GetBucketLocation","s3:ListBucket"],"Resource":["arn:aws:s3:::$UAP_S3_BUCKET"]},{"Effect":"Allow","Action":["s3:GetObject","s3:PutObject","s3:GetObjectVersion"],"Resource":["arn:aws:s3:::$UAP_S3_BUCKET/*"]}]}
EOF
mc admin policy create local uap-assets /tmp/uap-storage-policy.json >/dev/null
mc admin user add local "$UAP_S3_ACCESS_KEY" "$UAP_S3_SECRET_KEY" >/dev/null
mc admin policy attach local uap-assets --user "$UAP_S3_ACCESS_KEY" >/dev/null
echo 'Storage bucket and restricted application identity initialized'
