"""Checkpointed source sync/build for four owned semantic control fixes."""
from pathlib import Path
import argparse,hashlib,io,json,shlex,tarfile,time
from shared_host_deploy import PROJECT,RUNTIME,connect,run,write,stamp
WORK=RUNTIME/'semantic-controls-20261110';ROOT='/opt/yitong-uap/full'
def staged():return json.loads((WORK/'staged.json').read_text())
def sync():
    if (WORK/'published.json').exists():raise RuntimeError('Published source is immutable')
    claim=json.loads((PROJECT/'reviews/semantic-controls-20261110-file-claims.json').read_text());source=staged()['source'];archive=WORK/('delta-'+stamp()+'.tar.gz');rows=[]
    with tarfile.open(archive,'w:gz') as out:
        for item in claim['exclusiveFiles']:
            path=PROJECT/item['path']
            if not path.is_file():continue
            if path.is_symlink() or getattr(path.lstat(),'st_file_attributes',0)&0x400:raise RuntimeError('Linked source input')
            raw=path.read_bytes();entry=tarfile.TarInfo(item['path']);entry.size=len(raw);entry.mode=0o644;entry.mtime=int(time.time());out.addfile(entry,io.BytesIO(raw));rows.append({'path':item['path'],'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)})
    ssh=connect()
    try:
        remote=ROOT+'/incoming/'+archive.name
        with ssh.open_sftp() as f:f.put(str(archive),remote)
        value=run(ssh,'set -e\ntar -xzf '+shlex.quote(remote)+' -C '+shlex.quote(source)+'\n',sudo=True);assert value['exitCode']==0,value
        write(WORK/'DELTA-SOURCE.json',{'source':source,'files':rows});print(json.dumps({'synced':len(rows)}))
    finally:ssh.close()
def launch(script,name):
    ssh=connect()
    try:
        with ssh.open_sftp() as f:
            with f.open(ROOT+'/incoming/'+name+'.sh','w') as file:file.write(script)
        result=run(ssh,'nohup sudo -n bash '+ROOT+'/incoming/'+name+'.sh > '+ROOT+'/incoming/'+name+'-status.log 2>&1 < /dev/null &\n',timeout=10);assert result['exitCode']==0;print(json.dumps({'launched':name}))
    finally:ssh.close()
def semantic():
    s=staged()['source'];launch(f'''set -e
root={ROOT}
export JAVA_HOME="$root/toolchain/jdk-21.0.9+10"
export PATH="$JAVA_HOME/bin:$root/toolchain/apache-maven-3.9.9/bin:$PATH"
cd {s}/platform/semantic
MAVEN_OPTS=-Xmx768m mvn -B -ntp -o -Dmaven.repo.local="$root/cache/m2" -DargLine=-Xmx768m test package > "$root/incoming/semantic-controls-engine.log" 2>&1
printf 'SEMANTIC_CONTROLS_ENGINE_PASS\\n'
''','semantic-controls-engine')
def tests():
    s=staged()['source'];launch(f'''set -e
root={ROOT}
export JAVA_HOME="$root/toolchain/jdk-21.0.9+10"
export PATH="$JAVA_HOME/bin:$root/toolchain/apache-maven-3.9.9/bin:$root/toolchain/node-v24.11.1-linux-x64/bin:$PATH"
export UAP_HARNESS_NODE="$root/toolchain/node-v24.11.1-linux-x64/bin/node"
export UAP_DSH_ROOT="$root/runtime/dsh"
cd {s}/platform/core
MAVEN_OPTS=-Xmx768m mvn -B -ntp -o -Dmaven.repo.local="$root/cache/m2" -DargLine=-Xmx768m test package > "$root/incoming/semantic-controls-core-final.log" 2>&1
cd {s}/platform/semantic
MAVEN_OPTS=-Xmx768m mvn -B -ntp -o -Dmaven.repo.local="$root/cache/m2" -DargLine=-Xmx768m test package > "$root/incoming/semantic-controls-engine-final.log" 2>&1
cd {s}/platform/worker
$root/runtime/worker-venv/bin/python -m pytest tests integration_mvp/tests -q -p no:cacheprovider --basetemp "$root/cache/semantic-controls-pytest" > "$root/incoming/semantic-controls-worker-final.log" 2>&1
printf 'SEMANTIC_CONTROLS_FULL_REGRESSION_PASS\\n'
''','semantic-controls-final-tests')
def candidate():
    s=staged()['source'];ssh=connect()
    try:
        script='''from pathlib import Path
import os,json,secrets,subprocess,socket,time,urllib.request
root=Path('/opt/yitong-uap/full');source=Path(SOURCE);state=root/'cache/semantic-controls-candidate-20261110';private=root/'shared/private/semantic-controls-candidate-20261110'
if state.exists():raise RuntimeError('Candidate already exists; resume recorded services instead')
for port in [28288,28291,28292]:
 with socket.socket() as probe:probe.bind(('127.0.0.1',port))
state.mkdir();private.mkdir(mode=0o700)
token=secrets.token_urlsafe(36);client={'token':token,'baseUrl':'http://127.0.0.1:29288/api'}
(private/'client.json').write_text(json.dumps(client));(private/'client.json').chmod(0o600)
env={**os.environ,'UAP_SERVICE_TOKEN':token,'UAP_DEV_TOKEN':token,'UAP_DEV_TENANT':'semantic-controls-test','UAP_OUTBOX_ENABLED':'false','UAP_ASYNC_ENABLED':'false','UAP_SEMANTIC_URL':'http://127.0.0.1:28291','UAP_WORKER_URL':'http://127.0.0.1:28292','UAP_CORE_PORT':'28288','UAP_SEMANTIC_PORT':'28291','UAP_SEMANTIC_DATA':str(state/'semantic'),'UAP_DATABASE_URL':'jdbc:h2:file:'+str(state/'core'),'UAP_HARNESS_NODE':str(root/'toolchain/node-v24.11.1-linux-x64/bin/node'),'UAP_DSH_ROOT':str(root/'runtime/dsh'),'PYTHONPATH':str(source/'platform/worker')}
java=str(root/'toolchain/jdk-21.0.9+10/bin/java');records=[]
for name,args in [('semantic',[java,'-Xmx512m','-jar',str(source/'platform/semantic/target/semantic-service-1.0.0.jar')]),('worker',[str(root/'runtime/worker-venv/bin/python'),'-B','-m','uvicorn','uap_worker.app:app','--host','127.0.0.1','--port','28292']),('core',[java,'-Xmx640m','-jar',str(source/'platform/core/target/core-1.0.0.jar')])]:
 log=(state/(name+'.log')).open('wb');p=subprocess.Popen(args,cwd=source/'platform'/name,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True);records.append({'name':name,'pid':p.pid,'cwd':str(source/'platform'/name)});log.close()
(state/'processes.json').write_text(json.dumps(records))
for attempt in range(75):
 try:
  with urllib.request.urlopen('http://127.0.0.1:28288/api/health',timeout=1) as response:
   if response.status==200:break
 except Exception:time.sleep(.4)
else:raise RuntimeError('Candidate not ready; preserve logs')
print(json.dumps({'status':'READY','source':str(source),'stateRoot':str(state),'clientFile':str(private/'client.json'),'ports':[28288,28291,28292],'businessDataChanged':False}))
'''.replace('SOURCE',repr(s))
        result=run(ssh,"python3 - <<'PY'\n"+script+'\nPY\n',sudo=True,timeout=55);write(WORK/'CANDIDATE-START.json',result);assert result['exitCode']==0,result;print(result['stdout'])
        raw=run(ssh,"cat /opt/yitong-uap/full/shared/private/semantic-controls-candidate-20261110/client.json",sudo=True);assert raw['exitCode']==0
        private=RUNTIME/'private/semantic-controls-20261110';private.mkdir(exist_ok=True);(private/'candidate-client.json').write_text(raw['stdout'],encoding='utf-8')
    finally:ssh.close()
def status():
    ssh=connect()
    try:
        result=run(ssh,"python3 - <<'PY'\nfrom pathlib import Path\nimport json\nr=Path('/opt/yitong-uap/full/incoming');print(json.dumps({p.name:p.read_text()[-2500:] for p in r.glob('semantic-controls-*.log')}))\nPY\n",sudo=True);write(WORK/'BUILD-CURRENT.json',result);print(result['stdout'])
    finally:ssh.close()
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['sync','semantic','tests','candidate','status']);a=p.parse_args();globals()[a.action]()
