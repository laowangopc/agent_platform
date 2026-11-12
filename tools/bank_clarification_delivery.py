"""Immutable scoped release for the reported mobile-bank clarification defect."""
from pathlib import Path
from datetime import datetime,timezone
import argparse,hashlib,io,json,shlex,tarfile
from bank_data_delivery import connect,run,audit
PROJECT=Path(__file__).resolve().parents[1]
WORK=Path('D:/CodexRuntime/yitong-universal-agent-platform/bank-clarification-loop-20261112')
ROOT='/opt/yitong-uap/full'
CLAIM=PROJECT/'reviews/bank-clarification-loop-20261112-file-claims.json'
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def write(p,v):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def remote(code,label,timeout=45):
 s=connect()
 try:r=run(s,"python3 - <<'PY'\n"+code+'\nPY',sudo=True,timeout=timeout)
 finally:s.close()
 if r['exitCode']:write(WORK/(label+'-failure.json'),r);raise RuntimeError(r['stderr'][-1500:])
 value=json.loads(r['stdout']);write(WORK/(label+'.json'),value);return value
def stage():
 if (WORK/'STAGED.json').exists():print(json.dumps(read(WORK/'STAGED.json')));return
 stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ');baseline=read(WORK/'BASELINE.json');owned={str(Path(x['path']).relative_to(PROJECT)).replace('\\','/'):x['sha256'] for x in baseline['files'] if str(x['path']).replace('\\','/').startswith(str(PROJECT).replace('\\','/'))}
 code=r'''from pathlib import Path
import subprocess,shutil,hashlib,json
root=Path('/opt/yitong-uap/full');stamp=__STAMP__
def cwd(u):return Path(subprocess.check_output(['systemctl','show',u,'-p','WorkingDirectory','--value'],text=True).strip())
oldcore=cwd('yitong-uap-full-core').parents[1];oldworker=cwd('yitong-uap-full-worker');oldapi=cwd('yitong-uap-api');assert oldcore.parent==oldapi.parent==root/'releases'
for name,expected in __HASHES__.items():
 if name.startswith('platform/core/src/main'):source=oldcore/name
 elif name.startswith('platform/worker/uap_worker/'):source=oldworker/Path(name).relative_to('platform/worker')
 elif name=='server/bank_external.py' or name.startswith('resources/bank-external-api'):source=oldapi/name
 else:continue
 assert hashlib.sha256(source.read_bytes()).hexdigest()==expected,'Live source changed before staging: '+name
newcore=root/'releases'/(stamp+'-bank-clarification-core-v1');newapi=root/'releases'/(stamp+'-bank-clarification-api-v4');assert not newcore.exists() and not newapi.exists()
ignore=shutil.ignore_patterns('target','node_modules','__pycache__','.pytest_cache','dist','.git','build-evidence-before-*')
shutil.copytree(oldcore,newcore,ignore=ignore);shutil.copytree(oldapi,newapi,ignore=ignore)
# Parent's current Core may contain a previous Worker snapshot: reuse the active bank-user-aware baseline.
for file in (oldworker/'uap_worker').rglob('*.py'):
 dest=newcore/'platform/worker/uap_worker'/file.relative_to(oldworker/'uap_worker');dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(file,dest)
print(json.dumps({'core':str(newcore),'api':str(newapi),'previousCore':str(oldcore),'previousApi':str(oldapi),'previousWorker':str(oldworker)}))
'''.replace('__STAMP__',repr(stamp)).replace('__HASHES__',repr(owned))
 v=remote(code,'STAGED');print(json.dumps(v))
