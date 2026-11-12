"""Build and publish a unified product entry without changing business APIs or runtimes."""
import argparse,json,shlex
from shared_host_deploy import RUNTIME,connect,run,write,audit,stamp
import deploy_design_plugin as source_tools

WORK=RUNTIME/'unified-login-20261105';ROOT='/opt/yitong-uap/full'
source_tools.WORK=WORK

def stage():
    WORK.mkdir(exist_ok=True)
    if (WORK/'published.json').exists():raise RuntimeError('Sealed UI release must remain immutable')
    path=WORK/'staged.json'
    if path.exists():value=json.loads(path.read_text(encoding='utf-8'))
    else:
        value={'release':stamp()+'-unified-login-v1'};value['source']=ROOT+'/releases/'+value['release'];write(path,value)
    ssh=connect()
    try:print(json.dumps({**value,'files':source_tools.sync(ssh,value['source'])}))
    finally:ssh.close()

def build():
    source=json.loads((WORK/'staged.json').read_text())['source'];ssh=connect();ident=stamp()
    script=f'''set -e
root={ROOT}
export PATH="$root/toolchain/node-v24.11.1-linux-x64/bin:$PATH"
export npm_config_cache="$root/cache/npm"
export npm_config_registry=https://registry.npmjs.org
mkdir -p "$root/incoming/login-build-history/{ident}"
for log in "$root"/incoming/login-studio-*.log; do
 if [ -f "$log" ]; then cp "$log" "$root/incoming/login-build-history/{ident}/"; fi
done
cd {shlex.quote(source)}/platform/studio
npm ci --ignore-scripts > "$root/incoming/login-studio-deps.log" 2>&1
UAP_STUDIO_BASE=/platform/ npm run build > "$root/incoming/login-studio-build.log" 2>&1
printf 'UNIFIED_LOGIN_BUILD_PASS\\n'
'''
    try:
        with ssh.open_sftp() as channel:
            with channel.open(ROOT+'/incoming/login-studio-build.sh','w') as f:f.write(script)
        print(run(ssh,'nohup sudo -n bash '+ROOT+'/incoming/login-studio-build.sh > '+ROOT+'/incoming/login-build.log 2>&1 < /dev/null &\n',timeout=10))
    finally:ssh.close()

def status():
    ssh=connect()
    try:
        result=run(ssh,"python3 - <<'PY'\nimport pathlib,json\nr=pathlib.Path('/opt/yitong-uap/full/incoming');print(json.dumps({n:(r/n).read_text()[-2400:] if (r/n).exists() else 'NOT_STARTED' for n in ['login-build.log','login-studio-deps.log','login-studio-build.log']}))\nPY",sudo=True)
        write(WORK/'build-current.json',result);print(result)
    finally:ssh.close()

def activate():
    ssh=connect();source=json.loads((WORK/'staged.json').read_text())['source']
    try:
        write(WORK/'host-pre-activate.json',audit(ssh))
        ident=stamp();prefix=ROOT+'/incoming/login-activation-'+ident
        job={'result':prefix+'.json','error':prefix+'.log','exit':prefix+'.exit'}
        script='python3 '+shlex.quote(source+'/server/activate-unified-login.py')+' '+shlex.quote(source)+' > '+shlex.quote(job['result'])+' 2> '+shlex.quote(job['error'])+'\ncode=$?\nprintf \'%s\\n\' "$code" > '+shlex.quote(job['exit'])+'\n'
        with ssh.open_sftp() as channel:
            with channel.open(prefix+'.sh','w') as f:f.write(script)
        result=run(ssh,'nohup sudo -n bash '+shlex.quote(prefix+'.sh')+' > /dev/null 2>&1 < /dev/null &\n',timeout=10)
        if result['exitCode']:raise RuntimeError('Could not start owned login activation')
        write(WORK/'activation-job.json',job);print({'status':'ACTIVATING','job':ident})
    finally:ssh.close()

def activation_status():
    job=json.loads((WORK/'activation-job.json').read_text());ssh=connect()
    try:
        result=run(ssh,"python3 - <<'PY'\nimport pathlib,json\nj="+repr(job)+"\np=pathlib.Path(j['exit']);print(json.dumps({'state':'DONE' if p.exists() else 'RUNNING','exitCode':int(p.read_text()) if p.exists() else None,'stdout':pathlib.Path(j['result']).read_text() if pathlib.Path(j['result']).exists() else '', 'stderr':pathlib.Path(j['error']).read_text()[-2500:] if pathlib.Path(j['error']).exists() else ''}))\nPY",sudo=True,timeout=10)
        value=json.loads(result['stdout'])
        if value['state']=='DONE':write(WORK/'activation.json',value)
        print(value)
    finally:ssh.close()

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['stage','build','status','activate','activation_status']);args=p.parse_args();globals()[args.action]()
