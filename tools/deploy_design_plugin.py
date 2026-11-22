"""Upgrade only owned full-platform services; preserve legacy API and Product Studio."""
from __future__ import annotations
import argparse,hashlib,io,json,os,pathlib,shlex,tarfile
from shared_host_deploy import connect,run,audit,write,RUNTIME,PROJECT,stamp
WORK=RUNTIME/'design-assets-demo-plugin-20261105';REMOTE='/opt/yitong-uap/full'

def sync(ssh,source):
    files=[];archive=WORK/'source.tar.gz'
    with tarfile.open(archive,'w:gz') as package:
        for root in ['platform','server','tools','docs','tests','examples']:
            for folder,dirs,names in os.walk(PROJECT/('legacy' if root=='server' else root),followlinks=False):
                dirs[:]=[n for n in dirs if n not in {'node_modules','target','dist','.venv','.git','__pycache__','.pytest_cache'}]
                for name in sorted(names):
                    p=pathlib.Path(folder)/name
                    if p.suffix in {'.pyc','.tsbuildinfo','.log'}:continue
                    if p.is_symlink() or getattr(p.lstat(),'st_file_attributes',0)&0x400:raise RuntimeError('Linked release source')
                    rel=p.relative_to(PROJECT).as_posix();rel='server/'+rel[7:] if rel.startswith('legacy/') else rel;raw=p.read_bytes();entry=tarfile.TarInfo(rel);entry.size=len(raw);entry.mtime=int(p.stat().st_mtime);entry.mode=0o644;package.addfile(entry,io.BytesIO(raw));files.append({'path':rel,'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)})
        for name in ['README.md','AGENTS.md','SOURCE-MANIFEST.json','SOURCE-REVISION.json','SOURCE-DELIVERY.md']:
            p=PROJECT/name
            if not p.exists():continue
            if p.is_symlink() or getattr(p.lstat(),'st_file_attributes',0)&0x400:raise RuntimeError('Linked release metadata')
            raw=p.read_bytes();entry=tarfile.TarInfo(name);entry.size=len(raw);entry.mode=0o644;package.addfile(entry,io.BytesIO(raw));files.append({'path':name,'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)})
    with ssh.open_sftp() as f:f.put(str(archive),REMOTE+'/incoming/design-source.tar.gz')
    r=run(ssh,'set -e\ninstall -d -m 0755 '+shlex.quote(source)+'\ntar -xzf '+REMOTE+'/incoming/design-source.tar.gz -C '+shlex.quote(source)+'\n',sudo=True)
    if r['exitCode']:raise RuntimeError('Source stage failed')
    write(WORK/'SOURCE-FILES.json',{'remote':source,'files':files,'archiveSha256':hashlib.sha256(archive.read_bytes()).hexdigest()});return len(files)

def stage():
    WORK.mkdir(parents=True,exist_ok=True);record=WORK/'staged.json'
    if (WORK/'published.json').exists():raise RuntimeError('Published release immutable')
    if record.exists():value=json.loads(record.read_text())
    else:value={'release':stamp()+'-design-v1'};value['source']=REMOTE+'/releases/'+value['release'];write(record,value)
    ssh=connect()
    try:count=sync(ssh,value['source']);print(json.dumps({**value,'sourceFiles':count}))
    finally:ssh.close()

BUILD=r'''
set -e
root=/opt/yitong-uap/full
export PATH="$root/toolchain/node-v24.11.1-linux-x64/bin:$PATH"
export npm_config_cache="$root/cache/npm"
export npm_config_registry=https://registry.npmjs.org
mkdir -p "$root/runtime/design-browser-deps" "$root/shared/data/browser-jobs"
cd "$root/runtime/design-browser-deps"
if [ ! -f package.json ]; then printf '{"name":"uap-design-browser","private":true}' > package.json; fi
npm install --ignore-scripts --save-exact playwright@1.62.1 > "$root/incoming/design-browser-deps.log" 2>&1
cd SOURCE/platform/studio
npm ci --ignore-scripts > "$root/incoming/design-studio-deps.log" 2>&1
UAP_STUDIO_BASE=/platform/ npm run build > "$root/incoming/design-studio-build.log" 2>&1 &
studio_pid=$!
export JAVA_HOME="$root/toolchain/jdk-21.0.9+10"
export PATH="$JAVA_HOME/bin:$root/toolchain/apache-maven-3.9.9/bin:$PATH"
cd SOURCE/platform/core
MAVEN_OPTS=-Xmx768m mvn -B -ntp -Dmaven.repo.local="$root/cache/m2" -DargLine=-Xmx768m test package > "$root/incoming/design-core-build.log" 2>&1 &
core_pid=$!
cd SOURCE/platform/worker
$root/runtime/worker-venv/bin/python -m pytest tests integration_mvp/tests -q --basetemp "$root/cache/design-plugin-tests-TESTID" -p no:cacheprovider > "$root/incoming/design-worker-tests.log" 2>&1
wait "$studio_pid"
wait "$core_pid"
printf 'DESIGN_BUILD_PASS\n'
'''

def build():
    value=json.loads((WORK/'staged.json').read_text());script=BUILD.replace('SOURCE',shlex.quote(value['source'])).replace('TESTID',stamp());ssh=connect()
    try:
        with ssh.open_sftp() as f:
            with f.open(REMOTE+'/incoming/design-build.sh','w') as handle:handle.write(script)
        r=run(ssh,'nohup sudo -n bash '+REMOTE+'/incoming/design-build.sh > '+REMOTE+'/incoming/design-build.log 2>&1 < /dev/null &\n',timeout=10);print(r)
    finally:ssh.close()

def status():
    ssh=connect()
    try:
        script="python3 - <<'PY'\nimport pathlib,json\nr=pathlib.Path('/opt/yitong-uap/full/incoming');names=['design-build.log','design-browser-deps.log','design-studio-build.log','design-core-build.log','design-worker-tests.log'];print(json.dumps({n:(r/n).read_text()[-1600:] if (r/n).exists() else 'NOT_STARTED' for n in names}))\nPY\n"
        r=run(ssh,script,sudo=True);write(WORK/'build-current.json',r);print(r)
    finally:ssh.close()

def activate():
    value=json.loads((WORK/'staged.json').read_text());ssh=connect()
    try:
        write(WORK/'host-pre-activate.json',audit(ssh))
        r=run(ssh,'python3 '+shlex.quote(value['source']+'/server/activate-design-plugin.py')+' '+shlex.quote(value['source'])+'\n',sudo=True,timeout=55);write(WORK/'activation.json',r);print(r)
    finally:ssh.close()

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['stage','build','status','activate']);args=parser.parse_args();globals()[args.action]()
