#!/usr/bin/env bash
set -euo pipefail
umask 077

ROOT=/opt/yitong-uap
PREVIOUS=20261103T155606Z-r3
RELEASE_PACKAGE="$ROOT/incoming/gap-r3.1-release.tar.gz"
PRIVATE_PACKAGE="$ROOT/incoming/gap-r3.1-private.tar.gz"
PYTHON="$ROOT/runtime/venv/bin/python"
test ! -L "$ROOT"
test -L "$ROOT/current"
test "$(readlink -f "$ROOT/current")" = "$ROOT/releases/$PREVIOUS/source"
test -s "$RELEASE_PACKAGE"
test -s "$PRIVATE_PACKAGE"

STAMP=$(date -u +%Y%m%dT%H%M%SZ)
BACKUP="$ROOT/shared/backups/$STAMP-before-r3.1"
STAGING="$ROOT/shared/staging-$STAMP-r3.1"
install -d -m 0700 "$BACKUP"
install -d -m 0700 "$STAGING"
cp -a "$ROOT/shared/private/settings.json" "$BACKUP/api-settings.json"
cp -a "$ROOT/shared/gateway" "$BACKUP/gateway"
cp -a "$ROOT/shared/business/bank-acceptance/private" "$BACKUP/bank-acceptance-private"
cp -a "$ROOT/shared/business/small-loan/private" "$BACKUP/small-loan-private"
cp -a /etc/systemd/system/yitong-agent-api.service "$BACKUP/yitong-agent-api.service"
cp -a /etc/systemd/system/yitong-agent-gateway.service "$BACKUP/yitong-agent-gateway.service"
cp -a /etc/systemd/system/yitong-bank@.service "$BACKUP/yitong-bank@.service"

"$PYTHON" - "$ROOT" "$BACKUP" <<'PY'
from pathlib import Path
import json, sqlite3, sys

root, backup = map(Path, sys.argv[1:])
databases = {
    'platform-state.sqlite3': root / 'shared/data/state.sqlite3',
    'bank-acceptance.sqlite3': root / 'shared/business/bank-acceptance/data/business.sqlite3',
    'small-loan.sqlite3': root / 'shared/business/small-loan/data/business.sqlite3',
}
for name, source_path in databases.items():
    if not source_path.is_file():
        raise SystemExit('Expected live database is missing: ' + name)
    source = sqlite3.connect(str(source_path), timeout=30)
    destination = sqlite3.connect(str(backup / name))
    try:
        source.backup(destination)
    finally:
        destination.close()
        source.close()
