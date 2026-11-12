"""Upgrade owned UAP Core/Worker/Studio, preserving every unrelated container and identity service."""
import datetime,hashlib,json,os,pathlib,shutil,sqlite3,subprocess,sys,time,urllib.request

ROOT=pathlib.Path('/opt/yitong-uap/full');SOURCE=pathlib.Path(sys.argv[1]).resolve(strict=True)
assert SOURCE.parent==ROOT/'releases' and SOURCE.name.endswith('-data-scale-v1')
assert 'DATA_SCALE_BUILD_PASS' in (ROOT/'incoming/data-scale'/SOURCE.name/'data-scale-build.log').read_text()
assert (SOURCE/'platform/studio/dist/index.html').is_file()
def cmd(*args):return subprocess.check_output(args,text=True,stderr=subprocess.PIPE,timeout=50)
def sql(statement):return cmd('docker','exec','yitong-uap-full-live-postgres-1','psql','-U','uap_admin','-d','uap','-t','-A','-v','ON_ERROR_STOP=1','-c',statement).strip()
active=int(sql("SELECT count(*) FROM execution_jobs WHERE state='ACTIVE';"))
assert active==0,'A platform execution lease is active; wait before restarting owned Core/Worker'
active_runs=int(sql("SELECT count(*) FROM agent_runs WHERE status IN ('CREATED','RUNNING','WAITING_APPROVAL','CANCEL_REQUESTED');"))
assert active_runs==0,'Keep existing active runs online before activating this release'
backup=ROOT/'shared/private'/('data-scale-before-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ'));backup.mkdir(mode=0o700)
units={name:pathlib.Path('/etc/systemd/system/yitong-uap-full-'+name+'.service') for name in ['core','worker']}
for name,path in units.items():shutil.copyfile(path,backup/(name+'.service'))
gateway=pathlib.Path('/opt/yitong-uap/shared/gateway/compose.yaml');shutil.copyfile(gateway,backup/'gateway-compose.json')
dump=backup/'core-uap.dump'
with dump.open('wb') as f:subprocess.run(['docker','exec','yitong-uap-full-live-postgres-1','pg_dump','-U','uap_admin','-d','uap','-Fc'],stdout=f,stderr=subprocess.PIPE,check=True,timeout=50)
dump.chmod(0o600);assert dump.stat().st_size>0
toc=subprocess.run(['docker','exec','-i','yitong-uap-full-live-postgres-1','pg_restore','--list'],input=dump.read_bytes(),capture_output=True,check=True,timeout=30)
assert b'agent_runs' in toc.stdout and b'domain_packages' in toc.stdout
for original in (ROOT/'shared/data/worker').rglob('*.sqlite3'):
 if original.is_symlink():raise RuntimeError('Linked worker database')
 dest=backup/'worker-sqlite'/original.relative_to(ROOT/'shared/data/worker');dest.parent.mkdir(parents=True,exist_ok=True)
 with sqlite3.connect('file:'+str(original)+'?mode=ro',uri=True) as source,sqlite3.connect(dest) as target:source.backup(target);assert target.execute('PRAGMA quick_check').fetchone()[0]=='ok'
 dest.chmod(0o600)
jar_source=SOURCE/'platform/core/target/core-1.0.0.jar';digest=hashlib.sha256(jar_source.read_bytes()).hexdigest();jar=ROOT/'artifacts'/digest/jar_source.name;jar.parent.mkdir(parents=True,exist_ok=True)
if not jar.exists():shutil.copyfile(jar_source,jar)
assert hashlib.sha256(jar.read_bytes()).hexdigest()==digest
old_gateway=json.loads(gateway.read_text());new_gateway=json.loads(gateway.read_text())
old_mounts=[v for v in old_gateway['services']['gateway']['volumes'] if v.endswith(':/srv/platform:ro')];assert len(old_mounts)==1
new_gateway['services']['gateway']['volumes']=[str(SOURCE/'platform/studio/dist')+':/srv/platform:ro' if v in old_mounts else v for v in old_gateway['services']['gateway']['volumes']]
originals={name:path.read_text() for name,path in units.items()}
def wait_health():
 for _ in range(40):
  try:
   with urllib.request.urlopen('http://127.0.0.1:19443/api/health',timeout=2) as response:
    if response.status==200:return
  except Exception:pass
  time.sleep(0.5)
 raise RuntimeError('Owned Core health check did not pass')
container=json.loads(cmd('docker','inspect','yitong-uap-gateway'))[0];project=container['Config']['Labels']['com.docker.compose.project']
try:
 for name,path in units.items():
  lines=[]
  for line in originals[name].splitlines():
   if line.startswith('WorkingDirectory='):line='WorkingDirectory='+str(SOURCE/'platform'/name)
   if name=='worker' and line.startswith('Environment=PYTHONPATH='):line='Environment=PYTHONPATH='+str(SOURCE/'platform/worker')
   if name=='core' and line.startswith('ExecStart='):line=line.split(' -jar ')[0]+' -jar '+str(jar)
   lines.append(line)
  path.write_text('\n'.join(lines)+'\n')
 cmd('systemctl','daemon-reload');cmd('systemctl','restart','yitong-uap-full-worker.service','yitong-uap-full-core.service');wait_health()
 gateway.write_text(json.dumps(new_gateway,indent=2)+'\n');cmd('docker','compose','-p',project,'-f',str(gateway),'config','--quiet');cmd('docker','compose','-p',project,'-f',str(gateway),'up','-d','--no-deps','--pull','never','gateway')
except BaseException:
 for name,path in units.items():path.write_text(originals[name])
 shutil.copyfile(backup/'gateway-compose.json',gateway);cmd('systemctl','daemon-reload');cmd('systemctl','restart','yitong-uap-full-worker.service','yitong-uap-full-core.service');cmd('docker','compose','-p',project,'-f',str(gateway),'up','-d','--no-deps','--pull','never','gateway')
 # The additive migration remains; old services ignore its new tables. Never restore over live business data.
 raise
receipt={'status':'ACTIVATED_REQUIRES_VERIFICATION','source':str(SOURCE),'backup':str(backup),'coreBackupSha256':hashlib.sha256(dump.read_bytes()).hexdigest(),'coreBackupBytes':dump.stat().st_size,'coreJarSha256':digest,'previousStaticMount':old_mounts[0],'changedServices':['yitong-uap-full-core.service','yitong-uap-full-worker.service','yitong-uap-gateway'],'identityRestarted':False,'otherBusinessChanged':False,'schemaMigration':'Additive V27; no existing data deletion'}
(ROOT/'shared/data-scale-release.json').write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt))
