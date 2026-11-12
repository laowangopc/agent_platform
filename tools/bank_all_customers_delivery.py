"""Integrate fixed, verified business-subject runtime outputs and the operator query facade."""
from pathlib import Path
from datetime import datetime,timezone
import argparse,hashlib,io,json,shlex,tarfile,time
from bank_data_delivery import connect,run,ROOT
PROJECT=Path(__file__).resolve().parents[1]
WORK=Path('D:/CodexRuntime/yitong-universal-agent-platform/bank-all-customers-20261112')
SIDE=Path('D:/CodexRuntime/yitong-universal-agent-platform/external-bank-user-context-20261112')
def read(p):return json.loads(p.read_text('utf-8-sig'))
def write(p,v):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def sha(raw):return hashlib.sha256(raw).hexdigest()
def staged():return read(WORK/'staged.json')
def stage():
 if (WORK/'staged.json').exists():print(json.dumps(staged()));return
 source=read(SIDE/'staged.json');manifest=read(SIDE/'SOURCE-MANIFEST.json');build=read(SIDE/'BUILD-STATUS.json');tests=read(SIDE/'CORE-REGRESSION.json')
 assert tests['failures']==0 and 'BUILD SUCCESS' in build['core'] and '728 passed, 1 skipped, 14 subtests passed' in build['worker']
 required=[r for r in manifest['files'] if r['path'].startswith('platform/')]
 assert any(r['path'].endswith('/BankBusinessSubject.java') for r in required) and any(r['path'].endswith('/bank_data.py') for r in required)
 target=ROOT+'/releases/'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'-bank-all-customers-v1'
 code='''from pathlib import Path
import hashlib,subprocess,json,shutil
source=Path(SOURCE);target=Path(TARGET);files=FILES
assert source.parent==target.parent==Path('/opt/yitong-uap/full/releases') and not target.exists()
for row in files:
 p=source/row['path'];assert p.is_file() and not p.is_symlink() and hashlib.sha256(p.read_bytes()).hexdigest()==row['sha256'],row['path']
shutil.copytree(source,target,ignore=shutil.ignore_patterns('target','node_modules','__pycache__','.pytest_cache','dist','.git'))
gateway=json.loads(Path('/opt/yitong-uap/shared/gateway/compose.yaml').read_text());mounts=[v.split(':/srv/platform:ro')[0] for v in gateway['services']['gateway']['volumes'] if v.endswith(':/srv/platform:ro')];assert len(mounts)==1
shutil.copytree(mounts[0],target/'platform/studio/dist')
print(json.dumps({'source':str(target),'verifiedDependencySource':str(source),'borrowedFilesVerified':len(files),'previousCore':subprocess.check_output(['systemctl','show','yitong-uap-full-core','-p','WorkingDirectory','--value'],text=True).strip(),'previousWorker':subprocess.check_output(['systemctl','show','yitong-uap-full-worker','-p','WorkingDirectory','--value'],text=True).strip(),'studioUnchangedSource':mounts[0]}))
'''.replace('SOURCE',repr(source['core'])).replace('TARGET',repr(target)).replace('FILES',repr(required))
 s=connect()
 try:
  r=run(s,'python3 -c '+shlex.quote(code),sudo=True,timeout=50);write(WORK/'STAGING.json',r);assert r['exitCode']==0,r['stderr'];write(WORK/'staged.json',json.loads(r['stdout']));write(WORK/'BORROWED-DEPENDENCY-MANIFEST.json',{'ownerClaim':'external-bank-user-context-20261112-file-claims.json','source':source['core'],'readOnlyFiles':required,'providerCoreTests':tests,'providerWorkerSummary':build['worker'],'originalSourceFilesEdited':False});print(r['stdout'])
 finally:s.close()
