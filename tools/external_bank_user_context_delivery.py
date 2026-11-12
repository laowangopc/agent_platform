"""Scoped external bank-user contract delivery. Existing platform service identities are applications."""
from pathlib import Path
from datetime import datetime,timezone
import argparse,hashlib,io,json,shlex,tarfile
from bank_data_delivery import connect,run,audit,ROOT

PROJECT=Path(__file__).resolve().parents[1]
WORK=Path('D:/CodexRuntime/yitong-universal-agent-platform/external-bank-user-context-20261112')
CLAIM=PROJECT/'reviews/external-bank-user-context-20261112-file-claims.json'

def write(path,value):path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def read(path):return json.loads(path.read_text(encoding='utf-8-sig'))
def sha(raw):return hashlib.sha256(raw).hexdigest()
def remote(code,timeout=45):
 s=connect()
 try:
  result=run(s,"python3 - <<'PY'\n"+code+'\nPY',sudo=True,timeout=timeout)
  if result['exitCode']:
   write(WORK/('failure-'+datetime.now(timezone.utc).strftime('%H%M%S')+'.json'),result)
   raise RuntimeError('Remote checkpoint failed: '+result['stderr'][-1600:])
  return json.loads(result['stdout'])
 finally:s.close()

def stage():
 if (WORK/'staged.json').exists():print(json.dumps(read(WORK/'staged.json')));return
 stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ');base=read(WORK/'BASELINE-MANIFEST.json');hashes={r['path']:r['sha256'] for r in base['files']}
 code='''from pathlib import Path
import subprocess,json,hashlib,shutil
root=Path('/opt/yitong-uap/full');stamp=STAMP
def cwd(unit):return Path(subprocess.check_output(['systemctl','show',unit,'-p','WorkingDirectory','--value'],text=True).strip())
oldcore=cwd('yitong-uap-full-core').parents[1];oldapi=cwd('yitong-uap-api');oldworker=cwd('yitong-uap-full-worker')
assert oldcore.parent==oldapi.parent==root/'releases'
assert hashlib.sha256((oldcore/'platform/core/src/main/java/io/uap/core/RunService.java').read_bytes()).hexdigest()==CORE_HASH,'Core source changed; inspect before overlay'
assert hashlib.sha256((oldworker/'uap_worker/bank_data.py').read_bytes()).hexdigest()==WORKER_HASH,'Worker source changed; inspect before overlay'
core=root/'releases'/(stamp+'-bank-user-context-core-v1');api=root/'releases'/(stamp+'-bank-user-context-api-v3');assert not core.exists() and not api.exists()
ignore=shutil.ignore_patterns('target','node_modules','__pycache__','.pytest_cache','dist','.git')
shutil.copytree(oldcore,core,ignore=ignore);shutil.copytree(oldapi,api,ignore=ignore)
assert hashlib.sha256((core/'platform/worker/uap_worker/bank_data.py').read_bytes()).hexdigest()==WORKER_HASH,'Core baseline worker differs from active worker'
print(json.dumps({'core':str(core),'api':str(api),'previousCore':str(oldcore),'previousApi':str(oldapi),'previousWorker':str(oldworker)}))
'''.replace('STAMP',repr(stamp)).replace('CORE_HASH',repr(hashes['platform/core/src/main/java/io/uap/core/RunService.java'])).replace('WORKER_HASH',repr(hashes['platform/worker/uap_worker/bank_data.py']))
 value=remote(code);write(WORK/'staged.json',value);print(json.dumps(value))

