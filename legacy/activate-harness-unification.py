"""Activate only this platform's new release; keep the prior sealed release untouched."""
import datetime,hashlib,json,pathlib,shutil,subprocess,sys
ROOT=pathlib.Path('/opt/yitong-uap/full');SOURCE=pathlib.Path(sys.argv[1]).resolve(strict=True)
if not SOURCE.is_relative_to(ROOT/'releases') or not SOURCE.name.endswith('-harness-v1'):raise RuntimeError('Unexpected release scope')
if 'HARNESS_BUILD_PASS' not in (ROOT/'incoming/harness-build.log').read_text():raise RuntimeError('Current full release checks must pass before activation')
date=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ');backup=ROOT/'shared/private'/('harness-upgrade-'+date);backup.mkdir(mode=0o700)
names=['yitong-uap-full-core.service','yitong-uap-full-worker.service','yitong-uap-full-dsh.service','yitong-uap-design-browser.service']
for name in names:shutil.copyfile(pathlib.Path('/etc/systemd/system')/name,backup/name)
private=ROOT/'shared/private'
for name in ['full.env','design-browser.env']:
 shutil.copyfile(private/name,backup/name);(backup/name).chmod(0o600)
gateway=pathlib.Path('/opt/yitong-uap/shared/gateway/compose.yaml');shutil.copyfile(gateway,backup/'gateway-compose.json')
def command(*args):return subprocess.check_output(args,text=True)
try:
 # Existing activation performs the owned online DB backup, Core/Worker and Studio
 # mount changes. Its old-release rollback remains available as additional evidence.
 activated=json.loads(command('/usr/bin/python3',str(SOURCE/'server/activate-design-plugin.py'),str(SOURCE)))
 env=private/'full.env';values=env.read_text().splitlines();values=[l for l in values if not l.startswith('UAP_HARNESS_NODE=')]
 values.append('UAP_HARNESS_NODE='+str(ROOT/'toolchain/node-v24.11.1-linux-x64/bin/node'));env.write_text('\n'.join(values)+'\n');env.chmod(0o600)
 unit=pathlib.Path('/etc/systemd/system/yitong-uap-full-dsh.service');text=unit.read_text();lines=[]
 for line in text.splitlines():
  if line.startswith('WorkingDirectory='):line='WorkingDirectory='+str(SOURCE/'platform/collaboration')
  if line.startswith('ExecStart='):line=line.rsplit(' ',1)[0]+' '+str(SOURCE/'platform/collaboration/host.mjs')
  lines.append(line)
 unit.write_text('\n'.join(lines)+'\n');command('systemctl','daemon-reload');command('systemctl','restart','yitong-uap-full-worker.service','yitong-uap-full-dsh.service')
 command('systemctl','is-active',*names)
except BaseException:
 for name in names:shutil.copyfile(backup/name,pathlib.Path('/etc/systemd/system')/name)
 for name in ['full.env','design-browser.env']:shutil.copyfile(backup/name,private/name)
 shutil.copyfile(backup/'gateway-compose.json',gateway)
 command('systemctl','daemon-reload');command('systemctl','restart',*names)
 inspect=json.loads(command('docker','inspect','yitong-uap-gateway'))[0];project=inspect['Config']['Labels']['com.docker.compose.project']
 command('docker','compose','-p',project,'-f',str(gateway),'up','-d','--no-deps','--pull','never','gateway')
 raise
receipt={'status':'ACTIVATED_REQUIRES_REAL_ACCEPTANCE','source':str(SOURCE),'rollbackBackup':str(backup),'baseActivationBackup':activated['backup'],
 'changedServices':names+['yitong-uap-gateway'],'sdkChanged':False,'productStudioOrOtherBusinessChanged':False,
 'dependencyLockSha256':hashlib.sha256((ROOT/'runtime/dsh/package-lock.json').read_bytes()).hexdigest()}
(ROOT/'shared/harness-release.json').write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt))