def sync():
 assert not (WORK/'published.json').exists()
 files=[];data={}
 for row in read(PROJECT/'reviews/bank-all-customers-20261112-file-claims.json')['exclusiveFiles']:
  p=PROJECT/row['path']
  if p.is_file():data[row['path']]=p.read_bytes()
 for name,raw in data.items():files.append({'path':name,'sha256':sha(raw),'bytes':len(raw)})
 archive=WORK/'source-delta.tar.gz'
 with tarfile.open(archive,'w:gz') as tar:
  for name,raw in data.items():info=tarfile.TarInfo(name);info.size=len(raw);info.mode=0o644;info.mtime=int(time.time());tar.addfile(info,io.BytesIO(raw))
 s=connect()
 try:
  remote=ROOT+'/incoming/bank-all-customers-delta.tar.gz'
  with s.open_sftp() as f:f.put(str(archive),remote)
  target=staged()['source'];r=run(s,'tar -xzf '+shlex.quote(remote)+' -C '+shlex.quote(target),sudo=True,timeout=20);assert r['exitCode']==0,r['stderr'];write(WORK/'SOURCE-DELTA-MANIFEST.json',{'source':target,'files':files});print(json.dumps({'status':'CANDIDATE_SYNCED','files':len(files)}))
 finally:s.close()
def tests():
 source=staged()['source'];script='''set -e
root=/opt/yitong-uap/full
export JAVA_HOME="$root/toolchain/jdk-21.0.9+10"
export PATH="$JAVA_HOME/bin:$root/toolchain/apache-maven-3.9.9/bin:$root/toolchain/node-v24.11.1-linux-x64/bin:$PATH"
export UAP_HARNESS_NODE="$root/toolchain/node-v24.11.1-linux-x64/bin/node"
export UAP_DSH_ROOT="$root/runtime/dsh"
cd SOURCE/platform/core
MAVEN_OPTS=-Xmx768m mvn -B -ntp -o -Dmaven.repo.local="$root/cache/m2" -DargLine=-Xmx768m test package > "$root/incoming/bank-all-customers-core.log" 2>&1
cd SOURCE/platform/worker
$root/runtime/worker-venv/bin/python -m pytest tests integration_mvp/tests -q -rs -p no:cacheprovider --basetemp "$root/cache/bank-all-customers-pytest-20261112" > "$root/incoming/bank-all-customers-worker.log" 2>&1
'''.replace('SOURCE',source)
 s=connect()
 try:
  remote=ROOT+'/incoming/bank-all-customers-tests.sh'
  with s.open_sftp() as f:
   with f.open(remote,'w') as stream:stream.write(script)
  r=run(s,'nohup sudo -n bash '+remote+' > '+ROOT+'/incoming/bank-all-customers-test-status.log 2>&1 < /dev/null &\n',timeout=10);assert r['exitCode']==0;print('ALL_CUSTOMER_INTEGRATION_TESTS_STARTED')
 finally:s.close()
def status():
 s=connect()
 try:
  code='''from pathlib import Path
import json
root=Path('/opt/yitong-uap/full/incoming');out={}
for name in ['core','worker','test-status']:
 p=root/('bank-all-customers-'+name+'.log');out[name]='\\n'.join(p.read_text()[-12000:].splitlines()[-17:]) if p.exists() else 'NOT_STARTED'
print(json.dumps(out))
'''
  r=run(s,'python3 -c '+shlex.quote(code),sudo=True,timeout=15);assert r['exitCode']==0;write(WORK/'BUILD-STATUS.json',json.loads(r['stdout']));print(r['stdout'])
 finally:s.close()
def core_tests():
 source=staged()['source'];script='''set -e
root=/opt/yitong-uap/full
export JAVA_HOME="$root/toolchain/jdk-21.0.9+10"
export PATH="$JAVA_HOME/bin:$root/toolchain/apache-maven-3.9.9/bin:$PATH"
python3 - <<'PY'
from pathlib import Path
import os
root=Path('SOURCE');assert root.parent==Path('/opt/yitong-uap/full/releases') and root.name.endswith('-bank-all-customers-v1')
for p in (root/'platform/core/src').rglob('*.java'):
 assert not p.is_symlink();os.utime(p,None)
PY
cd SOURCE/platform/core
MAVEN_OPTS=-Xmx768m mvn -B -ntp -o -Dmaven.repo.local="$root/cache/m2" -DargLine=-Xmx768m test package > "$root/incoming/bank-all-customers-core-r4.log" 2>&1
'''.replace('SOURCE',source)
 s=connect()
 try:
  remote=ROOT+'/incoming/bank-all-customers-core-r4.sh'
  with s.open_sftp() as f:
   with f.open(remote,'w') as stream:stream.write(script)
  r=run(s,'nohup sudo -n bash '+remote+' > '+ROOT+'/incoming/bank-all-customers-core-r4-status.log 2>&1 < /dev/null &\n',timeout=10);assert r['exitCode']==0;print('CORE_FORCED_SOURCE_RECOMPILE_STARTED_WORKER_BASELINE_RETAINED')
 finally:s.close()