def sync():
 assert not (WORK/'ACTIVATION.json').exists(),'Active release is immutable'
 staged=read(WORK/'staged.json');files={}
 for row in read(CLAIM)['exclusiveFiles']:
  p=PROJECT/row['path']
  if p.is_file():files[row['path']]=p
 archive=WORK/'source-delta.tar.gz';rows=[]
 with tarfile.open(archive,'w:gz') as out:
  for name,p in files.items():
   assert not p.is_symlink();raw=p.read_bytes();entry=tarfile.TarInfo(name);entry.size=len(raw);entry.mode=0o644;entry.mtime=int(datetime.now(timezone.utc).timestamp());out.addfile(entry,io.BytesIO(raw));rows.append({'path':name,'sha256':sha(raw),'bytes':len(raw)})
 s=connect()
 try:
  target=ROOT+'/incoming/bank-user-context-delta.tar.gz'
  with s.open_sftp() as f:f.put(str(archive),target)
  for path in [staged['core'],staged['api']]:
   value=run(s,'tar -xzf '+shlex.quote(target)+' -C '+shlex.quote(path),sudo=True);assert value['exitCode']==0,value['stderr']
  write(WORK/'SOURCE-MANIFEST.json',{'files':rows,'staged':staged});print(json.dumps({'syncedFiles':len(rows),'bytes':sum(x['bytes'] for x in rows)}))
 finally:s.close()

def build():
 stage=read(WORK/'staged.json');s=connect()
 try:
  revision=datetime.now(timezone.utc).strftime('%H%M%S')
  for name in ['core','worker','build-status']:
   old=ROOT+'/incoming/bank-user-context-'+name+'.log'
   copied=run(s,'if test -f '+shlex.quote(old)+'; then cp '+shlex.quote(old)+' '+shlex.quote(old+'.before-'+revision)+'; fi',sudo=True,timeout=10);assert copied['exitCode']==0
  reset='''from pathlib import Path
import subprocess,json
source=Path(SOURCE);active=Path(subprocess.check_output(['systemctl','show','yitong-uap-full-core','-p','WorkingDirectory','--value'],text=True).strip()).parents[1]
assert source.parent==active.parent==Path('/opt/yitong-uap/full/releases') and source!=active
target=source/'target-placeholder';target=source/'platform/core/target';saved=source/('build-evidence-before-'+REVISION)
assert target.resolve().parent==source/'platform/core' and saved.resolve().parent==source and not saved.exists()
if target.exists():target.rename(saved)
print(json.dumps({'freshBuild':True,'oldBuildEvidence':str(saved)}))
'''.replace('SOURCE',repr(stage['core'])).replace('REVISION',repr(revision))
  reset_result=run(s,"python3 - <<'PY'\n"+reset+'\nPY',sudo=True,timeout=10);assert reset_result['exitCode']==0,reset_result['stderr'];write(WORK/('FRESH-BUILD-'+revision+'.json'),json.loads(reset_result['stdout']))
  script='''set -e
root=/opt/yitong-uap/full
export JAVA_HOME="$root/toolchain/jdk-21.0.9+10"
export PATH="$JAVA_HOME/bin:$root/toolchain/apache-maven-3.9.9/bin:$root/toolchain/node-v24.11.1-linux-x64/bin:$PATH"
export UAP_HARNESS_NODE="$root/toolchain/node-v24.11.1-linux-x64/bin/node"
export UAP_DSH_ROOT="$root/runtime/dsh"
cd SOURCE/platform/core
MAVEN_OPTS=-Xmx768m mvn -B -ntp -o -Dmaven.repo.local="$root/cache/m2" -DargLine=-Xmx768m test package > "$root/incoming/bank-user-context-core.log" 2>&1
cd SOURCE/platform/worker
$root/runtime/worker-venv/bin/python -m pytest tests integration_mvp/tests -q -rs -p no:cacheprovider --basetemp "$root/cache/bank-user-context-pytest-REVISION" > "$root/incoming/bank-user-context-worker.log" 2>&1
'''.replace('SOURCE',stage['core']).replace('REVISION',revision)
  path=ROOT+'/incoming/bank-user-context-build.sh'
  with s.open_sftp() as f:
   with f.open(path,'w') as out:out.write(script)
  value=run(s,'nohup sudo -n bash '+path+' > '+ROOT+'/incoming/bank-user-context-build-status.log 2>&1 < /dev/null &\n',timeout=10);assert value['exitCode']==0
  print('CORE_AND_WORKER_FULL_REGRESSION_STARTED')
 finally:s.close()

