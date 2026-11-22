"""Upgrade only UAP API/gateway; leave existing bank source pointer and services fixed."""
from datetime import datetime,timedelta,timezone
import hashlib
import io
import json
import os
from pathlib import Path
import tarfile
from cryptography import x509
from cryptography.hazmat.primitives import serialization,hashes
from cryptography.x509.oid import ExtendedKeyUsageOID
from shared_host_deploy import PROJECT,RUNTIME,PRIVATE,connect,run,audit,write,stamp,add
from deploy_server import upload

WORK=RUNTIME/'product-studio-integration'

def prepare():
    from verify_source import verify
    verification=verify()
    if verification['status']!='PASS':raise ValueError('Product source manifest mismatch')
    release=stamp()+'-product-r1';folder=WORK/release;folder.mkdir()
    secret_dir=RUNTIME/'private/product-studio';secret_dir.mkdir(exist_ok=True)
    original_ca=x509.load_pem_x509_certificate((PROJECT/'legacy/certs/124.221.210.78-ca.pem').read_bytes())
    ca_key=serialization.load_pem_private_key((PRIVATE/'tls-ca-key.pem').read_bytes(),password=None)
    old_manifest=json.loads((RUNTIME/'shared-host-12422121078'/(RUNTIME/'shared-host-12422121078/current-release.txt').read_text().strip()/'DEPLOYMENT.json').read_text())
    old_archive=Path(old_manifest['privateArchive'])
    if hashlib.sha256(old_archive.read_bytes()).hexdigest()!=old_manifest['privateSha256']:raise ValueError('Original key archive SHA mismatch')
    with tarfile.open(old_archive) as old:
        key=serialization.load_pem_private_key(old.extractfile('gateway/tls-server-key.pem').read(),password=None)
        leaf=x509.load_pem_x509_certificate(old.extractfile('gateway/tls-server-cert.pem').read())
    now=datetime.now(timezone.utc)
    ca=(x509.CertificateBuilder().subject_name(original_ca.subject).issuer_name(original_ca.subject).public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=10)).not_valid_after(now+timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True,path_length=0),True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()),False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),False)
        .add_extension(x509.KeyUsage(digital_signature=True,content_commitment=False,key_encipherment=False,data_encipherment=False,
            key_agreement=False,key_cert_sign=True,crl_sign=True,encipher_only=None,decipher_only=None),True).sign(ca_key,hashes.SHA256()))
    leaf=(x509.CertificateBuilder().subject_name(leaf.subject).issuer_name(ca.subject).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=10)).not_valid_after(now+timedelta(days=365))
        .add_extension(leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value,False)
        .add_extension(x509.BasicConstraints(ca=False,path_length=None),True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()),False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),False)
        .add_extension(x509.KeyUsage(digital_signature=True,content_commitment=False,key_encipherment=True,data_encipherment=False,
            key_agreement=False,key_cert_sign=False,crl_sign=False,encipher_only=None,decipher_only=None),True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),False).sign(ca_key,hashes.SHA256()))
    ca_raw=ca.public_bytes(serialization.Encoding.PEM)
    ca_path=PROJECT/'legacy/certs/124.221.210.78-product-ca.pem'
    existing_private=None
    if ca_path.exists():
        current=(WORK/'current-release.txt').read_text().strip()
        previous=json.loads((WORK/current/'DEPLOYMENT.json').read_text())
        existing_private=Path(previous['privateArchive'])
        if hashlib.sha256(existing_private.read_bytes()).hexdigest()!=previous['privateSha256']:raise ValueError('Previous strict certificate input changed')
        ca_raw=ca_path.read_bytes()
    else:ca_path.write_bytes(ca_raw)
    private_archive=secret_dir/(release+'-bootstrap.tar.gz')
    key_raw=key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption())
    policy={'egressMode':'direct-authorized','directAuthorizationRef':'user-decision-20261104-product-deepseek-direct'}
    with tarfile.open(private_archive,'w:gz') as out:
        if existing_private:
            with tarfile.open(existing_private) as prior:
                leaf_raw=prior.extractfile('tls-server-cert.pem').read()
                key_raw=prior.extractfile('tls-server-key.pem').read()
        else:leaf_raw=leaf.public_bytes(serialization.Encoding.PEM)+ca_raw
        add(out,'tls-server-cert.pem',leaf_raw,0o600)
        add(out,'tls-server-key.pem',key_raw,0o600)
        add(out,'product-studio-network.json',json.dumps(policy).encode(),0o600)
    private_archive.chmod(0o600)
    secrets_to_check=[(RUNTIME/'private/model-api-key.txt').read_bytes().strip(),(PRIVATE/'admin-token.txt').read_bytes().strip()]
    files=[]
    with tarfile.open(folder/'source.tar.gz','w:gz') as out:
        for directory,dirs,names in os.walk(PROJECT,followlinks=False):
            dirs[:]=sorted(n for n in dirs if n not in {'.git','__pycache__','.pytest_cache','node_modules'})
            for name in sorted(names):
                file=Path(directory)/name
                if name in {'SESSION-MANIFEST.json','ARCHIVE-RECEIPT.json','SERVER-ARCHIVE-RECEIPT.json'}:continue
                if file.is_symlink() or getattr(file.lstat(),'st_file_attributes',0)&0x400:raise ValueError('Linked source')
                raw=file.read_bytes()
                if any(secret and secret in raw for secret in secrets_to_check):raise ValueError('Secret in source')
                rel='source/'+file.relative_to(PROJECT).as_posix();add(out,rel,raw)
                files.append({'path':rel,'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()})
        for file in sorted((RUNTIME/'materials/wheelhouse').glob('*.whl')):
            raw=file.read_bytes();rel='materials-wheelhouse/'+file.name;add(out,rel,raw)
            files.append({'path':rel,'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()})
        record={'release':release,'sourceSha256':verification['sourceSha256'],'files':files,'scope':'UAP_API_ONLY_PRODUCT_STUDIO; bank source pointer unchanged'}
        add(out,'RELEASE.json',json.dumps(record,ensure_ascii=False,indent=2).encode())
    manifest={**{k:v for k,v in record.items() if k!='files'},'archiveSha256':hashlib.sha256((folder/'source.tar.gz').read_bytes()).hexdigest(),
        'privateSha256':hashlib.sha256(private_archive.read_bytes()).hexdigest(),'privateArchive':str(private_archive),
        'caFile':str(ca_path),'caSha256':hashlib.sha256(ca_raw).hexdigest()}
    write(folder/'DEPLOYMENT.json',manifest);write(folder/'RELEASE.json',record)
    (WORK/'current-release.txt').write_text(release)
    return release,folder,manifest

def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--new-api-release',action='store_true')
    args=parser.parse_args()
    WORK.mkdir(exist_ok=True)
    pointer=WORK/'current-release.txt'
    if pointer.exists() and not args.new_api_release:
        release=pointer.read_text().strip();folder=WORK/release;manifest=json.loads((folder/'DEPLOYMENT.json').read_text())
    else:release,folder,manifest=prepare()
    ssh=connect();before=audit(ssh);write(folder/'host-before.json',before)
    receipt={'release':release,'status':'NOT_STARTED','businessServicesModified':False}
    try:
        with ssh.open_sftp() as sftp:
            upload(ssh,sftp,folder/'source.tar.gz','/opt/yitong-uap/incoming/'+release+'.tar.gz',manifest['archiveSha256'])
            upload(ssh,sftp,Path(manifest['privateArchive']),'/opt/yitong-uap/incoming/'+release+'-private.tar.gz',manifest['privateSha256'])
        script=INSTALL.replace('__RELEASE__',release).replace('__SOURCE_SHA__',manifest['archiveSha256']).replace('__PRIVATE_SHA__',manifest['privateSha256'])
        receipt['installer']=run(ssh,script,sudo=True,timeout=120)
        receipt['status']='STARTED_REQUIRES_ACCEPTANCE' if receipt['installer']['exitCode']==0 else 'INSTALL_FAILED'
    except Exception as exc:receipt.update(status='FAILED',failureType=type(exc).__name__,message=str(exc))
    finally:
        after=audit(ssh);write(folder/'host-after.json',after)
        receipt['businessMetadataUnchanged']=before['containers']==after['containers'] and before['configs']==after['configs']
        write(folder/('install-'+stamp()+'.json'),receipt);ssh.close()
    print(json.dumps({k:v for k,v in receipt.items() if k!='installer'},ensure_ascii=False))
    return 0 if receipt['status'].startswith('STARTED') else 1

INSTALL=r'''set -euo pipefail
umask 077
ROOT=/opt/yitong-uap
RELEASE=__RELEASE__
test -d "$ROOT/current"
test ! -e "$ROOT/releases/$RELEASE"
python3 - "$ROOT" "$RELEASE" <<'PY'
import pathlib,json,hashlib,tarfile,sys,os,urllib.request
root=pathlib.Path(sys.argv[1]);release=sys.argv[2]
token=(root/'shared/private/admin-token.txt').read_text().strip()
req=urllib.request.Request('http://127.0.0.1:18095/api/admin/runs',headers={'Authorization':'Bearer '+token})
with urllib.request.urlopen(req,timeout=10) as response:runs=json.load(response)
if any(r['status'] in {'CREATED','RUNNING'} for r in runs):raise SystemExit('Active API runs; defer upgrade')
for name,expected in [(release+'.tar.gz','__SOURCE_SHA__'),(release+'-private.tar.gz','__PRIVATE_SHA__')]:
 if hashlib.sha256((root/'incoming'/name).read_bytes()).hexdigest()!=expected:raise SystemExit('Archive digest mismatch')
dest=root/'releases'/release;dest.mkdir(mode=0o755)
with tarfile.open(root/'incoming'/(release+'.tar.gz')) as package:
 record=json.load(package.extractfile('RELEASE.json'));entries={e['path']:e for e in record['files']}
 seen=set()
 for m in package.getmembers():
  rel=pathlib.PurePosixPath(m.name)
  if not m.isfile() or rel.is_absolute() or '..' in rel.parts or chr(92) in m.name or m.name in seen:raise SystemExit('Unsafe source member')
  seen.add(m.name);raw=package.extractfile(m).read()
  if m.name!='RELEASE.json':
   e=entries[m.name]
   if len(raw)!=e['bytes'] or hashlib.sha256(raw).hexdigest()!=e['sha256']:raise SystemExit('Source member digest mismatch')
  target=dest.joinpath(*rel.parts);target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(raw);target.chmod(0o644)
 if seen!=set(entries)|{'RELEASE.json'}:raise SystemExit('Incomplete source')
for folder,_,_ in os.walk(dest):pathlib.Path(folder).chmod(0o755)
PY
BACKUP="$ROOT/shared/backups/$RELEASE"
if test -f "$ROOT/releases/$RELEASE/source/server/materials-linux.lock"; then
 if test ! -d "$ROOT/runtime/materials-v1"; then
  "$ROOT/runtime/venv/bin/python" -m pip install --no-index --no-deps --require-hashes --disable-pip-version-check \
   --find-links "$ROOT/releases/$RELEASE/materials-wheelhouse" --target "$ROOT/runtime/materials-v1" \
   -r "$ROOT/releases/$RELEASE/source/server/materials-linux.lock"
  find "$ROOT/runtime/materials-v1" -type d -exec chmod 0755 {} +
  find "$ROOT/runtime/materials-v1" -type f -exec chmod a+r {} +
 fi
fi
install -d -m 0700 "$BACKUP"
cp -a /etc/systemd/system/yitong-uap-api.service "$BACKUP/api.service"
cp -a "$ROOT/shared/gateway/tls-server-cert.pem" "$BACKUP/tls-server-cert.pem"
cp -a "$ROOT/shared/gateway/tls-server-key.pem" "$BACKUP/tls-server-key.pem"
if test -e "$ROOT/shared/private/product-studio-network.json"; then cp -a "$ROOT/shared/private/product-studio-network.json" "$BACKUP/product-studio-network.json"; fi
systemctl stop yitong-uap-api.service
rollback() {
  status=$?
  if test "$status" -ne 0; then
    cp -a "$BACKUP/api.service" /etc/systemd/system/yitong-uap-api.service
    cp -a "$BACKUP/tls-server-cert.pem" "$ROOT/shared/gateway/tls-server-cert.pem"
    cp -a "$BACKUP/tls-server-key.pem" "$ROOT/shared/gateway/tls-server-key.pem"
    systemctl daemon-reload
    systemctl start yitong-uap-api.service
    docker restart yitong-uap-gateway >/dev/null
    echo UAP_API_ROLLBACK_ATTEMPTED >&2
  fi
  exit "$status"
}
trap rollback EXIT
python3 - "$ROOT" "$RELEASE" "$BACKUP" <<'PY'
import pathlib,json,tarfile,sys,os,sqlite3,re
root=pathlib.Path(sys.argv[1]);release=sys.argv[2];backup=pathlib.Path(sys.argv[3])
source=sqlite3.connect(root/'shared/data/state.sqlite3');dest=sqlite3.connect(backup/'state.sqlite3');source.backup(dest);dest.close();source.close()
with tarfile.open(root/'incoming'/(release+'-private.tar.gz')) as package:
 expected={'tls-server-cert.pem','tls-server-key.pem','product-studio-network.json'}
 if {m.name for m in package.getmembers()}!=expected or any(not m.isfile() for m in package.getmembers()):raise SystemExit('Unexpected private material')
 for m in package.getmembers():
  path=root/'shared'/('private' if m.name.endswith('.json') else 'gateway')/m.name
  owner='yitong-uap' if m.name.endswith('.json') else 'yitong-gateway'
  import pwd
  identity=pwd.getpwnam(owner)
  path.write_bytes(package.extractfile(m).read());path.chmod(0o600);os.chown(path,identity.pw_uid,identity.pw_gid)
unit=pathlib.Path('/etc/systemd/system/yitong-uap-api.service')
raw=re.sub(r'^WorkingDirectory=.*$',lambda _: 'WorkingDirectory='+str(root/'releases'/release/'source'),unit.read_text(),flags=re.M).replace('-m server.app','-m server.product_app')
if '-m server.product_app' not in raw or str(root/'releases'/release/'source') not in raw:raise SystemExit('Unexpected UAP unit checkpoint')
unit.write_text(raw);unit.chmod(0o644)
print(json.dumps({'apiSource':str(root/'releases'/release/'source'),'existingBankPointer':str((root/'current').resolve()),'sqliteBackup':str(backup/'state.sqlite3')}))
PY
systemd-analyze verify /etc/systemd/system/yitong-uap-api.service
systemctl daemon-reload
systemctl start yitong-uap-api.service
docker restart yitong-uap-gateway >/dev/null
python3 - <<'PY'
import time,json,urllib.request
for _ in range(35):
 try:
  with urllib.request.urlopen('http://127.0.0.1:18095/readyz',timeout=2) as r:
   ready=json.load(r)
   if ready['release']=='__RELEASE__':break
 except Exception:pass
 time.sleep(1)
else:raise SystemExit('New API did not become ready')
print(json.dumps(ready))
PY
trap - EXIT
printf 'PRODUCT_API_RELEASE_STARTED\n'
'''

if __name__=='__main__':raise SystemExit(main())
