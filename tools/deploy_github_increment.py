"""Publish the owned Worker and entire Studio with immutable curated source/asset manifests."""
from pathlib import Path
import argparse,hashlib,io,json,os,shlex,tarfile
from shared_host_deploy import connect,run,write,RUNTIME,PROJECT,stamp
import deploy_design_plugin as base
WORK=RUNTIME/os.environ.get('UAP_CURATED_RELEASE_TASK','github-incremental-20261106');ROOT='/opt/yitong-uap/full';base.WORK=WORK
def stage():
 WORK.mkdir(exist_ok=True)
 if (WORK/'published.json').exists():raise RuntimeError('Published release is sealed')
 p=WORK/'staged.json'
 if p.exists():value=json.loads(p.read_text())
 else:value={'release':stamp()+'-curated-resources-v1'};value['source']=ROOT+'/releases/'+value['release'];write(p,value)
 ssh=connect()
 try:
  base.sync(ssh,value['source']);record=json.loads((WORK/'SOURCE-FILES.json').read_text());extra=[]
  with tarfile.open(WORK/'curated-resources.tar.gz','w:gz') as archive:
   for folder,dirs,names in os.walk(PROJECT/'resources/github-incremental-20261106',followlinks=False):
    dirs[:]=[name for name in dirs if name not in {'node_modules','__pycache__','.git'}]
    for name in names:
     p=Path(folder)/name
     if p.suffix=='.pyc':continue
     assert not p.is_symlink() and not getattr(p.lstat(),'st_file_attributes',0)&0x400
     raw=p.read_bytes();rel=p.relative_to(PROJECT).as_posix();info=tarfile.TarInfo(rel);info.size=len(raw);info.mode=0o644;archive.addfile(info,io.BytesIO(raw));extra.append({'path':rel,'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()})
   fixture=PROJECT/'resources/curated-20261106/ASSETS.json';raw=fixture.read_bytes();rel=fixture.relative_to(PROJECT).as_posix();info=tarfile.TarInfo(rel);info.size=len(raw);info.mode=0o644;archive.addfile(info,io.BytesIO(raw));extra.append({'path':rel,'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()})
  with ssh.open_sftp() as s:s.put(str(WORK/'curated-resources.tar.gz'),ROOT+'/incoming/curated-resources.tar.gz')
  r=run(ssh,'tar -xzf '+ROOT+'/incoming/curated-resources.tar.gz -C '+shlex.quote(value['source'])+'\n',sudo=True);assert r['exitCode']==0,r['stderr']
  record['files'].extend(extra);record['resourceArchiveSha256']=hashlib.sha256((WORK/'curated-resources.tar.gz').read_bytes()).hexdigest();write(WORK/'SOURCE-FILES.json',record);print(json.dumps({**value,'sourceFiles':len(record['files']),'resourceFiles':len(extra)}))
 finally:ssh.close()
def build():
 value=json.loads((WORK/'staged.json').read_text());source=value['source'];logroot=ROOT+'/incoming/curated-resources/'+value['release'];ssh=connect()
 script=f'''set -e
mkdir -p {logroot}
export PATH="{ROOT}/toolchain/node-v24.11.1-linux-x64/bin:$PATH"
export JAVA_HOME="{ROOT}/toolchain/jdk-21.0.9+10"
export PATH="$JAVA_HOME/bin:{ROOT}/toolchain/apache-maven-3.9.9/bin:$PATH"
export npm_config_cache="{ROOT}/cache/npm"
export UAP_DSH_ROOT="{ROOT}/runtime/dsh"
export UAP_HARNESS_NODE="{ROOT}/toolchain/node-v24.11.1-linux-x64/bin/node"
cd {source}/platform/worker
{ROOT}/runtime/worker-venv/bin/python -m pytest tests integration_mvp/tests -q --basetemp {ROOT}/cache/curated-tests-{value['release']} -p no:cacheprovider --junitxml {logroot}/worker.xml > {logroot}/worker-tests.log 2>&1
cd {source}/platform/core
MAVEN_OPTS=-Xmx768m mvn -B -ntp -Dmaven.repo.local={ROOT}/cache/m2 -DargLine=-Xmx768m test package > {logroot}/core-build.log 2>&1
cd {source}/platform/studio
npm ci --ignore-scripts > {logroot}/studio-deps.log 2>&1
UAP_STUDIO_BASE=/platform/ npm run build > {logroot}/studio-build.log 2>&1
printf 'CURATED_RESOURCES_BUILD_PASS\\n'
'''
 try:
  with ssh.open_sftp() as s:
   with s.open(ROOT+'/incoming/curated-platform-build.sh','w') as f:f.write(script)
  print(run(ssh,'install -d -m 0755 '+logroot+'\nnohup sudo -n bash '+ROOT+'/incoming/curated-platform-build.sh > '+logroot+'/build.log 2>&1 < /dev/null &\n',timeout=10))
 finally:ssh.close()
def status():
 value=json.loads((WORK/'staged.json').read_text());ssh=connect();folder=ROOT+'/incoming/curated-resources/'+value['release']
 try:
  r=run(ssh,"python3 - <<'PY'\nimport json,pathlib\np=pathlib.Path("+repr(folder)+");print(json.dumps({n:(p/n).read_text()[-3500:] if (p/n).exists() else 'NOT_STARTED' for n in ['build.log','worker-tests.log','core-build.log','studio-build.log']}))\nPY",sudo=True);write(WORK/'build-current.json',r);print(r)
 finally:ssh.close()
if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('action',choices=['stage','build','status']);args=parser.parse_args();globals()[args.action]()