def status():
 code='''from pathlib import Path
import json
root=Path('/opt/yitong-uap/full/incoming');out={}
for name in ['core','worker','build-status']:
 path=root/('bank-user-context-'+name+'.log');out[name]='\\n'.join(path.read_text()[-15000:].splitlines()[-17:]) if path.exists() else 'NOT_STARTED'
print(json.dumps(out))
'''
 value=remote(code,15);write(WORK/'BUILD-STATUS.json',value);print(json.dumps(value))

def activate():
 assert not (WORK/'ACTIVATION.json').exists(),'Activation already recorded; verify instead of restarting'
 staged=read(WORK/'staged.json');manifest=read(WORK/'SOURCE-MANIFEST.json');s=connect()
 try:
  write(WORK/'PROTECTED-BEFORE.json',audit(s))
 finally:s.close()
 code=r'''from pathlib import Path
import json,subprocess,hashlib,shlex,time,urllib.request,urllib.parse,os,sqlite3,xml.etree.ElementTree as ET
stage=STAGED;manifest=MANIFEST;root=Path('/opt/yitong-uap/full');core=Path(stage['core']);api=Path(stage['api'])
def cmd(*args):return subprocess.check_output(args,text=True,stderr=subprocess.PIPE,timeout=35).strip()
def state(unit):return {k:cmd('systemctl','show',unit,'-p',k,'--value') for k in ['MainPID','ActiveState','WorkingDirectory']}
def env(unit):return dict(x.split('=',1) for x in (Path('/proc')/state(unit)['MainPID']/'environ').read_bytes().decode().strip(chr(0)).split(chr(0)))
def get(url,headers=None):
 with urllib.request.urlopen(urllib.request.Request(url,headers=headers or {}),timeout=8) as response:return json.load(response)
def wait(url,predicate):
 for attempt in range(45):
  try:
   value=get(url)
   if predicate(value):return value
  except Exception:pass
  time.sleep(.25)
 raise RuntimeError('Service readiness check failed')
assert 'BUILD SUCCESS' in (root/'incoming/bank-user-context-core.log').read_text()
workerlog=(root/'incoming/bank-user-context-worker.log').read_text();assert '728 passed' in workerlog and '1 skipped' in workerlog and 'failed' not in workerlog
suites=[ET.parse(f).getroot() for f in (core/'platform/core/target/surefire-reports').glob('TEST-*.xml')];assert sum(int(x.get('failures','0'))+int(x.get('errors','0')) for x in suites)==0
assert any(x.get('name','').endswith('ExternalBankingTest') and int(x.get('tests','0'))==9 for x in suites)
for source in [core,api]:
 for row in manifest['files']:
  f=source/row['path'];assert f.is_file() and not f.is_symlink() and hashlib.sha256(f.read_bytes()).hexdigest()==row['sha256'],row['path']
units=['yitong-uap-full-core.service','yitong-uap-full-worker.service','yitong-uap-api.service'];before={u:state(u) for u in units}
assert before[units[0]]['WorkingDirectory']==stage['previousCore']+'/platform/core','Live Core changed since staging'
assert before[units[1]]['WorkingDirectory']==stage['previousWorker'],'Live Worker changed since staging'
assert before[units[2]]['WorkingDirectory']==stage['previousApi'],'Live API changed since staging'
def source_delta(old,new):
 def hashes(base):return {str(f.relative_to(base)):hashlib.sha256(f.read_bytes()).hexdigest() for f in base.rglob('*.py' if base.name=='uap_worker' else '*.java') if f.is_file()}
 a,b=hashes(old),hashes(new);return sorted(k for k in a.keys()|b.keys() if a.get(k)!=b.get(k))
core_delta=source_delta(Path(stage['previousCore'])/'platform/core/src/main/java',core/'platform/core/src/main/java');worker_delta=source_delta(Path(stage['previousWorker'])/'uap_worker',core/'platform/worker/uap_worker')
assert set(core_delta)=={'io/uap/core/'+name for name in ['BankBusinessSubject.java','ExternalBankingService.java','ExternalBankingController.java','RunService.java','ExecutionAuthorizationService.java']},core_delta
assert set(worker_delta)=={'bank_data.py','authorization.py'},worker_delta
pg='yitong-uap-full-live-postgres-1'
assert cmd('docker','exec',pg,'psql','-U','uap_admin','-d','uap','-t','-A','-c',"SELECT count(*) FROM agent_runs WHERE status IN ('CREATED','RUNNING','APPROVED','CANCEL_REQUESTED')")=='0','Active platform execution; defer activation'
apienv=env(units[2]);settings=json.loads(Path(apienv['YITONG_UAP_SETTINGS']).read_text());admin=Path(settings['adminTokenFile']).read_text().strip()
legacy=get('http://127.0.0.1:18095/api/admin/runs',{'Authorization':'Bearer '+admin});assert not [r for r in legacy if r.get('status') in ['CREATED','RUNNING']],'Active legacy API execution'
protected={u:state(u) for u in ['yitong-uap-full-temporal-worker','yitong-product-studio','yitong-uap-full-dsh']}
workerenv=env(units[1]);caps_before=get('http://127.0.0.1:19444/capabilities',{'X-UAP-Service-Token':workerenv['UAP_SERVICE_TOKEN']})
private=root/'shared/external-bank-private-20261112';bankpath=root/'shared/bank-data-private-20261112/profile.json';profilepath=private/'profile.json';bankraw=bankpath.read_bytes();profileraw=profilepath.read_bytes();bank=json.loads(bankraw);profile=json.loads(profileraw)
assert bank['packageVersion']=='1.2.1' and profile['version']=='1' and 'externalApplications' not in bank
backup=private/'user-context-before';assert not backup.exists();backup.mkdir(mode=0o700)
for name,raw in [('bank-profile.json',bankraw),('external-profile.json',profileraw)]:f=backup/name;f.write_bytes(raw);f.chmod(0o600)
journal=Path(profile['journalFile']);
with sqlite3.connect(journal) as src,sqlite3.connect(backup/'routes.sqlite') as dest:src.backup(dest)
(backup/'routes.sqlite').chmod(0o600)
application='mobile-bank-bff';bindings=[]
for caller in profile['callers']:
 principal=profile['principals'][caller['principalRef']];customer=caller.pop('customerId');assert customer=='P3401000002' and principal.pop('customerId')==customer
 caller['applicationId']=application;principal['applicationId']=application;bindings.append({'legacyCallerId':caller['id'],'applicationId':application,'userId':customer})
 bank.setdefault('externalApplications',{})[principal['coreSubject']]={'applicationId':application,'enabled':True,'revision':'1','expiresAt':caller['expiresAt'],'userCustomers':{customer:customer}}
profile['version']='2';profile['legacyBindings']=bindings
def replace(path,raw):
 temp=path.with_suffix('.bank-user-partial');temp.write_bytes(raw);os.chown(temp,path.stat().st_uid,path.stat().st_gid);temp.chmod(0o600);os.replace(temp,path)
def argv(unit):return (Path('/proc')/before[unit]['MainPID']/'cmdline').read_bytes().decode().strip(chr(0)).split(chr(0))
coreargv=argv(units[0]);coreargv[coreargv.index('-jar')+1]=str(core/'platform/core/target/core-1.0.0.jar')
override_name='zzzzzzzzzzzzzzzzzzzzzzzz-bank-user-context.conf';overrides=[]
api_release=json.loads(Path(apienv['UAP_API_RELEASE_FILE']).read_text());api_release.update(release=api.name,sourceScope='Bank user context v2; application authentication independent of bank user identity',sourceSha256=hashlib.sha256(json.dumps(manifest,sort_keys=True).encode()).hexdigest());releasefile=root/'shared'/('api-release-'+api.name+'.json');releasefile.write_text(json.dumps(api_release,indent=2)+'\n');releasefile.chmod(0o644)
specs={units[0]:'[Service]\nWorkingDirectory='+str(core/'platform/core')+'\nExecStart=\nExecStart='+shlex.join(coreargv)+'\n',units[1]:'[Service]\nWorkingDirectory='+str(core/'platform/worker')+'\n',units[2]:'[Service]\nWorkingDirectory='+str(api)+'\nEnvironment=UAP_API_RELEASE_FILE='+str(releasefile)+'\n'}
try:
 replace(bankpath,(json.dumps(bank,ensure_ascii=False,indent=2)+'\n').encode());replace(profilepath,(json.dumps(profile,ensure_ascii=False,indent=2)+'\n').encode())
 for unit,text in specs.items():
  file=Path('/etc/systemd/system')/(unit+'.d')/override_name;assert not file.exists();file.parent.mkdir(exist_ok=True);file.write_text(text);overrides.append(file)
 cmd('systemctl','daemon-reload');cmd('systemctl','restart',units[1]);wait('http://127.0.0.1:19444/health',lambda x:x.get('status')=='UP')
 cmd('systemctl','restart',units[0]);wait('http://127.0.0.1:19443/api/health',lambda x:x.get('status') in ['UP','ok','OK'])
 cmd('systemctl','restart',units[2]);wait('http://127.0.0.1:18095/api/open/v1/banking/openapi.json',lambda x:x.get('info',{}).get('version')=='2.0.0')
 after={u:state(u) for u in units};assert after[units[0]]['WorkingDirectory']==str(core/'platform/core') and after[units[1]]['WorkingDirectory']==str(core/'platform/worker') and after[units[2]]['WorkingDirectory']==str(api)
 assert caps_before==get('http://127.0.0.1:19444/capabilities',{'X-UAP-Service-Token':workerenv['UAP_SERVICE_TOKEN']}),'Unexpected published capability drift'
 for u,value in protected.items():assert state(u)==value,'Protected platform service changed: '+u
except BaseException:
 replace(bankpath,bankraw);replace(profilepath,profileraw)
 for file in overrides:file.unlink()
 cmd('systemctl','daemon-reload')
 for unit in [units[1],units[0],units[2]]:cmd('systemctl','restart',unit)
 raise
value={'status':'ACTIVATED_PENDING_REAL_MODEL_VERIFICATION','stage':stage,'unitsBefore':before,'unitsAfter':after,'coreSourceDelta':core_delta,'workerSourceDelta':worker_delta,'overrides':[str(f) for f in overrides],'privateBackup':str(backup),'protectedUnits':protected,'capabilityManifestUnchanged':True,'packageVersion':'1.2.1','sourceDataAuthorizationBroadened':False,'bankUserMappings':{'P3401000002':'P3401000002'},'applicationId':application,'publicPortsAdded':[],'gatewayChanged':False,'coreTests':sum(int(x.get('tests','0')) for x in suites),'workerTests':'728 passed, 1 skipped','rollback':'Remove only these three systemd overrides and restore the two profile backup files; restart only these three UAP units. Preserve v2 receipts and original bank/core runs. Do not restore business databases.'}
(backup/'ACTIVATION.json').write_text(json.dumps(value,indent=2)+'\n');print(json.dumps(value))
'''.replace('STAGED',repr(staged)).replace('MANIFEST',repr(manifest))
 value=remote(code,60);write(WORK/'ACTIVATION.json',value)
 s=connect()
 try:
  after=audit(s);write(WORK/'PROTECTED-AFTER.json',after);before=read(WORK/'PROTECTED-BEFORE.json');assert before['containers']==after['containers'] and before['configs']==after['configs'],'Other business metadata differs; retain inspection evidence'
  write(WORK/'SERVICE-PROTECTION.json',{'protectedContainers':len(after['containers']),'unchanged':True,'gatewayChanged':False,'publicPortsAdded':[]})
 finally:s.close()
 print(json.dumps({'status':value['status'],'applicationId':value['applicationId'],'coreTests':value['coreTests'],'workerTests':value['workerTests'],'changedUnits':list(value['unitsAfter'])}))

