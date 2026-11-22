#!/usr/bin/env bash
set -euo pipefail
umask 077
ROOT=/opt/yitong-uap
PYTHON="$ROOT/runtime/venv/bin/python"
test ! -L "$ROOT"
test -L "$ROOT/current"
test "$(readlink -f "$ROOT/current")" = "$ROOT/releases/20261103T131314Z-r2/source"
test -e "$ROOT/incoming/gap-r3-release.tar.gz"
test -e "$ROOT/incoming/gap-r3-private.tar.gz"
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
BACKUP="$ROOT/shared/backups/$STAMP-before-r3"
install -d -m 0700 "$BACKUP"
cp -a "$ROOT/shared/private/settings.json" "$BACKUP/api-settings.json"
cp -a /etc/systemd/system/yitong-agent-api.service "$BACKUP/yitong-agent-api.service"
"$PYTHON" - "$ROOT" "$BACKUP" <<'PY'
from pathlib import Path
import json,sqlite3,sys
root,backup=map(Path,sys.argv[1:])
source=sqlite3.connect(str(root/'shared/data/state.sqlite3'))
target=sqlite3.connect(str(backup/'state.sqlite3'))
source.backup(target);target.close();source.close()
(backup/'ROLLBACK.json').write_text(json.dumps({'previousSource':str((root/'current').resolve()),'apiSettings':str(backup/'api-settings.json'),
    'unit':str(backup/'yitong-agent-api.service'),'databaseBackup':str(backup/'state.sqlite3'),
    'rollback':'Stop gateway and API; restore prior source pointer, settings and unit; restore database only if intended after preserving new evidence; start previous API. Original runtime/history files remain.'},indent=2))
PY

"$PYTHON" - "$ROOT" <<'PY'
from pathlib import Path
import hashlib,json,os,tarfile,sys
root=Path(sys.argv[1])
with tarfile.open(root/'incoming/gap-r3-release.tar.gz','r:gz') as package:
    record=json.loads(package.extractfile('RELEASE.json').read())
    release=root/'releases'/record['release']
    if release.exists():raise SystemExit('Release exists; no overwrite')
    release.mkdir()
    for entry in record['files']:
        rel=Path(entry['path'])
        if rel.is_absolute() or '..' in rel.parts:raise SystemExit('Invalid release member')
        raw=package.extractfile(entry['path']).read()
        if hashlib.sha256(raw).hexdigest()!=entry['sha256'] or len(raw)!=entry['bytes']:raise SystemExit('Release hash mismatch')
        dest=release/rel;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(raw);dest.chmod(0o644)
    (release/'RELEASE.json').write_text(json.dumps(record,indent=2)+'\n')
    for folder,dirs,names in os.walk(release):Path(folder).chmod(0o755)
(root/'runtime/r3-release-id').write_text(record['release'])
private=root/'shared/r3-staging'
if private.exists():raise SystemExit('Private stage exists; preserved')
private.mkdir(mode=0o700)
with tarfile.open(root/'incoming/gap-r3-private.tar.gz','r:gz') as package:
    for member in package.getmembers():
        rel=Path(member.name)
        if not member.isfile() or rel.is_absolute() or '..' in rel.parts:raise SystemExit('Invalid private member')
        dest=private/rel;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(package.extractfile(member).read());dest.chmod(0o600)
print(json.dumps({'release':record['release'],'verifiedFiles':len(record['files'])}))
PY
RELEASE=$(cat "$ROOT/runtime/r3-release-id")
SOURCE="$ROOT/releases/$RELEASE/source"
"$PYTHON" -m pip install --no-index --require-hashes --find-links "$ROOT/releases/$RELEASE/wheelhouse" -r "$SOURCE/server/requirements-linux.lock"
find "$ROOT/runtime/venv" -type d -exec chmod 0755 {} +
find "$ROOT/runtime/venv" -type f -exec chmod a+r {} +
for USERNAME in yitong-gateway yitong-bank-acceptance yitong-small-loan; do
  if ! id "$USERNAME" >/dev/null 2>&1; then useradd --system --no-create-home --shell /sbin/nologin "$USERNAME"; fi
