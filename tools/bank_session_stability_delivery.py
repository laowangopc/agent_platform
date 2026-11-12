"""Scoped Worker/API release; narrative failure evidence remains separate from verified bank decisions."""
from pathlib import Path
from datetime import datetime,timezone
import argparse,hashlib,io,json,shlex,tarfile
from bank_data_delivery import connect,run,audit
PROJECT=Path(__file__).resolve().parents[1]
WORK=Path('D:/CodexRuntime/yitong-universal-agent-platform/bank-session-stability-20261112')
ROOT='/opt/yitong-uap/full';CLAIM=PROJECT/'reviews/bank-session-stability-20261112-file-claims.json'
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def write(p,v):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def remote(code,label,timeout=45):
 s=connect()
 try:r=run(s,"python3 - <<'PY'\n"+code+'\nPY',sudo=True,timeout=timeout)
 finally:s.close()
 if r['exitCode']:write(WORK/(label+'-FAILURE.json'),r);raise RuntimeError(r['stderr'][-1400:])
 v=json.loads(r['stdout']);write(WORK/(label+'.json'),v);return v
def stage():
 if (WORK/'STAGED.json').exists():print(json.dumps(read(WORK/'STAGED.json')));return
 hashes={r['path']:r['sha256'] for r in read(WORK/'BASELINE.json')['files']};stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
 code=r'''from pathlib import Path
import json,hashlib,subprocess,shutil
root=Path('/opt/yitong-uap/full');stamp=__STAMP__
def cwd(u):return Path(subprocess.check_output(['systemctl','show',u,'-p','WorkingDirectory','--value'],text=True).strip())
oldworker=cwd('yitong-uap-full-worker');oldapi=cwd('yitong-uap-api');worker=root/'releases'/(stamp+'-bank-session-stability-worker-v1');api=root/'releases'/(stamp+'-bank-session-stability-api-v5');assert oldapi.parent==oldworker.parents[2]==root/'releases' and not worker.exists() and not api.exists()
for name,expected in __HASHES__.items():
 if name.startswith('platform/worker/uap_worker/'):p=oldworker/Path(name).relative_to('platform/worker')
 elif name=='server/bank_external.py' or name.startswith('resources/bank-external-api'):p=oldapi/name
 else:continue
 assert hashlib.sha256(p.read_bytes()).hexdigest()==expected,'Live file differs from baseline '+name
ignore=shutil.ignore_patterns('target','node_modules','dist','__pycache__','.pytest_cache','.git','build-evidence-before-*');shutil.copytree(oldworker.parents[1],worker,ignore=ignore);shutil.copytree(oldapi,api,ignore=ignore)
print(json.dumps({'worker':str(worker),'api':str(api),'previousWorker':str(oldworker),'previousApi':str(oldapi)}))
'''.replace('__STAMP__',repr(stamp)).replace('__HASHES__',repr(hashes));v=remote(code,'STAGED');print(json.dumps(v))
def sync():
 assert not (WORK/'ACTIVATION.json').exists(),'Active releases are immutable';staged=read(WORK/'STAGED.json');archive=WORK/'delta.tar.gz';files={}
 for row in read(CLAIM)['exclusiveFiles']:
  p=PROJECT/row['path']
  if p.is_file():files[row['path']]=p
 rows=[]
 with tarfile.open(archive,'w:gz') as z:
  for name,p in files.items():
   assert not p.is_symlink();raw=p.read_bytes();m=tarfile.TarInfo(name);m.size=len(raw);m.mode=0o644;m.mtime=int(datetime.now(timezone.utc).timestamp());z.addfile(m,io.BytesIO(raw));rows.append({'path':name,'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)})
 s=connect()
 try:
  target=ROOT+'/incoming/bank-session-stability-delta.tar.gz'
  with s.open_sftp() as f:f.put(str(archive),target)
  for path in [staged['worker'],staged['api']]:
   r=run(s,'tar -xzf '+shlex.quote(target)+' -C '+shlex.quote(path),sudo=True);assert r['exitCode']==0,r['stderr']
 finally:s.close()
 write(WORK/'SOURCE-MANIFEST.json',{'files':rows});print(json.dumps({'synced':len(rows)}))
def tests():
 staged=read(WORK/'STAGED.json');revision=datetime.now(timezone.utc).strftime('%H%M%S');script='''set -e
root=/opt/yitong-uap/full
export PATH="$root/toolchain/node-v24.11.1-linux-x64/bin:$PATH"
export UAP_HARNESS_NODE="$root/toolchain/node-v24.11.1-linux-x64/bin/node"
export UAP_DSH_ROOT="$root/runtime/dsh"
cd WORKER/platform/worker
$root/runtime/worker-venv/bin/python -m pytest tests integration_mvp/tests -q -rs -p no:cacheprovider --basetemp "$root/cache/bank-session-stability-tests-REVISION" > "$root/incoming/bank-session-stability-worker.log" 2>&1
'''.replace('WORKER',staged['worker']).replace('REVISION',revision);s=connect()
 try:
  prior=ROOT+'/incoming/bank-session-stability-worker.log';r=run(s,'if test -f '+shlex.quote(prior)+'; then cp '+shlex.quote(prior)+' '+shlex.quote(prior+'.before-'+revision)+'; fi',sudo=True,timeout=10);assert r['exitCode']==0
  path=ROOT+'/incoming/bank-session-stability-tests.sh'
  with s.open_sftp() as f:
   with f.open(path,'w') as out:out.write(script)
  r=run(s,'nohup sudo -n bash '+path+' > '+ROOT+'/incoming/bank-session-stability-tests-status.log 2>&1 < /dev/null &\n',timeout=10);assert r['exitCode']==0
 finally:s.close()
 print('WORKER_FULL_REGRESSION_STARTED')
def status():
 v=remote("from pathlib import Path\nimport json\np=Path('/opt/yitong-uap/full/incoming/bank-session-stability-worker.log');print(json.dumps({'worker':'\\n'.join(p.read_text().splitlines()[-19:]) if p.exists() else 'NOT_STARTED'}))\n",'BUILD-STATUS',15);print(json.dumps(v,ensure_ascii=False))
def activate():
 assert not (WORK/'ACTIVATION.json').exists();stage=read(WORK/'STAGED.json');manifest=read(WORK/'SOURCE-MANIFEST.json');s=connect()
 try:write(WORK/'PROTECTED-BEFORE.json',audit(s))
 finally:s.close()
 code=r'''from pathlib import Path
import subprocess,json,hashlib,urllib.request,time
root=Path('/opt/yitong-uap/full');stage=__STAGE__;manifest=__MANIFEST__;worker=Path(stage['worker']);api=Path(stage['api'])
def cmd(*args):return subprocess.check_output(args,text=True,stderr=subprocess.PIPE,timeout=35).strip()
def state(u):return {k:cmd('systemctl','show',u,'-p',k,'--value') for k in ['MainPID','ActiveState','WorkingDirectory']}
def env(u):return dict(x.split('=',1) for x in (Path('/proc')/state(u)['MainPID']/'environ').read_bytes().decode().strip(chr(0)).split(chr(0)))
def get(url,headers=None):
 with urllib.request.urlopen(urllib.request.Request(url,headers=headers or {}),timeout=5) as r:return json.load(r)
def wait(url,valid):
 for _ in range(45):
  try:
   if valid(get(url)):return
  except Exception:pass
  time.sleep(.25)
 raise RuntimeError('Readiness failure '+url)
log=(root/'incoming/bank-session-stability-worker.log').read_text();assert 'passed' in log and '1 skipped' in log and 'failed' not in log
for folder in [worker,api]:
 for row in manifest['files']:assert hashlib.sha256((folder/row['path']).read_bytes()).hexdigest()==row['sha256'],row['path']
units=['yitong-uap-full-worker.service','yitong-uap-api.service'];before={u:state(u) for u in units};assert before[units[0]]['WorkingDirectory']==stage['previousWorker'] and before[units[1]]['WorkingDirectory']==stage['previousApi']
assert cmd('docker','exec','yitong-uap-full-live-postgres-1','psql','-U','uap_admin','-d','uap','-t','-A','-c',"SELECT count(*) FROM agent_runs WHERE status IN ('CREATED','RUNNING','APPROVED','CANCEL_REQUESTED')")=='0','Live run active; defer release'
protected={u:state(u) for u in ['yitong-uap-full-core','yitong-uap-full-temporal-worker','yitong-product-studio','yitong-uap-full-dsh']}
apienv=env(units[1]);settings=json.loads(Path(apienv['YITONG_UAP_SETTINGS']).read_text());token=Path(settings['adminTokenFile']).read_text().strip();assert not [x for x in get('http://127.0.0.1:18095/api/admin/runs',{'Authorization':'Bearer '+token}) if x.get('status') in ['CREATED','RUNNING']]
we=env(units[0]);caps=get('http://127.0.0.1:19444/capabilities',{'X-UAP-Service-Token':we['UAP_SERVICE_TOKEN']});profile=root/'shared/bank-data-private-20261112/profile.json';beforehash=hashlib.sha256(profile.read_bytes()).hexdigest();assert len(json.loads(profile.read_bytes())['externalApplications']['mobile-bank-p3401000002']['userCustomers'])==22
release=json.loads(Path(apienv['UAP_API_RELEASE_FILE']).read_text());release.update(release=api.name,sourceScope='Compact verified recommendation explanation, explicit explanation degradation; fixed tools and decisions unchanged');rf=root/'shared'/('api-release-'+api.name+'.json');rf.write_text(json.dumps(release,indent=2)+'\n');rf.chmod(0o644)
backup=root/'shared/private/bank-session-stability-before-20261112';assert not backup.exists();backup.mkdir(mode=0o700);name='zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz-session-stability.conf';specs={units[0]:'[Service]\nWorkingDirectory='+str(worker/'platform/worker')+'\n',units[1]:'[Service]\nWorkingDirectory='+str(api)+'\nEnvironment=UAP_API_RELEASE_FILE='+str(rf)+'\n'};added=[]
try:
 for unit,text in specs.items():
  p=Path('/etc/systemd/system')/(unit+'.d')/name;assert not p.exists();p.write_text(text);added.append(p)
 cmd('systemctl','daemon-reload');cmd('systemctl','restart',units[0]);wait('http://127.0.0.1:19444/health',lambda x:x.get('status')=='UP');cmd('systemctl','restart',units[1]);wait('http://127.0.0.1:18095/api/open/v1/banking/openapi.json',lambda x:x.get('info',{}).get('version')=='2.2.0')
 assert caps==get('http://127.0.0.1:19444/capabilities',{'X-UAP-Service-Token':we['UAP_SERVICE_TOKEN']})
 assert hashlib.sha256(profile.read_bytes()).hexdigest()==beforehash
 for u,value in protected.items():assert state(u)==value,'Protected service changed '+u
except BaseException:
 for p in added:p.unlink()
 cmd('systemctl','daemon-reload')
 for u in units:cmd('systemctl','restart',u)
 raise
out={'status':'ACTIVATED_PENDING_REPEATED_REAL_SESSION_VERIFICATION','stage':stage,'beforeUnits':before,'afterUnits':{u:state(u) for u in units},'protectedUnits':protected,'overrides':[str(p) for p in added],'profileSha256Unchanged':beforehash,'workerTests':log.splitlines()[-1],'capabilityManifestUnchanged':True,'coreUnchanged':True,'bankScopeCount':22,'rollback':'Remove only these two systemd overrides and restart only Worker and API; no customer configuration or DB restore.'};(backup/'ACTIVATION.json').write_text(json.dumps(out,indent=2)+'\n');print(json.dumps(out))
'''.replace('__STAGE__',repr(stage)).replace('__MANIFEST__',repr(manifest));v=remote(code,'ACTIVATION',60)
 s=connect()
 try:after=audit(s)
 finally:s.close()
 before=read(WORK/'PROTECTED-BEFORE.json');write(WORK/'PROTECTED-AFTER.json',after);assert before['containers']==after['containers'] and before['configs']==after['configs'];write(WORK/'SERVICE-PROTECTION.json',{'otherBusinessContainers':len(after['containers']),'unchanged':True,'gatewayChanged':False,'coreUnchanged':True,'protectedUnits':v['protectedUnits']});print(json.dumps({'status':v['status'],'workerTests':v['workerTests'],'coreUnchanged':True}))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['stage','sync','tests','status','activate']);globals()[p.parse_args().action]()
