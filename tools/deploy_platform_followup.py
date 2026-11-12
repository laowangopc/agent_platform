"""Continue frozen architecture: isolated follow-up release plus legacy product runtime migration."""
import argparse,json,shlex
import deploy_harness_unification as deployment
from shared_host_deploy import RUNTIME,connect,run,write,stamp
WORK=RUNTIME/'platform-followup-20261105';deployment.WORK=WORK;deployment.base.WORK=WORK

def compatibility_tests():
 value=json.loads((WORK/'staged.json').read_text());source=shlex.quote(value['source']);ssh=connect();ident=stamp()
 script=f'''set -e
root=/opt/yitong-uap/full
export UAP_DSH_ROOT="$root/runtime/dsh"
export UAP_HARNESS_NODE="$root/toolchain/node-v24.11.1-linux-x64/bin/node"
export PYTHONPATH={source}:{source}/platform/worker
mkdir -p "$root/cache/compatibility-exec-{ident}"
cd "$root/cache/compatibility-exec-{ident}"
$root/runtime/worker-venv/bin/python -m pytest {source}/tests -q --basetemp "$root/cache/product-harness-{ident}" -p no:cacheprovider --junitxml "$root/incoming/followup-compatibility.xml" > "$root/incoming/followup-compatibility.log" 2>&1
printf 'COMPATIBILITY_PASS\\n'
'''
 try:
  with ssh.open_sftp() as s:
   with s.open('/opt/yitong-uap/full/incoming/followup-compatibility.sh','w') as f:f.write(script)
  print(run(ssh,'nohup sudo -n bash /opt/yitong-uap/full/incoming/followup-compatibility.sh > /opt/yitong-uap/full/incoming/followup-compatibility-status.log 2>&1 < /dev/null &\n',timeout=10))
 finally:ssh.close()

def activate():
 from design_legacy_compatibility import call
 code,runs=call('/api/admin/overview',admin=True)
 if code!=200:raise RuntimeError('Legacy activity check unavailable')
 if any(r['status'] in {'CREATED','RUNNING'} for r in runs.get('runs',[])):raise RuntimeError('Preserve active legacy API runs')
 deployment.activate()
 value=json.loads((WORK/'staged.json').read_text());source=value['source'];ssh=connect()
 script='python3 '+shlex.quote(source+'/server/activate-product-harness.py')+' '+shlex.quote(source)+'\n'
 try:
  result=run(ssh,script,sudo=True,timeout=55);write(WORK/'legacy-activation.json',result)
  if result['exitCode']:raise RuntimeError(result['stderr'][-1200:])
  print(result['stdout'])
 finally:ssh.close()

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['stage','build','status','compatibility_tests','activate']);args=p.parse_args()
 if args.action in ['stage','build','status']:getattr(deployment,args.action)()
 else:globals()[args.action]()