done
chmod 0711 "$ROOT/shared"
install -d -m 0711 "$ROOT/shared/business"
install -d -m 0700 -o yitong-gateway -g yitong-gateway "$ROOT/shared/gateway"
for ID in bank-acceptance small-loan; do
  install -d -m 0700 -o "yitong-$ID" -g "yitong-$ID" "$ROOT/shared/business/$ID" "$ROOT/shared/business/$ID/private" "$ROOT/shared/business/$ID/data"
done
"$PYTHON" - "$ROOT" <<'PY'
from pathlib import Path
import os,pwd,shutil,sys
root=Path(sys.argv[1]);stage=root/'shared/r3-staging'
for rel in ['gateway/settings.json','gateway/tls-server-cert.pem','gateway/tls-server-key.pem',
            'private/settings-r3.json','private/acceptance-data-token.txt']:
    dest=root/'shared'/rel;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(stage/rel,dest);dest.chmod(0o600)
for ident in ['bank-acceptance','small-loan']:
    for file in (stage/'business'/ident).rglob('*'):
        if file.is_file():
            dest=root/'shared/business'/ident/file.relative_to(stage/'business'/ident)
            dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(file,dest);dest.chmod(0o600)
source=stage/'originals';dest=root/'shared/originals'
if dest.exists():raise SystemExit('Originals already present; preserve explicit source')
shutil.copytree(source,dest)
for folder,dirs,names in os.walk(dest):
    Path(folder).chmod(0o700)
    for name in names:(Path(folder)/name).chmod(0o600)
for folder,username in [(root/'shared/gateway','yitong-gateway'),(root/'shared/originals','yitong-uap'),
                        (root/'shared/business/bank-acceptance','yitong-bank-acceptance'),
                        (root/'shared/business/small-loan','yitong-small-loan')]:
    user=pwd.getpwnam(username)
    for parent,dirs,names in os.walk(folder):
        os.chown(parent,user.pw_uid,user.pw_gid)
        for name in names:os.chown(Path(parent)/name,user.pw_uid,user.pw_gid)
for rel in ['private/settings-r3.json','private/acceptance-data-token.txt']:
    user=pwd.getpwnam('yitong-uap');os.chown(root/'shared'/rel,user.pw_uid,user.pw_gid)
PY
systemctl stop yitong-agent-api.service
cp -a "$ROOT/shared/private/settings-r3.json" "$ROOT/shared/private/settings.json"
"$PYTHON" - "$ROOT" "$SOURCE" <<'PY'
from pathlib import Path
import os,sys
root,source=map(Path,sys.argv[1:])
if not source.resolve().is_relative_to((root/'releases').resolve()):raise SystemExit('Invalid release target')
pointer=root/'current-r3.partial-link'
if pointer.exists() or pointer.is_symlink():raise SystemExit('Unexpected switch checkpoint')
pointer.symlink_to(source)
os.replace(pointer,root/'current')
PY
install -m 0644 "$SOURCE/server/yitong-agent-api.service" /etc/systemd/system/yitong-agent-api.service
install -m 0644 "$SOURCE/server/yitong-agent-gateway.service" /etc/systemd/system/yitong-agent-gateway.service
install -m 0644 "$SOURCE/server/yitong-bank@.service" /etc/systemd/system/yitong-bank@.service
systemctl daemon-reload
systemctl start yitong-agent-api.service
systemctl enable yitong-agent-gateway.service yitong-bank@bank-acceptance.service yitong-bank@small-loan.service
systemctl start yitong-bank@bank-acceptance.service yitong-bank@small-loan.service yitong-agent-gateway.service
printf 'R3_STARTED_BACKUP=%s\n' "$BACKUP"
