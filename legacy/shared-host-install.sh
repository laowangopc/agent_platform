#!/usr/bin/env bash
# Fresh installation only. Existing business resources are never targets.
set -euo pipefail
umask 077
ROOT=/opt/yitong-uap
test ! -L "$ROOT"
test -f "$ROOT/incoming/DEPLOYMENT.json"
test ! -e "$ROOT/current"
for UNIT in yitong-uap-api.service yitong-uap-bank@.service; do
  test ! -e "/etc/systemd/system/$UNIT"
done
for ACCOUNT in yitong-uap yitong-gateway yitong-bank-acceptance yitong-small-loan; do
  if getent passwd "$ACCOUNT" >/dev/null; then
    echo "Refusing existing service account: $ACCOUNT" >&2
    exit 1
  fi
done
python3 - "$ROOT" <<'PY'
import hashlib, json, os, pathlib, socket, sys, tarfile
root = pathlib.Path(sys.argv[1])
record = json.loads((root/'incoming/DEPLOYMENT.json').read_text())
for port in (9443,18094,18095,18096,18097):
    with socket.socket() as probe:
        probe.bind(('0.0.0.0',port))
for kind in ('release','private'):
    archive=root/'incoming'/f'{kind}.tar.gz'
    if hashlib.sha256(archive.read_bytes()).hexdigest()!=record[kind+'Sha256']:
        raise SystemExit('Archive SHA mismatch: '+kind)
release=root/'releases'/record['release']
release.mkdir(parents=True)
(root/'releases').chmod(0o755)
def extract(archive,destination,manifest=None):
    seen=set()
    with tarfile.open(archive) as package:
        for member in package.getmembers():
            rel=pathlib.PurePosixPath(member.name)
            if (not member.isfile() or rel.is_absolute() or '..' in rel.parts or
                    '\\' in member.name or member.name in seen):
                raise SystemExit('Unsafe or duplicate archive member')
            seen.add(member.name)
            raw=package.extractfile(member).read()
            if manifest is not None and member.name!='RELEASE.json':
                expected=manifest[member.name]
                if len(raw)!=expected['bytes'] or hashlib.sha256(raw).hexdigest()!=expected['sha256']:
                    raise SystemExit('Release member SHA mismatch')
            target=destination.joinpath(*rel.parts)
            target.parent.mkdir(parents=True,exist_ok=True)
            with target.open('xb') as stream: stream.write(raw)
            target.chmod(0o644 if manifest is not None else 0o600)
        if manifest is not None and seen!=set(manifest)|{'RELEASE.json'}:
            raise SystemExit('Incomplete release archive')
with tarfile.open(root/'incoming/release.tar.gz') as package:
    manifest=json.load(package.extractfile('RELEASE.json'))
if manifest['release']!=record['release']: raise SystemExit('Release identity mismatch')
extract(root/'incoming/release.tar.gz',release,{e['path']:e for e in manifest['files']})
extract(root/'incoming/private.tar.gz',root/'shared')
for folder,_,_ in os.walk(release): pathlib.Path(folder).chmod(0o755)
(root/'current').symlink_to(release/'source')
print(json.dumps({'verifiedRelease':record['release'],'files':len(manifest['files'])}))
PY

for ACCOUNT in yitong-uap yitong-gateway yitong-bank-acceptance yitong-small-loan; do
  useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$ACCOUNT"
done
install -d -m 0755 "$ROOT/runtime"
python3 -m venv --without-pip "$ROOT/runtime/venv"
RELEASE=$(python3 -c 'import json;print(json.load(open("/opt/yitong-uap/incoming/DEPLOYMENT.json"))["release"])')
WHEELS="$ROOT/releases/$RELEASE/wheelhouse"
PIP_WHEEL=$(find "$WHEELS" -maxdepth 1 -name 'pip-*.whl' -type f)
test -n "$PIP_WHEEL"
PYTHONPATH="$PIP_WHEEL" "$ROOT/runtime/venv/bin/python" -m pip install --no-index --no-deps "$PIP_WHEEL"
"$ROOT/runtime/venv/bin/python" -m pip install --no-index --require-hashes \
  --find-links "$WHEELS" -r "$ROOT/current/server/requirements-linux.lock"
find "$ROOT/runtime" -type d -exec chmod 0755 {} +
find "$ROOT/runtime" -type f -exec chmod a+r {} +
chmod 0711 "$ROOT" "$ROOT/shared"
install -d -m 0700 -o yitong-uap -g yitong-uap "$ROOT/shared/data"
chown -R yitong-uap:yitong-uap "$ROOT/shared/private" "$ROOT/shared/originals"
chmod 0700 "$ROOT/shared/private" "$ROOT/shared/originals"
install -d -m 0711 "$ROOT/shared/business"
for ID in bank-acceptance small-loan; do
  chown -R "yitong-$ID:yitong-$ID" "$ROOT/shared/business/$ID"
  chmod 0700 "$ROOT/shared/business/$ID" "$ROOT/shared/business/$ID/private"
  install -d -m 0700 -o "yitong-$ID" -g "yitong-$ID" "$ROOT/shared/business/$ID/data"
done
chown -R yitong-gateway:yitong-gateway "$ROOT/shared/gateway"
chmod 0700 "$ROOT/shared/gateway"
GATEWAY_UID=$(id -u yitong-gateway)
GATEWAY_GID=$(id -g yitong-gateway)
printf 'YITONG_GATEWAY_UID=%s\nYITONG_GATEWAY_GID=%s\n' "$GATEWAY_UID" "$GATEWAY_GID" > "$ROOT/shared/gateway/.env"
for UNIT in yitong-uap-api.service yitong-uap-bank@.service; do
  install -m 0644 "$ROOT/current/server/shared_host/$UNIT" "/etc/systemd/system/$UNIT"
done
systemd-analyze verify /etc/systemd/system/yitong-uap-api.service /etc/systemd/system/yitong-uap-bank@.service
docker compose --env-file "$ROOT/shared/gateway/.env" -p yitong-uap -f "$ROOT/shared/gateway/compose.yaml" config --quiet
systemctl daemon-reload
systemctl start yitong-uap-api.service yitong-uap-bank@bank-acceptance.service yitong-uap-bank@small-loan.service
python3 - <<'PY'
import time, urllib.request
urls=['http://127.0.0.1:18095/readyz','http://127.0.0.1:18096/healthz','http://127.0.0.1:18097/healthz']
for attempt in range(35):
    try:
        for url in urls:
            with urllib.request.urlopen(url,timeout=2) as response:
                assert response.status==200
        break
    except Exception:
        if attempt==34: raise
        time.sleep(1)
print('PRIVATE_BACKENDS_READY')
PY
docker compose --env-file "$ROOT/shared/gateway/.env" -p yitong-uap -f "$ROOT/shared/gateway/compose.yaml" up -d --no-build --pull never gateway
systemctl enable yitong-uap-api.service yitong-uap-bank@bank-acceptance.service yitong-uap-bank@small-loan.service
printf 'UAP_FRESH_INSTALL_STARTED\n'
