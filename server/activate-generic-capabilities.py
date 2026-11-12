"""Reversible Worker/UI activation with verified SQLite snapshots; no shared business mutations."""
import pathlib,datetime,json,shutil,sqlite3,subprocess,sys
root=pathlib.Path('/opt/yitong-uap/full');source=pathlib.Path(sys.argv[1]).resolve(strict=True)
assert source.is_relative_to(root/'releases') and source.name.endswith('-generic-capabilities-v1')
assert 'GENERIC_CAPABILITIES_BUILD_PASS' in (root/'incoming/generic-build.log').read_text()
unit=pathlib.Path('/etc/systemd/system/yitong-uap-full-worker.service');gateway=pathlib.Path('/opt/yitong-uap/shared/gateway/compose.yaml')
backup=root/'shared/private/generic-upgrades'/datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ');backup.mkdir(parents=True,mode=0o700)
shutil.copyfile(unit,backup/'worker.service');shutil.copyfile(gateway,backup/'gateway-compose.json');(backup/'gateway-compose.json').chmod(0o600)
def command(*args):return subprocess.check_output(args,text=True)
snapshots=[]
for path in (root/'shared/data/worker').rglob('*.sqlite3'):
 assert not path.is_symlink();target=backup/'sqlite'/path.relative_to(root/'shared/data/worker');target.parent.mkdir(parents=True,exist_ok=True)
 with sqlite3.connect('file:'+str(path)+'?mode=ro',uri=True) as original,sqlite3.connect(target) as copy:original.backup(copy);assert copy.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
 target.chmod(0o600);snapshots.append(str(target))
assert snapshots
old=unit.read_text();lines=[]
for line in old.splitlines():
 if line.startswith('WorkingDirectory='):line='WorkingDirectory='+str(source/'platform/worker')
 if line.startswith('Environment=PYTHONPATH='):line='Environment=PYTHONPATH='+str(source/'platform/worker')
 lines.append(line)
container=json.loads(command('docker','inspect','yitong-uap-gateway'))[0];args=['docker','compose','-p',container['Config']['Labels']['com.docker.compose.project'],'-f',str(gateway)]
try:
 unit.write_text('\n'.join(lines)+'\n');command('systemctl','daemon-reload');command('systemctl','restart','yitong-uap-full-worker.service');command('systemctl','is-active','yitong-uap-full-worker.service')
 config=json.loads(gateway.read_text());mounts=[v for v in config['services']['gateway']['volumes'] if v.endswith(':/srv/platform:ro')];assert len(mounts)==1
 config['services']['gateway']['volumes']=[str(source/'platform/studio/dist')+':/srv/platform:ro' if v in mounts else v for v in config['services']['gateway']['volumes']]
 gateway.write_text(json.dumps(config,indent=2)+'\n');command(*args,'config','--quiet');command(*args,'up','-d','--no-deps','--pull','never','gateway')
except BaseException:
 shutil.copyfile(backup/'worker.service',unit);shutil.copyfile(backup/'gateway-compose.json',gateway);command('systemctl','daemon-reload');command('systemctl','restart','yitong-uap-full-worker.service');command(*args,'up','-d','--no-deps','--pull','never','gateway');raise
receipt={'status':'ACTIVATED_REQUIRES_ACCEPTANCE','source':str(source),'rollbackBackup':str(backup),'sqliteBackupsVerified':snapshots,'changedServices':['yitong-uap-full-worker.service','yitong-uap-gateway'],'coreIdentityLegacyAndBusinessChanged':False,'previousStaticMount':mounts[0]}
(root/'shared/generic-capabilities-release.json').write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt))
