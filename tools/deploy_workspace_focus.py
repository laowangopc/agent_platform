"""Stage an immutable Studio release. Publish only UAP's owned static gateway mount."""
import argparse,json,os,shlex,tarfile
from shared_host_deploy import RUNTIME,connect,run,write,audit,stamp
import deploy_design_plugin as source_tools

WORK=RUNTIME/os.environ.get('UAP_WORKSPACE_RELEASE_TASK','information-architecture-20261105');ROOT='/opt/yitong-uap/full'
assert WORK.resolve().parent==RUNTIME.resolve(),'UI evidence must stay in the dedicated runtime root'
source_tools.WORK=WORK

SNAPSHOT=r'''
import hashlib,json,pathlib,subprocess
def command(*args):return subprocess.check_output(args,text=True)
def sha(p):return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
units=[]
for name in ['yitong-uap-full-core.service','yitong-uap-full-worker.service','yitong-uap-full-dsh.service','yitong-uap-full-semantic.service','yitong-uap-api.service','yitong-uap-design-browser.service']:
 p='/etc/systemd/system/'+name
 props=dict(l.split('=',1) for l in command('systemctl','show',name,'--property=ActiveState,WorkingDirectory,ExecMainStartTimestamp').splitlines() if '=' in l)
 units.append({'name':name,'unitSha256':sha(p),'properties':props})
items=json.loads(command('docker','inspect',*command('docker','ps','-aq').split()))
owned=[{'name':c['Name'],'id':c['Id'],'image':c['Image'],'startedAt':c['State']['StartedAt'],'mounts':c['Mounts']} for c in items if c['Name'].startswith('/yitong-uap-') and c['Name']!='/yitong-uap-gateway']
infra='/opt/yitong-uap/full/shared/infrastructure/compose.json'
gateway=json.loads(pathlib.Path('/opt/yitong-uap/shared/gateway/compose.yaml').read_text())
print(json.dumps({'units':units,'ownedContainers':sorted(owned,key=lambda x:x['name']),'identityComposeSha256':sha(infra),'gatewayStaticMounts':[v for v in gateway['services']['gateway']['volumes'] if ':/srv/platform:' in v]}))
'''

def inspect():
 WORK.mkdir(parents=True,exist_ok=True);ssh=connect()
 try:
  write(WORK/'host-before.json',audit(ssh))
  result=run(ssh,"python3 - <<'PY'\n"+SNAPSHOT+"\nPY",sudo=True)
  if result['exitCode']:raise RuntimeError(result['stderr'][-1000:])
  value=json.loads(result['stdout']);write(WORK/'services-before.json',value)
  print(json.dumps({'status':'CAPTURED','backendUnits':len(value['units']),'staticMounts':value['gatewayStaticMounts'],'protectedContainers':len(json.loads((WORK/'host-before.json').read_text())['containers'])}))
 finally:ssh.close()

def stage():
 WORK.mkdir(parents=True,exist_ok=True)
 if (WORK/'published.json').exists():raise RuntimeError('Published source is immutable')
 record=WORK/'staged.json'
 if record.exists():value=json.loads(record.read_text())
 else:
  value={'release':stamp()+'-workspace-focus-v1'};value['source']=ROOT+'/releases/'+value['release'];write(record,value)
 ssh=connect()
 try:print(json.dumps({**value,'sourceFiles':source_tools.sync(ssh,value['source'])}))
 finally:ssh.close()

def build():
 if (WORK/'published.json').exists():raise RuntimeError('Published release cannot be rebuilt')
 source=json.loads((WORK/'staged.json').read_text())['source'];ssh=connect()
 script=f'''set -e
export PATH="{ROOT}/toolchain/node-v24.11.1-linux-x64/bin:$PATH"
export npm_config_cache="{ROOT}/cache/npm"
export npm_config_registry=https://registry.npmjs.org
cd {shlex.quote(source)}/platform/studio
npm ci --ignore-scripts > {ROOT}/incoming/workspace-deps.log 2>&1
UAP_STUDIO_BASE=/platform/ npm run build > {ROOT}/incoming/workspace-studio-build.log 2>&1
python3 {shlex.quote(source)}/server/write-form-defaults.py {shlex.quote(source)}/platform/studio/dist > {ROOT}/incoming/workspace-form-defaults.json
printf 'WORKSPACE_FOCUS_BUILD_PASS\\n'
'''
 try:
  with ssh.open_sftp() as channel:
   with channel.open(ROOT+'/incoming/workspace-build.sh','w') as f:f.write(script)
  print(run(ssh,'nohup sudo -n bash '+ROOT+'/incoming/workspace-build.sh > '+ROOT+'/incoming/workspace-build.log 2>&1 < /dev/null &\n',timeout=10))
 finally:ssh.close()

def status():
 ssh=connect()
 try:
  result=run(ssh,"python3 - <<'PY'\nimport pathlib,json\nr=pathlib.Path('/opt/yitong-uap/full/incoming');print(json.dumps({n:(r/n).read_text()[-3500:] if (r/n).exists() else 'NOT_STARTED' for n in ['workspace-build.log','workspace-deps.log','workspace-studio-build.log']}))\nPY",sudo=True)
  write(WORK/'build-current.json',result);print(result)
 finally:ssh.close()

def fetch_dist():
 source=json.loads((WORK/'staged.json').read_text())['source'];ssh=connect()
 try:
  result=run(ssh,'tar -czf '+ROOT+'/incoming/workspace-dist.tar.gz -C '+shlex.quote(source+'/platform/studio/dist')+' .\n',sudo=True)
  if result['exitCode']:raise RuntimeError(result['stderr'])
  with ssh.open_sftp() as f:f.get(ROOT+'/incoming/workspace-dist.tar.gz',str(WORK/'dist.tar.gz'))
  with tarfile.open(WORK/'dist.tar.gz') as archive:archive.extractall(WORK/'dist',filter='data')
  print(json.dumps({'status':'FETCHED','destination':str(WORK/'dist')}))
 finally:ssh.close()

def activate():
 source=json.loads((WORK/'staged.json').read_text())['source'];ssh=connect()
 try:
  write(WORK/'host-pre-activate.json',audit(ssh))
  result=run(ssh,'python3 '+shlex.quote(source+'/server/activate-workspace-focus.py')+' '+shlex.quote(source)+'\n',sudo=True,timeout=50)
  write(WORK/'activation.json',result)
  if result['exitCode']:raise RuntimeError(result['stderr'][-2000:])
  print(result['stdout'])
 finally:ssh.close()

if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('action',choices=['inspect','stage','build','status','fetch_dist','activate']);args=parser.parse_args();globals()[args.action]()
