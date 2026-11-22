"""Owned immutable full-platform release for the business conversation workspace."""
from pathlib import Path
from datetime import datetime,timezone
import argparse,hashlib,io,json,shlex,sys,tarfile,time
from bank_data_delivery import connect,run,audit,ROOT
PROJECT=Path(__file__).resolve().parents[1]
WORK=Path('D:/CodexRuntime/yitong-universal-agent-platform/question-customer-identity-20261112')
def write(path,value):path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def read(path):return json.loads(path.read_text('utf-8-sig'))
def sha(raw):return hashlib.sha256(raw).hexdigest()
def stamp():return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
def staged():return read(WORK/'staged.json')
def stage():
 if (WORK/'staged.json').exists():print(json.dumps(staged()));return
 target=ROOT+'/releases/'+stamp()+'-question-identity-v1';s=connect()
 try:
  code='''from pathlib import Path
import subprocess,json,shutil
old=Path(subprocess.check_output(['systemctl','show','yitong-uap-full-core','-p','WorkingDirectory','--value'],text=True).strip()).parents[1];target=Path(TARGET)
assert old.parent==target.parent==Path('/opt/yitong-uap/full/releases') and not target.exists()
shutil.copytree(old,target,ignore=shutil.ignore_patterns('target','node_modules','__pycache__','.pytest_cache','dist'))
print(json.dumps({'source':str(target),'previous':str(old)}))
'''.replace('TARGET',repr(target))
  result=run(s,'python3 -c '+shlex.quote(code),sudo=True,timeout=45);write(WORK/'STAGING.json',result);assert result['exitCode']==0,result;value=json.loads(result['stdout']);write(WORK/'staged.json',value);print(result['stdout'])
 finally:s.close()
def restage():
 assert not (WORK/'published.json').exists()
 current=WORK/'staged.json';saved=WORK/'staged-first-activation.json';assert current.exists() and not saved.exists();saved.write_bytes(current.read_bytes());current.unlink();stage()
def sync():
 assert not (WORK/'published.json').exists(),'Published release is immutable'
 claim=read(PROJECT/'reviews/question-customer-identity-20261112-file-claims.json');files={}
 for row in claim['exclusiveFiles']:
  p=PROJECT/row['path']
  if p.is_file():files[row['path']]=p
 dist=PROJECT/'platform/studio/dist'
 if dist.exists():
  for p in dist.rglob('*'):
   if p.is_file():files[p.relative_to(PROJECT).as_posix()]=p
 archive=WORK/('delta-'+stamp()+'.tar.gz');rows=[]
 with tarfile.open(archive,'w:gz') as tar:
  for name,p in files.items():
   assert not p.is_symlink();raw=p.read_bytes();info=tarfile.TarInfo(name);info.size=len(raw);info.mode=0o644;tar.addfile(info,io.BytesIO(raw));rows.append({'path':name,'sha256':sha(raw),'bytes':len(raw)})
 s=connect()
 try:
  remote=ROOT+'/incoming/'+archive.name
  with s.open_sftp() as f:f.put(str(archive),remote)
  code='''from pathlib import Path
import tarfile,hashlib,json
target=Path(TARGET);archive=Path(ARCHIVE)
assert target.parent==Path('/opt/yitong-uap/full/releases') and target.name.endswith('-question-identity-v1')
assert hashlib.sha256(archive.read_bytes()).hexdigest()==DIGEST
with tarfile.open(archive) as tar:
 for m in tar.getmembers():
  assert m.isfile() and not Path(m.name).is_absolute() and '..' not in Path(m.name).parts
  p=target/m.name;assert not p.is_symlink();p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(tar.extractfile(m).read());p.chmod(0o644)
print(json.dumps({'status':'SYNCED_CANDIDATE','files':COUNT,'source':str(target)}))
'''.replace('TARGET',repr(staged()['source'])).replace('ARCHIVE',repr(remote)).replace('DIGEST',repr(sha(archive.read_bytes()))).replace('COUNT',str(len(rows)))
  r=run(s,'python3 -c '+shlex.quote(code),sudo=True,timeout=35);assert r['exitCode']==0,r;write(WORK/'DELTA-SOURCE.json',{'source':staged()['source'],'files':rows});print(r['stdout'])
 finally:s.close()
def core_tests():
 source=staged()['source'];s=connect()
 try:
  script='''set -e
root=/opt/yitong-uap/full
export JAVA_HOME="$root/toolchain/jdk-21.0.9+10"
export PATH="$JAVA_HOME/bin:$root/toolchain/apache-maven-3.9.9/bin:$PATH"
cd SOURCE/platform/core
MAVEN_OPTS=-Xmx768m mvn -B -ntp -o -Dmaven.repo.local="$root/cache/m2" -DargLine=-Xmx768m test package > "$root/incoming/question-identity-core.log" 2>&1
'''.replace('SOURCE',source)
  remote=ROOT+'/incoming/question-identity-core.sh'
  with s.open_sftp() as f:
   with f.open(remote,'w') as out:out.write(script)
  r=run(s,'nohup sudo -n bash '+remote+' > '+ROOT+'/incoming/question-identity-core-status.log 2>&1 < /dev/null &\n',timeout=10);assert r['exitCode']==0;print('CORE_REGRESSION_STARTED')
 finally:s.close()
def status():
 s=connect()
 try:
  r=run(s,'tail -n 28 '+ROOT+'/incoming/question-identity-core.log',sudo=True,timeout=10);write(WORK/'CORE-CURRENT.json',r);print(r['stdout'])
 finally:s.close()
