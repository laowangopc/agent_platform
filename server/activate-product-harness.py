"""Move only the UAP legacy product API onto the new platform source and locked Harness SDK."""
import pathlib,json,subprocess,sys,datetime,sqlite3,shutil,hashlib,os
root=pathlib.Path('/opt/yitong-uap/full');source=pathlib.Path(sys.argv[1]).resolve(strict=True)
assert source.is_relative_to(root/'releases') and source.name.endswith('-harness-v1')
assert 'COMPATIBILITY_PASS' in (root/'incoming/followup-compatibility-status.log').read_text()
unit=pathlib.Path('/etc/systemd/system/yitong-uap-api.service');original=unit.read_text()
assert 'server.product_app' in original
date=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ');backup=root/'shared/private'/('product-harness-before-'+date);backup.mkdir(mode=0o700)
shutil.copyfile(unit,backup/unit.name)
data=pathlib.Path('/opt/yitong-uap/shared/data');databases=[]
for p in data.rglob('*.sqlite3'):
 assert not p.is_symlink() and p.resolve().is_relative_to(data)
 target=backup/'sqlite'/p.relative_to(data);target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
 with sqlite3.connect('file:'+str(p)+'?mode=ro',uri=True) as src,sqlite3.connect(target) as dst:src.backup(dst)
 target.chmod(0o600);databases.append({'path':str(target),'sha256':hashlib.sha256(target.read_bytes()).hexdigest()})
release_file=root/'shared'/('api-release-'+source.name+'.json')
sys.path.insert(0,str(source/'tools'))
from verify_source import verify
verified=verify()
if verified['status']!='PASS':raise RuntimeError('Platform source manifest mismatch')
release_file.write_text(json.dumps({'release':source.name,'sourceSha256':verified['sourceSha256']})+'\n')
variables={'UAP_HARNESS_NODE':str(root/'toolchain/node-v24.11.1-linux-x64/bin/node'),'UAP_DSH_ROOT':str(root/'runtime/dsh'),
 'UAP_API_RELEASE_FILE':str(release_file),'UAP_PRODUCT_HARNESS_ENABLED':'true'}
lines=[]
for line in original.splitlines():
 if line.startswith('WorkingDirectory='):line='WorkingDirectory='+str(source)
 if line.startswith('Environment=') and line.split('=',2)[1] in variables:continue
 if line=='[Install]':lines.extend('Environment='+key+'='+value for key,value in variables.items());lines.append('')
 lines.append(line)
def command(*args):return subprocess.check_output(args,text=True)
try:
 # Existing owned API environment remains in place; only explicit Node/SDK paths are added.
 command('/opt/yitong-uap/runtime/venv/bin/python','-c','import fastapi,httpx,uvicorn,jsonschema')
 unit.write_text('\n'.join(lines)+'\n');command('systemctl','daemon-reload');command('systemctl','restart',unit.name);command('systemctl','is-active',unit.name)
except BaseException:
 unit.write_text(original);command('systemctl','daemon-reload');command('systemctl','restart',unit.name);raise
receipt={'status':'ACTIVATED_REQUIRES_REAL_MODELS','service':unit.name,'source':str(source),'backup':str(backup),'onlineDatabaseBackups':databases,
 'sdkChanged':False,'legacyAddressesChanged':False,'businessServicesChanged':False,'apiReleaseMetadata':str(release_file)}
(root/'shared/product-harness-release.json').write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt))
