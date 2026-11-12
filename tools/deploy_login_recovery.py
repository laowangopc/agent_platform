"""Build a fresh Studio/theme release and activate only owned identity and gateway services."""
import argparse,json,shlex,tarfile
from shared_host_deploy import RUNTIME,connect,run,write,stamp
import deploy_design_plugin as source_tools
WORK=RUNTIME/'login-recovery-20261105';ROOT='/opt/yitong-uap/full'
source_tools.WORK=WORK

def stage():
 WORK.mkdir(parents=True,exist_ok=True)
 if (WORK/'published.json').exists():raise RuntimeError('Sealed release cannot be overwritten')
 record=WORK/'staged.json'
 if record.exists():value=json.loads(record.read_text())
 else:
  value={'release':stamp()+'-login-recovery-v1'};value['source']=ROOT+'/releases/'+value['release'];write(record,value)
 ssh=connect()
 try:print(json.dumps({**value,'sourceFiles':source_tools.sync(ssh,value['source'])}))
 finally:ssh.close()

def build():
 if (WORK/'published.json').exists():raise RuntimeError('Sealed release cannot be rebuilt')
 source=json.loads((WORK/'staged.json').read_text())['source'];ssh=connect()
 script=f'''set -e
export PATH="{ROOT}/toolchain/node-v24.11.1-linux-x64/bin:$PATH"
export npm_config_cache="{ROOT}/cache/npm"
export npm_config_registry=https://registry.npmjs.org
cd {shlex.quote(source)}/platform/studio
npm ci --ignore-scripts > {ROOT}/incoming/recovery-deps.log 2>&1
UAP_STUDIO_BASE=/platform/ npm run build > {ROOT}/incoming/recovery-studio-build.log 2>&1
printf 'LOGIN_RECOVERY_BUILD_PASS\\n'
'''
 try:
  with ssh.open_sftp() as channel:
   with channel.open(ROOT+'/incoming/recovery-build.sh','w') as f:f.write(script)
  print(run(ssh,'nohup sudo -n bash '+ROOT+'/incoming/recovery-build.sh > '+ROOT+'/incoming/recovery-build.log 2>&1 < /dev/null &\n',timeout=10))
 finally:ssh.close()

def status():
 ssh=connect()
 try:
  result=run(ssh,"python3 - <<'PY'\nimport pathlib,json\nr=pathlib.Path('/opt/yitong-uap/full/incoming');print(json.dumps({n:(r/n).read_text()[-4300:] if (r/n).exists() else 'NOT_STARTED' for n in ['recovery-build.log','recovery-deps.log','recovery-studio-build.log']}))\nPY",sudo=True)
  write(WORK/'build-current.json',result);print(result)
 finally:ssh.close()

def fetch_dist():
 source=json.loads((WORK/'staged.json').read_text())['source'];ssh=connect()
 try:
  result=run(ssh,'tar -czf '+ROOT+'/incoming/recovery-dist.tar.gz -C '+shlex.quote(source+'/platform/studio/dist')+' .\n',sudo=True);assert result['exitCode']==0
  with ssh.open_sftp() as f:f.get(ROOT+'/incoming/recovery-dist.tar.gz',str(WORK/'dist.tar.gz'))
  with tarfile.open(WORK/'dist.tar.gz') as archive:archive.extractall(WORK/'dist',filter='data')
  print(json.dumps({'status':'FETCHED'}))
 finally:ssh.close()

def activate():
 ssh=connect();source=json.loads((WORK/'staged.json').read_text())['source'];prefix=ROOT+'/incoming/login-recovery-activate'
 try:
  script='python3 '+shlex.quote(source+'/server/activate-login-recovery.py')+' '+shlex.quote(source)+' > '+prefix+'.json 2> '+prefix+'.log\ncode=$?\nprintf \'%s\\n\' "$code" > '+prefix+'.exit\n'
  with ssh.open_sftp() as channel:
   with channel.open(prefix+'.sh','w') as f:f.write(script)
  result=run(ssh,'nohup sudo -n bash '+prefix+'.sh > /dev/null 2>&1 < /dev/null &\n',timeout=10);assert result['exitCode']==0
  write(WORK/'activation-job.json',{'prefix':prefix});print(json.dumps({'status':'ACTIVATING'}))
 finally:ssh.close()

def activation_status():
 prefix=json.loads((WORK/'activation-job.json').read_text())['prefix'];ssh=connect()
 try:
  result=run(ssh,"python3 - <<'PY'\nimport pathlib,json\np=pathlib.Path("+repr(prefix)+");exit_file=pathlib.Path(str(p)+'.exit');print(json.dumps({'state':'DONE' if exit_file.exists() else 'RUNNING','exitCode':int(exit_file.read_text()) if exit_file.exists() else None,'stdout':pathlib.Path(str(p)+'.json').read_text() if pathlib.Path(str(p)+'.json').exists() else '', 'stderr':pathlib.Path(str(p)+'.log').read_text()[-1600:] if pathlib.Path(str(p)+'.log').exists() else ''}))\nPY",sudo=True)
  assert result['exitCode']==0;value=json.loads(result['stdout']);write(WORK/'activation-current.json',value)
  if value['state']=='DONE':write(WORK/'activation.json',value)
  print(json.dumps(value))
 finally:ssh.close()

if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('action',choices=['stage','build','status','fetch_dist','activate','activation_status']);args=parser.parse_args();globals()[args.action]()