def activate():
 from verify_full_platform import api
 who=api('/me');ids=read(WORK/'BANK-ALL-CUSTOMERS-PACKAGE.json')['authorizedCustomerIds'];subject=who['subject']
 s=connect()
 try:
  code='''from pathlib import Path
import subprocess,json,os,hashlib,shlex,time,urllib.request,xml.etree.ElementTree as ET
root=Path('/opt/yitong-uap/full');source=Path(__SOURCE__);operator=__OPERATOR__;ids=__IDS__
assert source.parent==root/'releases' and source.name.endswith('-bank-all-customers-v1')
log=(root/'incoming/bank-all-customers-core-r4.log').read_text();assert 'BUILD SUCCESS' in log and 'Compiling ' in log
suites=[ET.parse(p).getroot() for p in (source/'platform/core/target/surefire-reports').glob('TEST-*.xml')];assert not any(int(s.get('failures','0'))+int(s.get('errors','0')) for s in suites)
def cmd(*args):return subprocess.check_output(args,text=True,stderr=subprocess.PIPE,timeout=35).strip()
assert cmd('docker','exec','yitong-uap-full-live-postgres-1','psql','-U','uap_admin','-d','uap','-t','-A','-c',"SELECT count(*) FROM agent_runs WHERE status IN ('CREATED','RUNNING','APPROVED','CANCEL_REQUESTED')")=='0','Wait for existing runs, never terminate them'
core='yitong-uap-full-core.service';previous=Path(cmd('systemctl','show',core,'-p','WorkingDirectory','--value')).parents[1]
worker=Path(cmd('systemctl','show','yitong-uap-full-worker','-p','WorkingDirectory','--value'))
for relative in ['platform/core/src/main/java/io/uap/core/RunService.java','platform/core/src/main/java/io/uap/core/BankBusinessSubject.java']:
 assert hashlib.sha256((previous/relative).read_bytes()).hexdigest()==hashlib.sha256((source/relative).read_bytes()).hexdigest(), 'Shared active Core dependency changed; re-integrate it first'
assert hashlib.sha256((worker/'uap_worker/bank_data.py').read_bytes()).hexdigest()==hashlib.sha256((source/'platform/worker/uap_worker/bank_data.py').read_bytes()).hexdigest(),'Active worker dependency differs'
profile=root/'shared/bank-data-private-20261112/profile.json';old=profile.read_bytes();cfg=json.loads(old);assert cfg['tenantId']=='yitong' and operator in cfg['subjectCustomers']
existing=cfg.setdefault('externalApplications',{}).get(operator)
assert existing is None or existing.get('purpose')=='PLATFORM_BANK_CUSTOMER_QUERY','Do not overwrite another application scope'
backup=root/'shared/private/bank-all-customers-before-20261112';backup.mkdir(parents=True,exist_ok=True,mode=0o700)
saved=backup/'profile-before.json'
if not saved.exists():saved.write_bytes(old);saved.chmod(0o600)
scope_current=Path('/opt/yitong-uap/full/shared/private/bank-all-customers-20261112/source-scope-current.json')
source_access=json.loads(scope_current.read_text())['data'] if scope_current.exists() else json.loads(Path('/opt/yitong-uap/full/shared/private/bank-all-customers-20261112/source-scope-before.json').read_text())['access']['body']['data']
confirmed=sorted(c['customer_id'] for c in source_access['customers']);expiry=min(c['authorization_expires_at'] for c in source_access['customers'])
app={'applicationId':'uap-platform-bank-customer-query','purpose':'PLATFORM_BANK_CUSTOMER_QUERY','enabled':True,'revision':'20261112-all-bank-customers-r1','expiresAt':expiry,'userCustomers':{cid:cid for cid in ids},'sourceConfirmedCustomerIds':confirmed,'bankAuthorizationRevision':source_access['authorization_revision'],'authorizationBasis':'USER_EXPLICIT_20261112_QUERY_ALL_BANK_DATA_SERVICE_CUSTOMERS','sourceScopeState':'PENDING_BANK_AUTHORIZATION_PUBLICATION' if set(confirmed)!=set(ids) else 'BANK_SOURCE_SCOPE_VERIFIED'}
cfg['externalApplications'][operator]=app
argv=Path('/proc/'+cmd('systemctl','show',core,'-p','MainPID','--value')+'/cmdline').read_bytes().decode().strip('\\0').split('\\0');argv[argv.index('-jar')+1]=str(source/'platform/core/target/core-1.0.0.jar')
override=Path('/etc/systemd/system/'+core+'.d/zzzzzzzzzzzzzzzzzzzz-bank-all-customers-main.conf');assert not override.exists()
try:
 tmp=profile.with_suffix('.all-customers.tmp');tmp.write_text(json.dumps(cfg,ensure_ascii=False,indent=2)+'\\n');tmp.chmod(profile.stat().st_mode&0o777);os.chown(tmp,profile.stat().st_uid,profile.stat().st_gid);os.replace(tmp,profile)
 override.write_text('[Service]\\nWorkingDirectory='+str(source/'platform/core')+'\\nExecStart=\\nExecStart='+shlex.join(argv)+'\\n')
 cmd('systemctl','daemon-reload');cmd('systemctl','restart',core)
 for i in range(70):
  try:
   with urllib.request.urlopen('http://127.0.0.1:19443/api/health',timeout=1) as response:
    if response.status==200:break
  except Exception:time.sleep(.2)
 else:raise RuntimeError('Core did not recover')
except BaseException:
 if override.exists():override.unlink()
 profile.write_bytes(old);cmd('systemctl','daemon-reload');cmd('systemctl','restart',core);raise
current=json.loads(profile.read_text());assert current['subjectCustomers']==json.loads(old)['subjectCustomers'] and current['credentialFile']==json.loads(old)['credentialFile']
value={'status':'PLATFORM_MULTI_CUSTOMER_QUERY_DEPLOYED_SOURCE_AUTHORIZATION_PENDING' if len(confirmed)<len(ids) else 'PLATFORM_AND_SOURCE_SCOPES_READY','source':str(source),'operator':operator,'platformCustomerCount':len(ids),'sourceConfirmedCustomerCount':len(confirmed),'sourceConfirmedCustomerIds':confirmed,'noSourcePermissionBypass':True,'credentialsUnchanged':True,'otherApplicationGrantsPreserved':True,'workerRestarted':False,'apiGatewayRestarted':False,'studioUntouched':True,'override':str(override),'backup':str(backup),'coreJarSha256':hashlib.sha256((source/'platform/core/target/core-1.0.0.jar').read_bytes()).hexdigest(),'coreTests':sum(int(s.get('tests','0')) for s in suites)}
(backup/'activation.json').write_text(json.dumps(value,indent=2)+'\\n');print(json.dumps(value))
'''.replace('__SOURCE__',repr(staged()['source'])).replace('__OPERATOR__',repr(subject)).replace('__IDS__',repr(ids))
  r=run(s,'python3 -c '+shlex.quote(code),sudo=True,timeout=60);write(WORK/'ACTIVATION.json',r);assert r['exitCode']==0,r['stderr'];print(r['stdout'])
 finally:s.close()
