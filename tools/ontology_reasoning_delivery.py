"""Owned, checkpointed ontology release tooling. Existing business services are protected."""
from __future__ import annotations
import argparse, hashlib, io, json, shlex, tarfile, time
from pathlib import Path
from shared_host_deploy import connect, run, audit, write, PROJECT, RUNTIME, stamp

WORK=RUNTIME/'ontology-reasoning-20261109'
ROOT='/opt/yitong-uap/full'

def staged():return json.loads((WORK/'staged.json').read_text(encoding='utf-8'))
def sync():
    source=staged()['source'];claim=json.loads((PROJECT/'reviews/ontology-reasoning-20261109-file-claims.json').read_text(encoding='utf-8'))
    if (WORK/'published.json').exists():raise RuntimeError('Published sources are immutable')
    archive=WORK/('delta-'+stamp()+'.tar.gz');rows=[]
    with tarfile.open(archive,'w:gz') as package:
        for row in claim['exclusiveFiles']:
            path=PROJECT/row['path']
            if not path.is_file():continue
            if path.is_symlink() or getattr(path.lstat(),'st_file_attributes',0)&0x400:raise RuntimeError('Linked source')
            raw=path.read_bytes();entry=tarfile.TarInfo(row['path']);entry.size=len(raw);entry.mode=0o644;entry.mtime=int(time.time());package.addfile(entry,io.BytesIO(raw));rows.append({'path':row['path'],'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)})
    ssh=connect()
    try:
        remote=ROOT+'/incoming/'+archive.name
        with ssh.open_sftp() as sftp:sftp.put(str(archive),remote)
        result=run(ssh,'set -e\nsha256sum '+shlex.quote(remote)+'\ntar -xzf '+shlex.quote(remote)+' -C '+shlex.quote(source)+'\n',sudo=True)
        if result['exitCode'] or not result['stdout'].startswith(hashlib.sha256(archive.read_bytes()).hexdigest()):raise RuntimeError('Source sync failed')
        write(WORK/'DELTA-SOURCE-MANIFEST.json',{'source':source,'archive':str(archive),'files':rows});print(json.dumps({'synced':len(rows),'source':source}))
    finally:ssh.close()

def tests():
    source=staged()['source'];tag=stamp()
    script=f'''set -e
root={ROOT}
export JAVA_HOME="$root/toolchain/jdk-21.0.9+10"
export PATH="$JAVA_HOME/bin:$root/toolchain/apache-maven-3.9.9/bin:$root/toolchain/node-v24.11.1-linux-x64/bin:$PATH"
export npm_config_cache="$root/cache/npm"
export UAP_HARNESS_NODE="$root/toolchain/node-v24.11.1-linux-x64/bin/node"
export UAP_DSH_ROOT="$root/runtime/dsh"
cd {source}/platform/core
MAVEN_OPTS=-Xmx768m mvn -B -ntp -o -Dmaven.repo.local="$root/cache/m2" -DargLine=-Xmx768m test package > "$root/incoming/ontology-core-full.log" 2>&1
cd {source}/platform/semantic
MAVEN_OPTS=-Xmx768m mvn -B -ntp -Dmaven.repo.local="$root/cache/m2" -DargLine=-Xmx768m test package > "$root/incoming/ontology-semantic-full.log" 2>&1
cd {source}/platform/worker
$root/runtime/worker-venv/bin/python -m pytest tests integration_mvp/tests -q -p no:cacheprovider --basetemp "$root/cache/ontology-full-{tag}" > "$root/incoming/ontology-worker-full.log" 2>&1
cd {source}/platform/studio
npm ci --offline --ignore-scripts > "$root/incoming/ontology-studio-deps.log" 2>&1
UAP_STUDIO_BASE=/platform/ npm run build > "$root/incoming/ontology-studio-full.log" 2>&1
printf 'ONTOLOGY_FULL_BUILD_PASS\\n'
'''
    launch(script,'ontology-full-build')

def launch(script,name):
    ssh=connect()
    try:
        with ssh.open_sftp() as sftp:
            with sftp.open(ROOT+'/incoming/'+name+'.sh','w') as target:target.write(script)
        result=run(ssh,'nohup sudo -n bash '+ROOT+'/incoming/'+name+'.sh > '+ROOT+'/incoming/'+name+'-status.log 2>&1 < /dev/null &\n',timeout=10)
        if result['exitCode']:raise RuntimeError('Build did not launch')
        print(json.dumps({'launched':name}))
    finally:ssh.close()

def status():
    ssh=connect()
    try:
        result=run(ssh,"python3 - <<'PY'\nimport pathlib,json\nr=pathlib.Path('/opt/yitong-uap/full/incoming');names=['ontology-full-build-status.log','ontology-core-full.log','ontology-semantic-full.log','ontology-worker-full.log','ontology-studio-deps.log','ontology-studio-full.log'];print(json.dumps({n:(r/n).read_text()[-2500:] if (r/n).exists() else 'NOT_STARTED' for n in names}))\nPY\n",sudo=True)
        write(WORK/'BUILD-CURRENT.json',result);print(result['stdout'])
    finally:ssh.close()

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['sync','tests','status']);args=parser.parse_args();globals()[args.action]()