def activate():
 s=connect()
 try:
  code='''from pathlib import Path
import subprocess,json,hashlib,shutil,shlex,time,urllib.request,xml.etree.ElementTree as ET
root=Path('/opt/yitong-uap/full');source=Path(SOURCE);assert source.parent==root/'releases' and source.name.endswith('-question-identity-v1')
log=(root/'incoming/question-identity-core.log').read_text();assert 'BUILD SUCCESS' in log
suites=[ET.parse(p).getroot() for p in (source/'platform/core/target/surefire-reports').glob('TEST-*.xml')];assert sum(int(s.get('failures','0'))+int(s.get('errors','0')) for s in suites)==0 and any(s.get('name','').endswith('BankQuestionIdentityTest') for s in suites)
dist=source/'platform/studio/dist';assert 'content="/platform/"' in (dist/'index.html').read_text() and list((dist/'assets').glob('AgentChatWorkspace-*.js'))
pg='yitong-uap-full-live-postgres-1'
def cmd(*args):return subprocess.check_output(args,text=True,stderr=subprocess.PIPE,timeout=40).strip()
assert cmd('docker','exec',pg,'psql','-U','uap_admin','-d','uap','-t','-A','-c',"SELECT count(*) FROM agent_runs WHERE status IN ('CREATED','RUNNING','APPROVED','CANCEL_REQUESTED')")=='0'
backup=root/'shared/private/question-identity-before-20261112';backup.mkdir(exist_ok=True,mode=0o700)
gateway=Path('/opt/yitong-uap/shared/gateway/compose.yaml');saved=backup/'gateway-compose.json'
if not saved.exists():shutil.copy2(gateway,saved)
unit='yitong-uap-full-core.service';before={k:cmd('systemctl','show',unit,'-p',k,'--value') for k in ['MainPID','WorkingDirectory','ActiveState']};assert before['ActiveState']=='active'
argv=Path('/proc/'+before['MainPID']+'/cmdline').read_bytes().decode().strip('\\0').split('\\0');oldargv=list(argv);argv[argv.index('-jar')+1]=str(source/'platform/core/target/core-1.0.0.jar')
write_default=source/'server/write-form-defaults.py';cmd('python3',str(write_default),str(dist))
compose=json.loads(gateway.read_text());mounts=[x for x in compose['services']['gateway']['volumes'] if x.endswith(':/srv/platform:ro')];assert len(mounts)==1
compose['services']['gateway']['volumes']=[str(dist)+':/srv/platform:ro' if x==mounts[0] else x for x in compose['services']['gateway']['volumes']]
container=json.loads(cmd('docker','inspect','yitong-uap-gateway'))[0];command=['docker','compose','-p',container['Config']['Labels']['com.docker.compose.project'],'-f',str(gateway)]
override=Path('/etc/systemd/system/'+unit+'.d/zzzzzzzzzzzzzzz-question-identity-final.conf');assert not override.exists()
dump=backup/'core-before.dump'
if not dump.exists():
 with dump.open('wb') as out:subprocess.run(['docker','exec',pg,'pg_dump','-U','uap_admin','-d','uap','-Fc'],stdout=out,check=True,timeout=35)
 dump.chmod(0o600)
probe=subprocess.run(['docker','exec','-i',pg,'pg_restore','--list'],input=dump.read_bytes(),capture_output=True,check=True,timeout=10);assert b'agent_runs' in probe.stdout
try:
 override.write_text('[Service]\\nWorkingDirectory='+str(source/'platform/core')+'\\nExecStart=\\nExecStart='+shlex.join(argv)+'\\n')
 cmd('systemctl','daemon-reload');cmd('systemctl','restart',unit)
 for attempt in range(65):
  try:
   with urllib.request.urlopen('http://127.0.0.1:19443/api/health',timeout=1) as response:
    if response.status==200:break
  except Exception:time.sleep(.2)
 else:raise RuntimeError('New core health timeout')
 gateway.write_text(json.dumps(compose,indent=2)+'\\n');cmd(*command,'config','--quiet');cmd(*command,'up','-d','--no-deps','--pull','never','gateway')
except BaseException:
 if override.exists():override.unlink()
 shutil.copy2(saved,gateway);cmd('systemctl','daemon-reload');cmd('systemctl','restart',unit);cmd(*command,'up','-d','--no-deps','--pull','never','gateway');raise
value={'status':'ACTIVATED_PENDING_REAL_USER_FLOW_ACCEPTANCE','source':str(source),'coreJarSha256':hashlib.sha256((source/'platform/core/target/core-1.0.0.jar').read_bytes()).hexdigest(),'coreTests':sum(int(x.get('tests','0')) for x in suites),'backup':str(backup),'override':str(override),'gatewayStatic':str(dist),'otherBusinessChanged':False,'workerRestarted':False,'semanticRestarted':False,'credentialsChanged':False,'databaseSchemaChanged':False}
(backup/'ACTIVATION.json').write_text(json.dumps(value,indent=2)+'\\n');print(json.dumps(value))
'''.replace('SOURCE',repr(staged()['source']))
  r=run(s,'python3 -c '+shlex.quote(code),sudo=True,timeout=60);write(WORK/'ACTIVATION.json',r);assert r['exitCode']==0,r['stderr'];print(r['stdout'])
 finally:s.close()
if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('action',choices=['stage','restage','sync','core_tests','status','activate']);globals()[parser.parse_args().action]()