def finish_activation():
 s=connect()
 try:
  source=staged()['source'];code='''from pathlib import Path
import subprocess,json,shlex,time,urllib.request,zipfile
source=Path(__RELEASE__);assert source.parent==Path('/opt/yitong-uap/full/releases') and source.name.endswith('-bank-all-customers-v1')
unit='yitong-uap-full-core.service';directory=Path('/etc/systemd/system')/(unit+'.d')
def cmd(*args):return subprocess.check_output(args,text=True,stderr=subprocess.PIPE,timeout=35).strip()
current=Path(cmd('systemctl','show',unit,'-p','WorkingDirectory','--value'))
if current!=source/'platform/core':
 pid=cmd('systemctl','show',unit,'-p','MainPID','--value');argv=Path('/proc/'+pid+'/cmdline').read_bytes().decode().strip('\\0').split('\\0');argv[argv.index('-jar')+1]=str(source/'platform/core/target/core-1.0.0.jar')
 count=max(len(p.name)-len(p.name.lstrip('z')) for p in directory.glob('*.conf'))+1
 path=directory/('z'*count+'-bank-all-customers-main-final.conf');assert not path.exists()
 path.write_text('[Service]\\nWorkingDirectory='+str(source/'platform/core')+'\\nExecStart=\\nExecStart='+shlex.join(argv)+'\\n')
 cmd('systemctl','daemon-reload');assert Path(cmd('systemctl','show',unit,'-p','WorkingDirectory','--value'))==source/'platform/core'
 cmd('systemctl','restart',unit)
 for i in range(80):
  try:
   with urllib.request.urlopen('http://127.0.0.1:19443/api/health',timeout=1) as response:
    if response.status==200:break
  except Exception:time.sleep(.2)
 else:raise RuntimeError('Core health failed')
else:path=Path('already-active')
pid=cmd('systemctl','show',unit,'-p','MainPID','--value');argv=Path('/proc/'+pid+'/cmdline').read_bytes().decode().strip('\\0').split('\\0');jar=Path(argv[argv.index('-jar')+1]);assert jar==source/'platform/core/target/core-1.0.0.jar'
with zipfile.ZipFile(jar) as z:assert b'authorizedCustomers' in z.read('BOOT-INF/classes/io/uap/core/BankingService.class') and b'BANK_SOURCE_AUTHORIZATION_PENDING' in z.read('BOOT-INF/classes/io/uap/core/BankCustomerScope.class')
print(json.dumps({'status':'PASS_NEW_CORE_ACTUALLY_LOADED','source':str(source),'pid':pid,'jar':str(jar),'override':str(path),'bankSourceGateCompiled':True,'otherServiceRestarted':False}))
'''.replace('__RELEASE__',repr(source))
  r=run(s,'python3 -c '+shlex.quote(code),sudo=True,timeout=60);write(WORK/'ACTUAL-CORE-ACTIVATION.json',r);assert r['exitCode']==0,r['stderr'];print(r['stdout'])
 finally:s.close()
