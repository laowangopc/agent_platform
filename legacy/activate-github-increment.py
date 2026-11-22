"""Own Worker/Studio and one loopback, constrained tool broker only; preserve Core/identity/business services."""
import datetime,hashlib,json,os,pathlib,pwd,secrets,shutil,sqlite3,subprocess,sys,time,urllib.request
root=pathlib.Path('/opt/yitong-uap/full');source=pathlib.Path(sys.argv[1]).resolve(strict=True);runtime=root/'runtime/github-incremental-20261106-r2'
assert source.parent==root/'releases' and source.name.endswith('-curated-resources-v1')
assert 'CURATED_RESOURCES_BUILD_PASS' in (root/'incoming/curated-resources'/source.name/'build.log').read_text()
manifest=json.loads((runtime/'runtime-manifest.json').read_text());assert manifest['status']=='INSTALLED'
user=pwd.getpwnam('yitong-uap-full');jobs=root/'shared/data/resource-jobs';jobs.mkdir(mode=0o700,exist_ok=True);os.chown(jobs,user.pw_uid,user.pw_gid)
worker=pathlib.Path('/etc/systemd/system/yitong-uap-full-worker.service');gateway=pathlib.Path('/opt/yitong-uap/shared/gateway/compose.yaml');broker=pathlib.Path('/etc/systemd/system/yitong-uap-resource-tools.service');dropins=pathlib.Path('/etc/systemd/system/yitong-uap-full-worker.service.d');dropin=dropins/'curated-resources.conf';core=pathlib.Path('/etc/systemd/system/yitong-uap-full-core.service')
active=subprocess.check_output(['docker','exec','yitong-uap-full-live-postgres-1','psql','-U','uap_admin','-d','uap','-t','-A','-v','ON_ERROR_STOP=1','-c',"SELECT (SELECT count(*) FROM execution_jobs WHERE state='ACTIVE') + (SELECT count(*) FROM agent_runs WHERE status IN ('CREATED','RUNNING','WAITING_APPROVAL','CANCEL_REQUESTED'));"],text=True).strip();assert active=='0','Wait for all owned Core executions before activation'
backup=root/'shared/private'/('curated-resources-before-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ'));backup.mkdir(mode=0o700)
shutil.copyfile(worker,backup/'worker.service');shutil.copyfile(gateway,backup/'gateway-compose.json')
shutil.copyfile(core,backup/'core.service');core_dump=backup/'core-uap.dump'
with core_dump.open('wb') as f:subprocess.run(['docker','exec','yitong-uap-full-live-postgres-1','pg_dump','-U','uap_admin','-d','uap','-Fc'],stdout=f,check=True,timeout=45)
core_dump.chmod(0o600);toc=subprocess.run(['docker','exec','-i','yitong-uap-full-live-postgres-1','pg_restore','--list'],input=core_dump.read_bytes(),capture_output=True,check=True,timeout=20);assert b'agent_runs' in toc.stdout
jar_source=source/'platform/core/target/core-1.0.0.jar';jar_digest=hashlib.sha256(jar_source.read_bytes()).hexdigest();jar=root/'artifacts'/jar_digest/jar_source.name;jar.parent.mkdir(parents=True,exist_ok=True)
if not jar.exists():shutil.copyfile(jar_source,jar)
assert hashlib.sha256(jar.read_bytes()).hexdigest()==jar_digest
for p,name in [(broker,'broker.service'),(dropin,'worker-dropin.conf')]:
 if p.exists():shutil.copyfile(p,backup/name)
snapshots=[]
for path in (root/'shared/data/worker').rglob('*.sqlite3'):
 assert not path.is_symlink();target=backup/'sqlite'/path.relative_to(root/'shared/data/worker');target.parent.mkdir(parents=True,exist_ok=True)
 with sqlite3.connect('file:'+str(path)+'?mode=ro',uri=True) as original,sqlite3.connect(target) as copy:original.backup(copy);assert copy.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
 target.chmod(0o600);snapshots.append(str(target))
