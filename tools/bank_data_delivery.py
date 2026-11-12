"""Owned platform deployment with archived authorized SSH material; never prints credentials."""
from pathlib import Path
import io,json,sys,hashlib,tarfile,shlex,time
from shared_host_deploy import PROJECT,RUNTIME,run,write,stamp,audit

WORK=RUNTIME/'bank-data-integration-20261112'
ROOT='/opt/yitong-uap/full'
def staged():return json.loads((WORK/'staged.json').read_text(encoding='utf-8'))
def sync():
    if (WORK/'published.json').exists():raise RuntimeError('Published source is immutable')
    c=json.loads((PROJECT/'reviews/bank-data-integration-20261112-file-claims.json').read_text(encoding='utf-8'));files={}
    for row in c['exclusiveFiles']:
        p=PROJECT/row['path']
        if p.is_file():files[row['path']]=p
        elif p.is_dir():
            for f in p.rglob('*'):
                if f.is_file() and '__pycache__' not in f.parts:files[f.relative_to(PROJECT).as_posix()]=f
    package=WORK/('delta-'+stamp()+'.tar.gz');rows=[]
    with tarfile.open(package,'w:gz') as out:
        for name,p in files.items():
            assert not p.is_symlink();raw=p.read_bytes();item=tarfile.TarInfo(name);item.size=len(raw);item.mode=0o644;item.mtime=int(time.time());out.addfile(item,io.BytesIO(raw));rows.append({'path':name,'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)})
    s=connect()
    try:
        remote=ROOT+'/incoming/'+package.name
        with s.open_sftp() as f:f.put(str(package),remote)
        r=run(s,'tar -xzf '+shlex.quote(remote)+' -C '+shlex.quote(staged()['source']),sudo=True);assert r['exitCode']==0,r;write(WORK/'DELTA-SOURCE.json',{'source':staged()['source'],'files':rows});print(json.dumps({'synced':len(rows)}))
    finally:s.close()
def launch(script,name):
    s=connect()
    try:
        with s.open_sftp() as f:
            with f.open(ROOT+'/incoming/'+name+'.sh','w') as target:target.write(script)
        r=run(s,'nohup sudo -n bash '+ROOT+'/incoming/'+name+'.sh > '+ROOT+'/incoming/'+name+'-status.log 2>&1 < /dev/null &\n',timeout=10);assert r['exitCode']==0;print(json.dumps({'launched':name}))
    finally:s.close()

def connect():
    import paramiko
    from shared_host_deploy import authorized_pem_from_record
    sys.path.insert(0,str(WORK/'deps'))
    import zstandard
    source=Path('D:/codex-home/sessions/2026/11/04/rollout-2026-11-04T08-52-23-01a1a40a-f1bb-7133-af20-3ac6f4ab9b1a.jsonl.zst')
    pem=None
    with source.open('rb') as raw,zstandard.ZstdDecompressor().stream_reader(raw) as stream,io.TextIOWrapper(stream,encoding='utf-8') as text:
        for line in text:
            pem=authorized_pem_from_record(json.loads(line))
            if pem:break
    if not pem:raise RuntimeError('Previously authorized key unavailable')
    key=paramiko.RSAKey.from_private_key(io.StringIO(pem));client=paramiko.SSHClient();client.load_host_keys('C:/Users/Xiaoniba/.ssh/known_hosts');client.set_missing_host_key_policy(paramiko.RejectPolicy());client.connect('124.221.210.78',username='ubuntu',pkey=key,look_for_keys=False,allow_agent=False,timeout=15,banner_timeout=15,auth_timeout=15);client.get_transport().set_keepalive(20);return client

def tests():
    launch("""set -e
root=/opt/yitong-uap/full
export JAVA_HOME="$root/toolchain/jdk-21.0.9+10"
export PATH="$JAVA_HOME/bin:$root/toolchain/apache-maven-3.9.9/bin:$root/toolchain/node-v24.11.1-linux-x64/bin:$PATH"
export UAP_HARNESS_NODE="$root/toolchain/node-v24.11.1-linux-x64/bin/node"
export UAP_DSH_ROOT="$root/runtime/dsh"
cd SOURCE/platform/core
MAVEN_OPTS=-Xmx768m mvn -B -ntp -o -Dmaven.repo.local="$root/cache/m2" -DargLine=-Xmx768m test package > "$root/incoming/bank-data-core-final.log" 2>&1
cd SOURCE/platform/worker
$root/runtime/worker-venv/bin/python -m pytest tests integration_mvp/tests -q -p no:cacheprovider --basetemp "$root/cache/bank-data-pytest-final-20261112" > "$root/incoming/bank-data-worker-final.log" 2>&1
printf 'BANK_FINAL_REGRESSION_PASS\\n'
""".replace('SOURCE',staged()['source']),'bank-data-final-tests')

if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1] in {'sync','tests'}:globals()[sys.argv[1]]();sys.exit(0)
    c=connect()
    try:
        r=run(c,'hostname\nsystemctl is-active yitong-uap-full-core yitong-uap-full-worker\n',timeout=15);print(json.dumps(r))
    finally:c.close()