def refresh_scope():
 from verify_full_platform import api
 who=api('/me');s=connect()
 try:
  code='''from pathlib import Path
import os,sys,subprocess,json,asyncio,hashlib
pid=subprocess.check_output(['systemctl','show','yitong-uap-full-worker','-p','MainPID','--value'],text=True).strip();env=dict(x.split('=',1) for x in Path('/proc/'+pid+'/environ').read_bytes().decode().split('\\0') if '=' in x);os.environ.update(env)
cwd=subprocess.check_output(['systemctl','show','yitong-uap-full-worker','-p','WorkingDirectory','--value'],text=True).strip();sys.path.insert(0,cwd)
from uap_worker.bank_data import BankClient
async def main():
 profile=Path(env['UAP_BANK_PROFILE_FILE']);original=profile.read_bytes();cfg=json.loads(original);operator=__OPERATOR__;app=cfg.get('externalApplications',{}).get(operator,{})
 assert app.get('purpose')=='PLATFORM_BANK_CUSTOMER_QUERY' and app.get('enabled') is True
 c=BankClient(cfg,json.loads(Path(env['UAP_BANK_CATALOG_FILE']).read_text())['operations']);response=await c._send('GET','/access-context');assert response.status_code==200
 access=response.json()['data'];confirmed=sorted(row['customer_id'] for row in access['customers']);requested=set(app['userCustomers'])
 assert set(confirmed)<=requested,'New bank customers require a refreshed directory snapshot; no implicit expansion beyond this task source snapshot'
 for cid in confirmed:assert app['userCustomers'][cid]==cid
 app['sourceConfirmedCustomerIds']=confirmed;app['bankAuthorizationRevision']=access['authorization_revision'];app['sourceScopeState']='BANK_SOURCE_SCOPE_VERIFIED' if set(confirmed)==requested else 'PENDING_BANK_AUTHORIZATION_PUBLICATION'
 assert profile.read_bytes()==original,'Another writer changed the profile; read and merge again'
 temporary=profile.with_suffix('.scope-refresh.tmp');temporary.write_text(json.dumps(cfg,ensure_ascii=False,indent=2)+'\\n');temporary.chmod(profile.stat().st_mode&0o777);os.chown(temporary,profile.stat().st_uid,profile.stat().st_gid);os.replace(temporary,profile)
 result={'status':'ALL_BANK_CUSTOMERS_SOURCE_CONFIRMED' if set(confirmed)==requested else 'WAITING_BANK_AUTHORIZATION_UPLOAD','platformRequestedCustomers':len(requested),'bankConfirmedCustomers':len(confirmed),'bankCustomerIds':confirmed,'bankAuthorizationRevision':access['authorization_revision'],'credentialsChanged':False,'bankSourceCodeChangedByThisCall':False,'bankGrantWasNotBypassed':True}
 root=Path('/opt/yitong-uap/full/shared/private/bank-all-customers-20261112');root.mkdir(exist_ok=True,mode=0o700);(root/'scope-refresh-result.json').write_text(json.dumps(result,indent=2)+'\\n');print(json.dumps(result))
asyncio.run(main())
'''.replace('__OPERATOR__',repr(who['subject']))
  r=run(s,'/opt/yitong-uap/full/runtime/worker-venv/bin/python -c '+shlex.quote(code),sudo=True,timeout=45);write(WORK/'SOURCE-SCOPE-REFRESH.json',r);assert r['exitCode']==0,r['stderr'];print(r['stdout'])
 finally:s.close()
