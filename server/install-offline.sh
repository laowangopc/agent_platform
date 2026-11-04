#!/usr/bin/env bash
set -euo pipefail
umask 077
ROOT=/opt/yitong-uap
BASE_PYTHON=/app/product-studio/runtime/python/bin/python3
PACKAGE="$ROOT/incoming/release.tar.gz"
PRIVATE_PACKAGE="$ROOT/incoming/private-bootstrap.tar.gz"

test -d "$ROOT/incoming"
test ! -L "$ROOT"
test ! -e "$ROOT/current"
test -x "$BASE_PYTHON"
test ! -e /etc/systemd/system/yitong-agent-api.service
if ! id yitong-uap >/dev/null 2>&1; then
  useradd --system --no-create-home --home-dir "$ROOT/shared" --shell /sbin/nologin yitong-uap
fi
install -d -m 0755 "$ROOT/releases" "$ROOT/runtime"
install -d -m 0700 -o yitong-uap -g yitong-uap "$ROOT/shared" "$ROOT/shared/data" "$ROOT/shared/private"

"$BASE_PYTHON" - "$PACKAGE" "$PRIVATE_PACKAGE" "$ROOT" <<'PY'
import hashlib,json,os,sys,tarfile
from pathlib import Path
package,private_package,root=map(Path,sys.argv[1:])
with tarfile.open(package,'r:gz') as source:
    record=json.loads(source.extractfile('RELEASE.json').read())
    release=root/'releases'/record['release']
    if release.exists(): raise SystemExit('Release already exists; no overwrite performed')
    release.mkdir()
    for entry in record['files']:
        name=entry['path']
        relative=Path(name)
        if relative.is_absolute() or '..' in relative.parts:raise SystemExit('Invalid release path')
        data=source.extractfile(name).read()
        if len(data)!=entry['bytes'] or hashlib.sha256(data).hexdigest()!=entry['sha256']:
            raise SystemExit('Release member hash mismatch')
        destination=release/relative
        destination.parent.mkdir(parents=True,exist_ok=True)
        destination.write_bytes(data)
        destination.chmod(0o644)
    (release/'RELEASE.json').write_text(json.dumps(record,indent=2)+'\n')
with tarfile.open(private_package,'r:gz') as private:
    for member in private.getmembers():
        if not member.isfile() or Path(member.name).name!=member.name:raise SystemExit('Invalid private file')
        destination=root/'shared/private'/member.name
        if destination.exists():raise SystemExit('Private file exists; preserved without overwrite')
        destination.write_bytes(private.extractfile(member).read())
        destination.chmod(0o600)
(root/'runtime/release-id').write_text(record['release'])
print(json.dumps({'release':record['release'],'verifiedFiles':len(record['files'])}))
PY

RELEASE=$(cat "$ROOT/runtime/release-id")
CURRENT_RELEASE="$ROOT/releases/$RELEASE"
chmod 0755 "$ROOT" "$ROOT/releases" "$CURRENT_RELEASE"
find "$CURRENT_RELEASE" -type d -exec chmod 0755 {} +
chown -R yitong-uap:yitong-uap "$ROOT/shared"
"$BASE_PYTHON" -m venv "$ROOT/runtime/venv"
"$ROOT/runtime/venv/bin/python" -m pip install --no-index --require-hashes \
  --find-links "$CURRENT_RELEASE/wheelhouse" -r "$CURRENT_RELEASE/source/server/requirements-linux.lock"
find "$ROOT/runtime/venv" -type d -exec chmod 0755 {} +
find "$ROOT/runtime/venv" -type f -exec chmod a+r {} +
ln -s "releases/$RELEASE/source" "$ROOT/current"
cd "$ROOT/current"
runuser -u yitong-uap -- env PYTHONDONTWRITEBYTECODE=1 "$ROOT/runtime/venv/bin/python" -B - <<'PY'
import json,ssl
from pathlib import Path
from server.app import application
p=Path('/opt/yitong-uap/shared/private/settings.json')
settings=json.loads(p.read_text())
context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain(settings['tlsCertFile'],settings['tlsKeyFile'])
app=application(settings)
app.state.engine.resolve_binding('generic-agent')
app.state.engine.resolve_binding('generic-self-test')
app.state.store.close()
print('PREFLIGHT_OK_TLS_AND_FIXED_AGENT_BINDINGS')
PY
install -m 0644 "$ROOT/current/server/yitong-agent-api.service" /etc/systemd/system/yitong-agent-api.service
systemctl daemon-reload
systemctl enable yitong-agent-api.service
systemctl start yitong-agent-api.service
systemctl --no-pager --full status yitong-agent-api.service
