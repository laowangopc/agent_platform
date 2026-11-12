"""Upgrade the owned UAP API only. No gateway, product, or business service mutations."""
import json

from deploy_product_support import WORK, prepare
from deploy_server import upload
from shared_host_deploy import audit, connect, run, stamp, write


INSTALL = r'''set -euo pipefail
umask 077
ROOT=/opt/yitong-uap
RELEASE=__RELEASE__
test -d "$ROOT/current"
test ! -e "$ROOT/releases/$RELEASE"
python3 - "$ROOT" "$RELEASE" <<'PY'
import hashlib,json,os,pathlib,sys,tarfile,urllib.request
root=pathlib.Path(sys.argv[1]);release=sys.argv[2]
token=(root/'shared/private/admin-token.txt').read_text().strip()
req=urllib.request.Request('http://127.0.0.1:18095/api/admin/runs',headers={'Authorization':'Bearer '+token})
with urllib.request.urlopen(req,timeout=10) as response:runs=json.load(response)
if any(row['status'] in {'CREATED','RUNNING'} for row in runs):raise SystemExit('Active API runs; preserve service')
archive=root/'incoming'/(release+'.tar.gz')
if hashlib.sha256(archive.read_bytes()).hexdigest()!='__SOURCE_SHA__':raise SystemExit('Archive digest mismatch')
dest=root/'releases'/release;dest.mkdir(mode=0o755)
with tarfile.open(archive) as package:
 record=json.load(package.extractfile('RELEASE.json'));entries={row['path']:row for row in record['files']};seen=set()
 for member in package.getmembers():
  rel=pathlib.PurePosixPath(member.name)
  if not member.isfile() or rel.is_absolute() or '..' in rel.parts or chr(92) in member.name or member.name in seen:raise SystemExit('Unsafe source member')
  seen.add(member.name);raw=package.extractfile(member).read()
  if member.name!='RELEASE.json':
   expected=entries[member.name]
   if len(raw)!=expected['bytes'] or hashlib.sha256(raw).hexdigest()!=expected['sha256']:raise SystemExit('Member digest mismatch')
  target=dest.joinpath(*rel.parts);target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(raw);target.chmod(0o644)
 if seen!=set(entries)|{'RELEASE.json'}:raise SystemExit('Incomplete source')
for folder,_,_ in os.walk(dest):pathlib.Path(folder).chmod(0o755)
PY
BACKUP="$ROOT/shared/backups/$RELEASE-api-only"
install -d -m 0700 "$BACKUP"
cp -a /etc/systemd/system/yitong-uap-api.service "$BACKUP/api.service"
systemctl stop yitong-uap-api.service
rollback() {
 status=$?
 if test "$status" -ne 0; then
  systemctl stop yitong-uap-api.service || true
  cp -a "$BACKUP/api.service" /etc/systemd/system/yitong-uap-api.service
  python3 - "$ROOT" "$BACKUP" <<'PY'
import pathlib,sqlite3,sys
root=pathlib.Path(sys.argv[1]);backup=pathlib.Path(sys.argv[2])
if (backup/'state.sqlite3').exists():
 source=sqlite3.connect(backup/'state.sqlite3');target=sqlite3.connect(root/'shared/data/state.sqlite3');source.backup(target);target.close();source.close()
PY
  systemctl daemon-reload
  systemctl start yitong-uap-api.service
  echo UAP_API_ONLY_ROLLBACK_ATTEMPTED >&2
 fi
 exit "$status"
}
trap rollback EXIT
python3 - "$ROOT" "$RELEASE" "$BACKUP" <<'PY'
import pathlib,re,sqlite3,sys
root=pathlib.Path(sys.argv[1]);release=sys.argv[2];backup=pathlib.Path(sys.argv[3])
source=sqlite3.connect(root/'shared/data/state.sqlite3');target=sqlite3.connect(backup/'state.sqlite3');source.backup(target);target.close();source.close()
unit=pathlib.Path('/etc/systemd/system/yitong-uap-api.service')
raw=re.sub(r'^WorkingDirectory=.*$',lambda _: 'WorkingDirectory='+str(root/'releases'/release/'source'),unit.read_text(),flags=re.M)
if '-m server.product_app' not in raw:raise SystemExit('Unexpected API entrypoint')
unit.write_text(raw);unit.chmod(0o644)
PY
systemd-analyze verify /etc/systemd/system/yitong-uap-api.service
systemctl daemon-reload
systemctl start yitong-uap-api.service
python3 - <<'PY'
import json,time,urllib.request
for _ in range(35):
 try:
  with urllib.request.urlopen('http://127.0.0.1:18095/readyz',timeout=2) as response:ready=json.load(response)
  if ready.get('release')=='__RELEASE__':break
 except Exception:pass
 time.sleep(1)
else:raise SystemExit('New API did not become ready')
print(json.dumps(ready))
PY
trap - EXIT
'''


def main():
    pointer = WORK / 'current-release.txt'
    previous = pointer.read_text(encoding='utf-8').strip()
    release, folder, manifest = prepare()
    ssh = connect()
    before = audit(ssh)
    write(folder / 'api-only-host-before.json', before)
    receipt = {'release': release, 'previousRelease': previous, 'scope': 'UAP_API_ONLY',
               'status': 'NOT_STARTED', 'gatewayChangedOrRestarted': False, 'businessServicesModified': False}
    try:
        with ssh.open_sftp() as sftp:
            upload(ssh, sftp, folder / 'source.tar.gz', '/opt/yitong-uap/incoming/' + release + '.tar.gz', manifest['archiveSha256'])
        script = INSTALL.replace('__RELEASE__', release).replace('__SOURCE_SHA__', manifest['archiveSha256'])
        result = run(ssh, script, sudo=True, timeout=90)
        receipt['installation'] = result
        receipt['status'] = 'DEPLOYED_REQUIRES_REAL_ACCEPTANCE' if result['exitCode'] == 0 else 'FAILED_ROLLBACK_ATTEMPTED'
        if result['exitCode']:
            pointer.write_text(previous, encoding='utf-8')
    except Exception as error:
        receipt.update(status='FAILED_REQUIRES_RUNTIME_CHECK', errorType=type(error).__name__)
        pointer.write_text(previous, encoding='utf-8')
    finally:
        after = audit(ssh)
        write(folder / 'api-only-host-after.json', after)
        receipt['protectedContainerMetadataUnchanged'] = before['containers'] == after['containers']
        receipt['protectedGatewayConfigDigestsUnchanged'] = before['configs'] == after['configs']
        receipt['protectedContainerCount'] = len(before['containers'])
        write(folder / ('api-only-install-' + stamp() + '.json'), receipt)
        ssh.close()
    print(json.dumps({key: value for key, value in receipt.items() if key != 'installation'}, ensure_ascii=False))
    return 0 if receipt['status'] == 'DEPLOYED_REQUIRES_REAL_ACCEPTANCE' else 1


if __name__ == '__main__':
    raise SystemExit(main())