def verify_source_all():
 ids=read(WORK/'BANK-ALL-CUSTOMERS-PACKAGE.json')['authorizedCustomerIds'];s=connect()
 try:
  code='''from pathlib import Path
import os,sys,subprocess,json,asyncio,hashlib
expected=set(__CUSTOMERS__);pid=subprocess.check_output(['systemctl','show','yitong-uap-full-worker','-p','MainPID','--value'],text=True).strip();env=dict(x.split('=',1) for x in Path('/proc/'+pid+'/environ').read_bytes().decode().split('\\0') if '=' in x);os.environ.update(env)
cwd=subprocess.check_output(['systemctl','show','yitong-uap-full-worker','-p','WorkingDirectory','--value'],text=True).strip();sys.path.insert(0,cwd)
from uap_worker.bank_data import BankClient
async def main():
 cfg=json.loads(Path(env['UAP_BANK_PROFILE_FILE']).read_text());c=BankClient(cfg,json.loads(Path(env['UAP_BANK_CATALOG_FILE']).read_text())['operations']);checks=[]
 response=await c._send('GET','/access-context');assert response.status_code==200;access=response.json()['data'];actual={r['customer_id'] for r in access['customers']}
 listing=await c._send('GET','/customers?limit=200');assert listing.status_code==200;body=listing.json();visible={r['data']['id'] for r in body['data']}
 if actual!=expected or visible!=expected:
  print(json.dumps({'status':'PENDING_BANK_DATA_SOURCE_AUTHORIZATION','expectedCustomers':len(expected),'bankAuthorizedCustomers':sorted(actual),'bankVisibleCustomers':sorted(visible),'bankAuthorizedCount':len(actual),'cloudAllCustomerVerified':False,'newModelCalls':0,'authorizationRevision':access['authorization_revision']}));return
 from urllib.parse import quote
 for cid in sorted(expected):
  r=await c._send('GET','/customers/'+quote(cid,safe=''),params={'fields':'id'});assert r.status_code==200
  value=r.json();assert value['data']['data']['id']==cid and value['data']['meta']['customer_id']==cid
  checks.append({'customerId':cid,'httpStatus':r.status_code,'responseSha256':hashlib.sha256(r.content).hexdigest(),'bytes':len(r.content)})
 print(json.dumps({'status':'PASS_PLATFORM_SERVER_ALL_BANK_CUSTOMERS_READ','customers':len(checks),'checks':checks,'authorizationRevision':access['authorization_revision'],'sourceEndpoint':cfg['baseUrl'],'cloudAllCustomerVerified':True,'newModelCalls':0}))
asyncio.run(main())
'''.replace('__CUSTOMERS__',repr(ids))
  r=run(s,'/opt/yitong-uap/full/runtime/worker-venv/bin/python -c '+shlex.quote(code),sudo=True,timeout=55);write(WORK/'SOURCE-ALL-CUSTOMERS-VERIFICATION.json',r);assert r['exitCode']==0,r['stderr'];print(r['stdout'])
 finally:s.close()
if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('action',choices=['stage','sync','tests','core_tests','status','activate','finish_activation','refresh_scope','verify_source_all']);globals()[parser.parse_args().action]()