assert snapshots
env=root/'shared/private/curated-resources.env'
if env.exists():shutil.copyfile(env,backup/'curated-resources.env');token=next(line.split('=',1)[1] for line in env.read_text().splitlines() if line.startswith('UAP_RESOURCE_BROKER_TOKEN='))
else:token=secrets.token_hex(32)
settings={'UAP_RESOURCE_BASE_RUNTIME':str(root/'runtime/curated-20261106'),'UAP_CONTROLLED_RUNTIME':str(runtime),'UAP_RESOURCE_JOBS':str(jobs),'UAP_RESOURCE_TOOL_SOURCE':str(source/'server'),'UAP_RESOURCE_BROKER_TOKEN':token,'UAP_RESOURCE_BROKER':'http://127.0.0.1:19450','UAP_RESOURCE_IMAGE':manifest['image'],'UAP_RESOURCE_UID':str(user.pw_uid)+':'+str(user.pw_gid)}
env.write_text('\n'.join(k+'='+v for k,v in settings.items())+'\n');env.chmod(0o640);os.chown(env,0,user.pw_gid)
unit=f'''[Unit]
Description=Yitong UAP fixed resource tools broker
After=docker.service network-online.target
[Service]
Type=simple
User=root
EnvironmentFile={env}
ExecStart=/usr/bin/python3 -B {source}/server/resource_tool_broker.py
Restart=on-failure
RestartSec=4
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths={jobs} /run/docker.sock
MemoryMax=160M
CPUQuota=25%
TasksMax=64
[Install]
WantedBy=multi-user.target
'''
def cmd(*args):return subprocess.check_output(args,text=True,stderr=subprocess.PIPE,timeout=45)
original=worker.read_text();lines=[]
for line in original.splitlines():
 if line.startswith('WorkingDirectory='):line='WorkingDirectory='+str(source/'platform/worker')
 if line.startswith('Environment=PYTHONPATH='):line='Environment=PYTHONPATH='+str(source/'platform/worker')
 lines.append(line)
core_original=core.read_text();core_lines=[]
for line in core_original.splitlines():
 if line.startswith('WorkingDirectory='):line='WorkingDirectory='+str(source/'platform/core')
 if line.startswith('ExecStart='):line=line.split(' -jar ')[0]+' -jar '+str(jar)
 core_lines.append(line)
old=json.loads(gateway.read_text());mounts=[v for v in old['services']['gateway']['volumes'] if v.endswith(':/srv/platform:ro')];assert len(mounts)==1
container=json.loads(cmd('docker','inspect','yitong-uap-gateway'))[0];args=['docker','compose','-p',container['Config']['Labels']['com.docker.compose.project'],'-f',str(gateway)]
try:
 broker.write_text(unit);dropins.mkdir(exist_ok=True);dropin.write_text('[Service]\nEnvironmentFile='+str(env)+'\n');worker.write_text('\n'.join(lines)+'\n');core.write_text('\n'.join(core_lines)+'\n');cmd('systemctl','daemon-reload');cmd('systemctl','enable','yitong-uap-resource-tools.service');cmd('systemctl','restart','yitong-uap-resource-tools.service');cmd('systemctl','restart','yitong-uap-full-worker.service','yitong-uap-full-core.service');cmd('systemctl','is-active','yitong-uap-full-worker.service','yitong-uap-resource-tools.service','yitong-uap-full-core.service')
 for attempt in range(40):
  try:
   with urllib.request.urlopen('http://127.0.0.1:19443/api/health',timeout=2) as response:
    if response.status==200:break
  except Exception:time.sleep(.5)
 else:raise RuntimeError('Owned Core health did not recover')
 config=json.loads(gateway.read_text());config['services']['gateway']['volumes']=[str(source/'platform/studio/dist')+':/srv/platform:ro' if v in mounts else v for v in config['services']['gateway']['volumes']];gateway.write_text(json.dumps(config,indent=2)+'\n');cmd(*args,'config','--quiet');cmd(*args,'up','-d','--no-deps','--pull','never','gateway')
except BaseException:
 shutil.copyfile(backup/'worker.service',worker);shutil.copyfile(backup/'gateway-compose.json',gateway)
 shutil.copyfile(backup/'core.service',core)
 if (backup/'broker.service').exists():shutil.copyfile(backup/'broker.service',broker)
 if (backup/'curated-resources.env').exists():shutil.copyfile(backup/'curated-resources.env',env)
 if (backup/'worker-dropin.conf').exists():shutil.copyfile(backup/'worker-dropin.conf',dropin)
 elif dropin.exists():dropin.unlink()
 cmd('systemctl','daemon-reload');cmd('systemctl','restart','yitong-uap-full-worker.service','yitong-uap-full-core.service','yitong-uap-resource-tools.service');cmd(*args,'up','-d','--no-deps','--pull','never','gateway');raise
receipt={'status':'ACTIVATED_REQUIRES_ACCEPTANCE','source':str(source),'rollbackBackup':str(backup),'sqliteBackupsVerified':snapshots,'coreBackupSha256':hashlib.sha256(core_dump.read_bytes()).hexdigest(),'coreJarSha256':jar_digest,'changedServices':['yitong-uap-full-core.service','yitong-uap-full-worker.service','yitong-uap-gateway'],'newServices':['yitong-uap-resource-tools.service'],'coreChange':'No new Core code; full platform release matches the existing Core baseline; no database migration','identityLegacyAndBusinessChanged':False,'previousStaticMount':mounts[0],'newPublicPort':None,'brokerBind':'127.0.0.1:19450','toolImage':manifest['image'],'credentialsPrinted':False}
(root/'shared/curated-resources-release.json').write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt))