def sync():
 assert not (WORK/'ACTIVATION.json').exists(),'Active sources are immutable'
 stage=read(WORK/'STAGED.json');files={}
 for row in read(CLAIM)['exclusiveFiles']:
  p=PROJECT/row['path']
  if p.is_file():files[row['path']]=p
 archive=WORK/'delta.tar.gz';rows=[]
 with tarfile.open(archive,'w:gz') as tar:
  for name,p in files.items():
   assert not p.is_symlink();raw=p.read_bytes();info=tarfile.TarInfo(name);info.size=len(raw);info.mode=0o644;info.mtime=int(datetime.now(timezone.utc).timestamp());tar.addfile(info,io.BytesIO(raw));rows.append({'path':name,'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()})
 s=connect()
 try:
  target=ROOT+'/incoming/bank-clarification-delta.tar.gz'
  with s.open_sftp() as f:f.put(str(archive),target)
  for dest in [stage['core'],stage['api']]:
   r=run(s,'tar -xzf '+shlex.quote(target)+' -C '+shlex.quote(dest),sudo=True);assert r['exitCode']==0,r['stderr']
 finally:s.close()
 write(WORK/'SOURCE-MANIFEST.json',{'files':rows});print(json.dumps({'syncedFiles':len(rows)}))
def build():
 stage=read(WORK/'STAGED.json');s=connect()
 try:
  script='''set -e
root=/opt/yitong-uap/full
export JAVA_HOME="$root/toolchain/jdk-21.0.9+10"
export PATH="$JAVA_HOME/bin:$root/toolchain/apache-maven-3.9.9/bin:$root/toolchain/node-v24.11.1-linux-x64/bin:$PATH"
export UAP_HARNESS_NODE="$root/toolchain/node-v24.11.1-linux-x64/bin/node"
export UAP_DSH_ROOT="$root/runtime/dsh"
cd SOURCE/platform/core
MAVEN_OPTS=-Xmx768m mvn -B -ntp -o -Dmaven.repo.local="$root/cache/m2" -DargLine=-Xmx768m test package > "$root/incoming/bank-clarification-core.log" 2>&1
cd SOURCE/platform/worker
$root/runtime/worker-venv/bin/python -m pytest tests integration_mvp/tests -q -rs -p no:cacheprovider --basetemp "$root/cache/bank-clarification-tests-r1" > "$root/incoming/bank-clarification-worker.log" 2>&1
'''.replace('SOURCE',stage['core']);file=ROOT+'/incoming/bank-clarification-build.sh'
  with s.open_sftp() as f:
   with f.open(file,'w') as out:out.write(script)
  r=run(s,'nohup sudo -n bash '+file+' > '+ROOT+'/incoming/bank-clarification-status.log 2>&1 < /dev/null &\n',timeout=10);assert r['exitCode']==0
 finally:s.close()
 print('CORE_AND_WORKER_REGRESSION_STARTED')
def status():
 value=remote("from pathlib import Path\nimport json\np=Path('/opt/yitong-uap/full/incoming');print(json.dumps({n:'\\n'.join((p/('bank-clarification-'+n+'.log')).read_text().splitlines()[-18:]) if (p/('bank-clarification-'+n+'.log')).exists() else 'NOT_STARTED' for n in ['core','worker','status']}))\n",'BUILD-STATUS',15);print(json.dumps(value,ensure_ascii=False))
def activate():
 assert not (WORK/'ACTIVATION.json').exists(),'Activation already recorded'
 stage=read(WORK/'STAGED.json');manifest=read(WORK/'SOURCE-MANIFEST.json');s=connect()
 try:write(WORK/'PROTECTED-BEFORE.json',audit(s))
 finally:s.close()
 code=r'''from pathlib import Path
import json,subprocess,hashlib,shlex,time,urllib.request,xml.etree.ElementTree as ET
root=Path('/opt/yitong-uap/full');stage=__STAGE__;manifest=__MANIFEST__;core=Path(stage['core']);api=Path(stage['api'])
def cmd(*args):return subprocess.check_output(args,text=True,stderr=subprocess.PIPE,timeout=35).strip()
def state(unit):return {k:cmd('systemctl','show',unit,'-p',k,'--value') for k in ['MainPID','ActiveState','WorkingDirectory']}
def env(unit):return dict(x.split('=',1) for x in (Path('/proc')/state(unit)['MainPID']/'environ').read_bytes().decode().strip(chr(0)).split(chr(0)))
def get(url,headers=None):
 with urllib.request.urlopen(urllib.request.Request(url,headers=headers or {}),timeout=5) as response:return json.load(response)
def wait(url,predicate):
 for attempt in range(50):
  try:
   if predicate(get(url)):return
  except Exception:pass
  time.sleep(.25)
 raise RuntimeError('Service did not become ready: '+url)
assert 'BUILD SUCCESS' in (root/'incoming/bank-clarification-core.log').read_text()
workerlog=(root/'incoming/bank-clarification-worker.log').read_text();assert 'passed' in workerlog and '1 skipped' in workerlog and 'failed' not in workerlog
suites=[ET.parse(f).getroot() for f in (core/'platform/core/target/surefire-reports').glob('TEST-*.xml')];assert all(int(x.get('failures','0'))+int(x.get('errors','0'))==0 for x in suites);assert any(x.get('name','').endswith('ExternalBankingTest') and int(x.get('tests','0'))==11 for x in suites)
for directory in [core,api]:
 for row in manifest['files']:assert hashlib.sha256((directory/row['path']).read_bytes()).hexdigest()==row['sha256'],row['path']
units=['yitong-uap-full-core.service','yitong-uap-full-worker.service','yitong-uap-api.service'];before={u:state(u) for u in units}
assert before[units[0]]['WorkingDirectory']==stage['previousCore']+'/platform/core' and before[units[1]]['WorkingDirectory']==stage['previousWorker'] and before[units[2]]['WorkingDirectory']==stage['previousApi'],'Live service pointer changed'
assert cmd('docker','exec','yitong-uap-full-live-postgres-1','psql','-U','uap_admin','-d','uap','-t','-A','-c',"SELECT count(*) FROM agent_runs WHERE status IN ('CREATED','RUNNING','APPROVED','CANCEL_REQUESTED')")=='0','Active model work; do not restart'
apienv=env(units[2]);settings=json.loads(Path(apienv['YITONG_UAP_SETTINGS']).read_text());token=Path(settings['adminTokenFile']).read_text().strip();assert not [x for x in get('http://127.0.0.1:18095/api/admin/runs',{'Authorization':'Bearer '+token}) if x.get('status') in ['CREATED','RUNNING']]
protected={u:state(u) for u in ['yitong-uap-full-temporal-worker','yitong-product-studio','yitong-uap-full-dsh']}
profile=root/'shared/bank-data-private-20261112/profile.json';profile_sha=hashlib.sha256(profile.read_bytes()).hexdigest();cfg=json.loads(profile.read_text());assert len(cfg['externalApplications']['mobile-bank-p3401000002']['userCustomers'])==22
worker_env=env(units[1]);cap_before=get('http://127.0.0.1:19444/capabilities',{'X-UAP-Service-Token':worker_env['UAP_SERVICE_TOKEN']})
backup=root/'shared/private/bank-clarification-before-20261112';assert not backup.exists();backup.mkdir(mode=0o700)
argv=(Path('/proc')/before[units[0]]['MainPID']/'cmdline').read_bytes().decode().strip(chr(0)).split(chr(0));argv[argv.index('-jar')+1]=str(core/'platform/core/target/core-1.0.0.jar')
release=json.loads(Path(apienv['UAP_API_RELEASE_FILE']).read_text());release.update(release=api.name,sourceScope='Typed bank clarification and original-question context, preserve all22 customer grant and fixed business assets');rf=root/'shared'/('api-release-'+api.name+'.json');rf.write_text(json.dumps(release,indent=2)+'\n');rf.chmod(0o644)
name='zzzzzzzzzzzzzzzzzzzzzzzzzzzz-bank-clarification.conf';specs={units[0]:'[Service]\nWorkingDirectory='+str(core/'platform/core')+'\nExecStart=\nExecStart='+shlex.join(argv)+'\n',units[1]:'[Service]\nWorkingDirectory='+str(core/'platform/worker')+'\n',units[2]:'[Service]\nWorkingDirectory='+str(api)+'\nEnvironment=UAP_API_RELEASE_FILE='+str(rf)+'\n'};added=[]
try:
 for unit,text in specs.items():
  f=Path('/etc/systemd/system')/(unit+'.d')/name;assert not f.exists();f.write_text(text);added.append(f)
 cmd('systemctl','daemon-reload');cmd('systemctl','restart',units[1]);wait('http://127.0.0.1:19444/health',lambda x:x.get('status')=='UP');cmd('systemctl','restart',units[0]);wait('http://127.0.0.1:19443/api/health',lambda x:x.get('status') in ['UP','ok','OK']);cmd('systemctl','restart',units[2]);wait('http://127.0.0.1:18095/api/open/v1/banking/openapi.json',lambda x:x.get('info',{}).get('version')=='2.1.0')
 assert cap_before==get('http://127.0.0.1:19444/capabilities',{'X-UAP-Service-Token':worker_env['UAP_SERVICE_TOKEN']}),'Published business executor or capability digest drift'
 assert hashlib.sha256(profile.read_bytes()).hexdigest()==profile_sha
 for u,value in protected.items():assert state(u)==value,'Protected service changed: '+u
except BaseException:
 for f in added:f.unlink()
 cmd('systemctl','daemon-reload')
 for u in [units[1],units[0],units[2]]:cmd('systemctl','restart',u)
 raise
v={'status':'ACTIVATED_PENDING_REAL_BROWSER_ACCEPTANCE','stage':stage,'unitsBefore':before,'unitsAfter':{u:state(u) for u in units},'overrides':[str(f) for f in added],'backupDirectory':str(backup),'protectedUnits':protected,'coreTests':sum(int(x.get('tests','0')) for x in suites),'workerResult':workerlog.splitlines()[-1],'capabilityManifestUnchanged':True,'bankProfileSha256Unchanged':profile_sha,'bankScopeCount':22,'publicPortsAdded':[],'gatewayChanged':False,'rollback':'Remove only these three systemd overrides and restart only the listed UAP services; no profile/DB rollback or history deletion.'};(backup/'ACTIVATION.json').write_text(json.dumps(v,indent=2)+'\n');print(json.dumps(v))
'''.replace('__STAGE__',repr(stage)).replace('__MANIFEST__',repr(manifest))
 v=remote(code,'ACTIVATION',60)
 s=connect()
 try:after=audit(s)
 finally:s.close()
 write(WORK/'PROTECTED-AFTER.json',after);before=read(WORK/'PROTECTED-BEFORE.json');assert before['containers']==after['containers'] and before['configs']==after['configs'];write(WORK/'SERVICE-PROTECTION.json',{'otherBusinessContainers':len(after['containers']),'unchanged':True,'gatewayChanged':False,'protectedUnits':v['protectedUnits']})
 print(json.dumps({'status':v['status'],'coreTests':v['coreTests'],'workerResult':v['workerResult'],'bankScopeCount':v['bankScopeCount']}))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['stage','sync','build','status','activate']);globals()[p.parse_args().action]()
