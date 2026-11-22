"""Publish owned Worker and complete Studio; keep Core/identity/legacy services unchanged."""
from pathlib import Path
import argparse,json,hashlib,io,tarfile,shlex,os,time
from shared_host_deploy import connect,run,write,audit,RUNTIME,PROJECT,stamp
import deploy_design_plugin as base
WORK=RUNTIME/'generic-capabilities-20261105';ROOT='/opt/yitong-uap/full';base.WORK=WORK

def stage():
 WORK.mkdir(exist_ok=True)
 if (WORK/'published.json').exists():raise RuntimeError('Sealed release immutable')
 record=WORK/'staged.json'
 if record.exists():value=json.loads(record.read_text())
 else:
  value={'release':stamp()+'-generic-capabilities-v1'};value['source']=ROOT+'/releases/'+value['release'];write(record,value)
 ssh=connect()
 try:
  base.sync(ssh,value['source']);source=json.loads((WORK/'SOURCE-FILES.json').read_text());extra=[]
  archive=WORK/'resources.tar.gz'
  with tarfile.open(archive,'w:gz') as target:
   for folder,dirs,names in os.walk(PROJECT/'resources/github-20261105',followlinks=False):
    for name in sorted(names):
     p=Path(folder)/name
     if p.suffix=='.pyc':continue
     assert not p.is_symlink() and not getattr(p.lstat(),'st_file_attributes',0)&0x400
     raw=p.read_bytes();rel=p.relative_to(PROJECT).as_posix();rel='server/'+rel[7:] if rel.startswith('legacy/') else rel;member=tarfile.TarInfo(rel);member.size=len(raw);member.mode=0o644;target.addfile(member,io.BytesIO(raw));extra.append({'path':rel,'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)})
  with ssh.open_sftp() as channel:channel.put(str(archive),ROOT+'/incoming/generic-resources.tar.gz')
  result=run(ssh,'tar -xzf '+ROOT+'/incoming/generic-resources.tar.gz -C '+shlex.quote(value['source'])+'\n',sudo=True);assert result['exitCode']==0
  source['files'].extend(extra);source['resourceArchiveSha256']=hashlib.sha256(archive.read_bytes()).hexdigest();write(WORK/'SOURCE-FILES.json',source)
  print(json.dumps({**value,'sourceFiles':len(source['files']),'resourceFiles':len(extra)}))
 finally:ssh.close()

def build():
 source=json.loads((WORK/'staged.json').read_text())['source'];ssh=connect();ident=stamp()
 script=f'''set -e
root={ROOT}
export PATH="$root/toolchain/node-v24.11.1-linux-x64/bin:$PATH"
export npm_config_cache="$root/cache/npm"
export npm_config_registry=https://registry.npmjs.org
export UAP_DSH_ROOT="$root/runtime/dsh"
export UAP_HARNESS_NODE="$root/toolchain/node-v24.11.1-linux-x64/bin/node"
cd {shlex.quote(source)}/platform/worker
$root/runtime/worker-venv/bin/python -m pytest tests integration_mvp/tests -q --basetemp "$root/cache/generic-tests-{ident}" -p no:cacheprovider --junitxml "$root/incoming/generic-worker.xml" > "$root/incoming/generic-worker.log" 2>&1
cd {shlex.quote(source)}/platform/studio
npm ci --ignore-scripts > "$root/incoming/generic-studio-deps.log" 2>&1
UAP_STUDIO_BASE=/platform/ npm run build > "$root/incoming/generic-studio-build.log" 2>&1
printf 'GENERIC_CAPABILITIES_BUILD_PASS\\n'
'''
 try:
  with ssh.open_sftp() as channel:
   with channel.open(ROOT+'/incoming/generic-build.sh','w') as f:f.write(script)
  print(run(ssh,'nohup sudo -n bash '+ROOT+'/incoming/generic-build.sh > '+ROOT+'/incoming/generic-build.log 2>&1 < /dev/null &\n',timeout=10))
 finally:ssh.close()

def status():
 ssh=connect()
 try:
  result=run(ssh,"python3 - <<'PY'\nimport pathlib,json\np=pathlib.Path('/opt/yitong-uap/full/incoming');print(json.dumps({n:(p/n).read_text()[-2500:] if (p/n).exists() else 'NOT_STARTED' for n in ['generic-build.log','generic-worker.log','generic-studio-build.log']}))\nPY",sudo=True);write(WORK/'build-current.json',result);print(result)
 finally:ssh.close()

def activate():
 from verify_full_platform import api
 overview=api('/workbench/overview');active=[r['runId'] for r in overview.get('runs',[]) if r['status'] in {'CREATED','RUNNING'}]
 if active:raise RuntimeError('Active owned runs must finish before Worker restart: '+str(active))
 ssh=connect();source=json.loads((WORK/'staged.json').read_text())['source']
 try:
  write(WORK/'host-pre-activate.json',audit(ssh));result=run(ssh,'python3 '+shlex.quote(source+'/server/activate-generic-capabilities.py')+' '+shlex.quote(source)+'\n',sudo=True,timeout=50);write(WORK/'activation.json',result)
  if result['exitCode']:raise RuntimeError(result['stderr'][-1800:])
  for attempt in range(25):
   try:api('/workbench/design/assets');break
   except Exception:
    if attempt==24:raise RuntimeError('Worker readiness not confirmed; preserve receipt and query the original service state')
    time.sleep(1)
  print(result['stdout'])
 finally:ssh.close()

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['stage','build','status','activate']);args=p.parse_args();globals()[args.action]()