def client():
 import importlib.util
 spec=importlib.util.spec_from_file_location('bank_bff_client',PROJECT/'resources/bank-external-api-20261112/client.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
 return module.AgentClient('https://124.221.210.78:9443/api/open/v1',Path('D:/CodexRuntime/yitong-universal-agent-platform/private/external-bank-api-side-20261112/business-token.txt'),PROJECT/'server/certs/124.221.210.78-product-ca.pem')

def verify_start():
 assert (WORK/'ACTIVATION.json').exists()
 c=client();me=c.request('/me');write(WORK/'LIVE-ME.json',me);assert me['httpStatus']==200 and me['response']['identityBinding']=='APPLICATION_AND_BANK_USER'
 if (WORK/'initial-loan-need-input.json').exists():print('Existing original live request retained');return
 body={'agent':'bank-loan-agent','userId':'P3401000002','question':'我想申请一笔贷款，请先告诉我需要提供哪些需求信息。','requestId':'bank-user-v2-need-input-20261112'}
 attempted=WORK/'attempt-loan-need-input.json'
 if attempted.exists():value=c.original_run(body['requestId'],user_id=body['userId'])
 else:write(attempted,body);value=c.request('/agent/chat',body)
 write(WORK/'initial-loan-need-input.json',value);print(json.dumps(value,ensure_ascii=False))

def verify_poll():
 c=client();out=[]
 for name in ['loan-need-input','loan-followup','wealth']:
  source=WORK/('initial-'+name+'.json')
  if not source.exists():continue
  previous=read(source)['response'];value=c.original_run(previous.get('runId') or previous['requestId'],user_id='P3401000002');write(WORK/('current-'+name+'.json'),value);v=value['response'];out.append({'name':name,'httpStatus':value['httpStatus'],'runId':v.get('runId'),'status':v.get('status'),'businessState':v.get('businessState'),'userId':v.get('userId'),'cards':v.get('cards'),'error':v.get('error')})
 print(json.dumps(out,ensure_ascii=False))

def verify_followup():
 c=client();previous=read(WORK/'current-loan-need-input.json')['response'];assert previous['status'] in {'SUCCEEDED','PARTIAL'}
 examples=read(PROJECT/'resources/bank-external-api-20261112/examples.json')
 examples=examples.get('structuredIntentExamples',examples)
 todo={'loan-followup':{**examples['loan'],'requestId':'bank-user-v2-loan-followup-20261112','conversationId':previous['conversationId']},'wealth':{**examples['wealth'],'requestId':'bank-user-v2-wealth-20261112'}}
 todo['loan-followup']['inputs'].update(channel='mobile',stage='recommendation',decoration_house_relation='self_owned')
 todo['wealth']['inputs'].update(channel='mobile',stage='recommendation')
 for name,body in todo.items():
  file=WORK/('initial-'+name+'.json');attempt=WORK/('attempt-'+name+'.json')
  if file.exists():continue
  if attempt.exists():value=c.original_run(body['requestId'],user_id=body['userId'])
  else:write(attempt,body);value=c.request('/agent/chat',body)
  write(file,value);print(json.dumps({'name':name,**value},ensure_ascii=False))

if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('action',choices=['stage','sync','build','status','activate','verify_start','verify_poll','verify_followup']);globals()[parser.parse_args().action]()
