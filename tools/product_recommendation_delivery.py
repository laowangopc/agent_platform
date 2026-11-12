"""Own full-platform release only; reuse approved SSH and immutable inputs."""
from pathlib import Path
from datetime import datetime,timezone
import io,json,hashlib,tarfile,time,shlex,sys
from bank_data_delivery import connect,run,audit,ROOT
from shared_host_deploy import PROJECT,stamp,write
WORK=Path('D:/CodexRuntime/yitong-universal-agent-platform/product-recommendation-20261112')

def staged():return json.loads((WORK/'staged.json').read_text('utf-8'))

def stage():
    if (WORK/'staged.json').exists():print('Existing candidate retained');return
    release=stamp()+'-product-recommendation-v1';source=ROOT+'/releases/'+release
    s=connect()
    try:
        write(WORK/'protected-before.json',audit(s))
        code='''from pathlib import Path
import subprocess,json,shutil
def cmd(*args):return subprocess.check_output(args,text=True).strip()
previous=Path(cmd('systemctl','show','yitong-uap-full-core','-p','WorkingDirectory','--value')).parents[1];target=Path(TARGET)
assert previous.parent==target.parent==Path('/opt/yitong-uap/full/releases') and not target.exists()
units={u:{k:cmd('systemctl','show',u,'-p',k,'--value') for k in ['MainPID','WorkingDirectory','ActiveState']} for u in ['yitong-uap-full-core','yitong-uap-full-worker','yitong-uap-full-semantic','yitong-uap-full-temporal-worker']}
assert all(x['ActiveState']=='active' for x in units.values())
shutil.copytree(previous,target,ignore=shutil.ignore_patterns('target','node_modules','__pycache__','.pytest_cache','dist'))
shutil.copytree(previous/'platform/studio/dist',target/'platform/studio/dist')
print(json.dumps({'source':str(target),'previous':str(previous),'units':units}))
'''.replace('TARGET',repr(source))
        r=run(s,'python3 -c '+shlex.quote(code),sudo=True,timeout=45);write(WORK/'STAGING.json',r);assert r['exitCode']==0,r;write(WORK/'staged.json',{'release':release,'source':source});print(r['stdout'])
    finally:s.close()

def sync():
    if (WORK/'published.json').exists():raise RuntimeError('Active source is immutable')
    claim=json.loads((PROJECT/'reviews/product-recommendation-20261112-file-claims.json').read_text('utf-8'));files={}
    for row in claim['exclusiveFiles']:
        p=PROJECT/row['path']
        if p.is_file():files[row['path']]=p
        elif p.is_dir():
            for f in p.rglob('*'):
                if f.is_file() and '__pycache__' not in f.parts:files[f.relative_to(PROJECT).as_posix()]=f
    archive=WORK/('source-'+stamp()+'.tar.gz');rows=[]
    with tarfile.open(archive,'w:gz') as tar:
        for name,p in files.items():
            raw=p.read_bytes();assert not p.is_symlink();i=tarfile.TarInfo(name);i.size=len(raw);i.mode=0o644;i.mtime=int(time.time());tar.addfile(i,io.BytesIO(raw));rows.append({'path':name,'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)})
    s=connect()
    try:
        remote=ROOT+'/incoming/'+archive.name
        with s.open_sftp() as f:f.put(str(archive),remote)
        r=run(s,'tar -xzf '+shlex.quote(remote)+' -C '+shlex.quote(staged()['source']),sudo=True,timeout=20);assert r['exitCode']==0,r;write(WORK/'DELTA-SOURCE.json',{'source':staged()['source'],'files':rows});print('synced',len(rows))
    finally:s.close()

def launch(script,name):
    s=connect()
    try:
        with s.open_sftp() as f:
            with f.open(ROOT+'/incoming/'+name+'.sh','w') as target:target.write(script)
        r=run(s,'nohup sudo -n bash '+ROOT+'/incoming/'+name+'.sh > '+ROOT+'/incoming/'+name+'-status.log 2>&1 < /dev/null &\n',timeout=10);assert r['exitCode']==0;print('launched',name)
    finally:s.close()

def tests():
    script='''set -e
root=/opt/yitong-uap/full
export JAVA_HOME="$root/toolchain/jdk-21.0.9+10"
export PATH="$JAVA_HOME/bin:$root/toolchain/apache-maven-3.9.9/bin:$root/toolchain/node-v24.11.1-linux-x64/bin:$PATH"
export UAP_HARNESS_NODE="$root/toolchain/node-v24.11.1-linux-x64/bin/node"
export UAP_DSH_ROOT="$root/runtime/dsh"
cd SOURCE/platform/core
MAVEN_OPTS=-Xmx768m mvn -B -ntp -o -Dmaven.repo.local="$root/cache/m2" -DargLine=-Xmx768m test package > "$root/incoming/product-recommendation-core.log" 2>&1
cd SOURCE/platform/worker
$root/runtime/worker-venv/bin/python -m pytest tests integration_mvp/tests -q -rs -p no:cacheprovider --basetemp "$root/cache/product-recommendation-pytest-v1-20261112" > "$root/incoming/product-recommendation-worker.log" 2>&1
printf 'PRODUCT_RECOMMENDATION_REGRESSION_PASS\\n'
'''.replace('SOURCE',staged()['source'])
    launch(script,'product-recommendation-tests')

if __name__=='__main__':
    action=sys.argv[1];assert action in {'stage','sync','tests'};globals()[action]()