(backup / 'ROLLBACK.json').write_text(json.dumps({
    'previousRelease': '20261103T155606Z-r3',
    'settings': str(backup / 'api-settings.json'),
    'gatewayPrivateFiles': str(backup / 'gateway'),
    'businessPrivateFiles': [str(backup / 'bank-acceptance-private'), str(backup / 'small-loan-private')],
    'systemdUnits': [str(backup / name) for name in ('yitong-agent-api.service',
        'yitong-agent-gateway.service', 'yitong-bank@.service')],
    'databases': {name: str(backup / name) for name in databases},
    'rollback': 'Stop new services, restore the previous source pointer, settings, private files and units, then start the previous services. Restore a database only after preserving any new evidence and deciding whether to discard post-upgrade writes.'
}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
PY

SERVICES_STOPPED=0
DEPLOY_COMPLETE=0
rollback_on_failure() {
  status=$?
  if [ "$status" -ne 0 ] && [ "$SERVICES_STOPPED" -eq 1 ] && [ "$DEPLOY_COMPLETE" -eq 0 ]; then
    set +e
    systemctl stop yitong-agent-gateway.service yitong-bank@bank-acceptance.service yitong-bank@small-loan.service yitong-agent-api.service
    if [ "$(readlink -f "$ROOT/current")" != "$ROOT/releases/$PREVIOUS/source" ]; then
      "$PYTHON" - "$ROOT" "$PREVIOUS" <<'PY'
from pathlib import Path
import os, sys
root = Path(sys.argv[1])
pointer = root / 'current-r31-rollback-link'
if pointer.exists() or pointer.is_symlink():
    raise SystemExit('Rollback pointer exists; preserve it and inspect manually')
pointer.symlink_to(root / 'releases' / sys.argv[2] / 'source')
os.replace(pointer, root / 'current')
PY
    fi
    cp -a "$BACKUP/api-settings.json" "$ROOT/shared/private/settings.json"
    cp -a "$BACKUP/gateway/." "$ROOT/shared/gateway/"
    cp -a "$BACKUP/bank-acceptance-private/." "$ROOT/shared/business/bank-acceptance/private/"
    cp -a "$BACKUP/small-loan-private/." "$ROOT/shared/business/small-loan/private/"
    install -m 0644 "$BACKUP/yitong-agent-api.service" /etc/systemd/system/yitong-agent-api.service
    install -m 0644 "$BACKUP/yitong-agent-gateway.service" /etc/systemd/system/yitong-agent-gateway.service
    install -m 0644 "$BACKUP/yitong-bank@.service" /etc/systemd/system/yitong-bank@.service
    chown -R yitong-gateway:yitong-gateway "$ROOT/shared/gateway"
    chown -R yitong-bank-acceptance:yitong-bank-acceptance "$ROOT/shared/business/bank-acceptance"
    chown -R yitong-small-loan:yitong-small-loan "$ROOT/shared/business/small-loan"
    chown yitong-uap:yitong-uap "$ROOT/shared/private/settings.json"
    systemctl daemon-reload
    systemctl start yitong-agent-api.service
    systemctl start yitong-bank@bank-acceptance.service yitong-bank@small-loan.service yitong-agent-gateway.service
    printf 'R3_1_FAILED_ROLLBACK_ATTEMPTED_BACKUP=%s\n' "$BACKUP" >&2
  fi
  exit "$status"
}
trap rollback_on_failure EXIT

SERVICES_STOPPED=1
systemctl stop yitong-agent-gateway.service yitong-bank@bank-acceptance.service yitong-bank@small-loan.service yitong-agent-api.service

"$PYTHON" - "$ROOT" "$RELEASE_PACKAGE" "$PRIVATE_PACKAGE" "$STAGING" <<'PY'
from pathlib import Path
import hashlib, json, os, shutil, sys, tarfile

root, release_archive, private_archive, staging = map(Path, sys.argv[1:])
with tarfile.open(release_archive, 'r:gz') as package:
    record = json.loads(package.extractfile('RELEASE.json').read())
    release = record['release']
    if record.get('previousRelease') != '20261103T155606Z-r3' or not release.endswith('-r3.1'):
        raise SystemExit('Unexpected release transition')
    release_dir = root / 'releases' / release
    if release_dir.exists():
        raise SystemExit('Release exists; no overwrite')
    release_dir.mkdir()
    members = {item.name: item for item in package.getmembers()}
    for entry in record['files']:
        relative = Path(entry['path'])
        member = members.get(entry['path'])
        if (relative.is_absolute() or '..' in relative.parts or member is None or
                not member.isfile()):
            raise SystemExit('Invalid release member')
        raw = package.extractfile(member).read()
        if len(raw) != entry['bytes'] or hashlib.sha256(raw).hexdigest() != entry['sha256']:
            raise SystemExit('Release hash mismatch')
        destination = release_dir / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(raw)
        destination.chmod(0o644)
    (release_dir / 'RELEASE.json').write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
    for folder, _, _ in os.walk(release_dir):
        Path(folder).chmod(0o755)

private_stage = staging / 'private'
private_stage.mkdir(mode=0o700)
with tarfile.open(private_archive, 'r:gz') as package:
    for member in package.getmembers():
        relative = Path(member.name)
        if not member.isfile() or relative.is_absolute() or '..' in relative.parts:
            raise SystemExit('Invalid private archive member')
        destination = private_stage / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(package.extractfile(member).read())
        destination.chmod(0o600)

passwords = []
for ident in ('bank-acceptance', 'small-loan'):
    password = (private_stage / 'business' / ident / 'private/admin-password.txt').read_text().strip()
    if len(password) < 24 or any(char.isspace() for char in password):
        raise SystemExit('Invalid per-instance administrator credential')
    passwords.append(password)
if passwords[0] == passwords[1]:
    raise SystemExit('Business administrator credentials are not distinct')

def tree_digest(folder):
    digest = hashlib.sha256()
    for path in sorted(item for item in folder.rglob('*') if item.is_file()):
        digest.update(path.relative_to(folder).as_posix().encode() + b'\0')
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()

source_originals = private_stage / 'originals'
target_originals = root / 'shared/originals'
if target_originals.exists():
    if tree_digest(source_originals) != tree_digest(target_originals):
        raise SystemExit('Existing originals differ; preserve and inspect before upgrade')
else:
    shutil.copytree(source_originals, target_originals)

for relative in ('gateway/settings.json', 'gateway/tls-server-cert.pem', 'gateway/tls-server-key.pem',
                 'private/settings-r3.json', 'private/acceptance-data-token.txt'):
    source = private_stage / relative
    destination = root / 'shared' / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
    destination.chmod(0o600)

for ident in ('bank-acceptance', 'small-loan'):
    source = private_stage / 'business' / ident
    destination = root / 'shared/business' / ident
    for path in source.rglob('*'):
        if path.is_file():
            target = destination / path.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
            target.chmod(0o600)
print(json.dumps({'release': release, 'verifiedFiles': len(record['files']),
                  'privateFilesStaged': sum(1 for item in private_stage.rglob('*') if item.is_file()),
                  'adminPasswordsDistinct': True}))
PY

RELEASE=$("$PYTHON" -c 'import json,sys,tarfile; package=tarfile.open(sys.argv[1],"r:gz"); print(json.load(package.extractfile("RELEASE.json"))["release"])' "$RELEASE_PACKAGE")
SOURCE="$ROOT/releases/$RELEASE/source"
"$PYTHON" -m pip install --no-index --require-hashes \
  --find-links "$ROOT/releases/$RELEASE/wheelhouse" -r "$SOURCE/server/requirements-linux.lock"
find "$ROOT/runtime/venv" -type d -exec chmod 0755 {} +
find "$ROOT/runtime/venv" -type f -exec chmod a+r {} +

for USERNAME in yitong-uap yitong-gateway yitong-bank-acceptance yitong-small-loan; do
  id "$USERNAME" >/dev/null 2>&1 || { echo "Missing service identity: $USERNAME" >&2; exit 1; }
done
install -d -m 0711 "$ROOT/shared" "$ROOT/shared/business"
install -d -m 0700 -o yitong-gateway -g yitong-gateway "$ROOT/shared/gateway"
for ID in bank-acceptance small-loan; do
  install -d -m 0700 -o "yitong-$ID" -g "yitong-$ID" "$ROOT/shared/business/$ID" "$ROOT/shared/business/$ID/private" "$ROOT/shared/business/$ID/data"
done
chown yitong-uap:yitong-uap "$ROOT/shared/private/settings-r3.json" "$ROOT/shared/private/acceptance-data-token.txt"
mv -f "$ROOT/shared/private/settings-r3.json" "$ROOT/shared/private/settings.json"
chown -R yitong-gateway:yitong-gateway "$ROOT/shared/gateway"
chown -R yitong-uap:yitong-uap "$ROOT/shared/originals"
chown -R yitong-bank-acceptance:yitong-bank-acceptance "$ROOT/shared/business/bank-acceptance"
chown -R yitong-small-loan:yitong-small-loan "$ROOT/shared/business/small-loan"

"$PYTHON" - "$ROOT" "$SOURCE" "$PREVIOUS" <<'PY'
from pathlib import Path
import json, os, sys
root, source = map(Path, sys.argv[1:3])
previous = sys.argv[3]
if not source.resolve().is_relative_to((root / 'releases').resolve()):
    raise SystemExit('Invalid release target')
if (root / 'current').resolve() != (root / 'releases' / previous / 'source').resolve():
    raise SystemExit('Current release changed before activation')
pointer = root / 'current-r31.partial-link'
if pointer.exists() or pointer.is_symlink():
    raise SystemExit('Unexpected switch checkpoint')
pointer.symlink_to(source)
os.replace(pointer, root / 'current')
PY

install -m 0644 "$SOURCE/server/yitong-agent-api.service" /etc/systemd/system/yitong-agent-api.service
install -m 0644 "$SOURCE/server/yitong-agent-gateway.service" /etc/systemd/system/yitong-agent-gateway.service
install -m 0644 "$SOURCE/server/yitong-bank@.service" /etc/systemd/system/yitong-bank@.service
systemctl daemon-reload
systemctl start yitong-agent-api.service
systemctl start yitong-bank@bank-acceptance.service yitong-bank@small-loan.service yitong-agent-gateway.service
for SERVICE in yitong-agent-api.service yitong-agent-gateway.service yitong-bank@bank-acceptance.service yitong-bank@small-loan.service; do
  systemctl is-active "$SERVICE"
done
systemctl enable yitong-agent-api.service yitong-agent-gateway.service yitong-bank@bank-acceptance.service yitong-bank@small-loan.service
DEPLOY_COMPLETE=1
trap - EXIT
printf 'R3_1_STARTED_BACKUP=%s\n' "$BACKUP"
