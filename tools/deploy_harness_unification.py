"""Publish the frozen Harness architecture in a new owned release, preserving old seals."""
from __future__ import annotations
import argparse,json,shlex,time
from shared_host_deploy import connect,run,audit,write,RUNTIME,stamp
import deploy_design_plugin as base

WORK=RUNTIME/'harness-unification-20261105';REMOTE='/opt/yitong-uap/full'
base.WORK=WORK

def stage():
    WORK.mkdir(exist_ok=True)
    if (WORK/'published.json').exists():raise RuntimeError('Release already sealed')
    path=WORK/'staged.json'
    if path.exists():value=json.loads(path.read_text())
    else:
        value={'release':stamp()+'-harness-v1'};value['source']=REMOTE+'/releases/'+value['release'];write(path,value)
    ssh=connect()
    try:print(json.dumps({**value,'files':base.sync(ssh,value['source'])}))
    finally:ssh.close()

def verify_native():
    value=json.loads((WORK/'staged.json').read_text());source=shlex.quote(value['source']);ssh=connect()
    test_id=stamp()
    script=f'''set -e
export UAP_DSH_ROOT=/opt/yitong-uap/full/runtime/dsh
export UAP_HARNESS_NODE=/opt/yitong-uap/full/toolchain/node-v24.11.1-linux-x64/bin/node
export PYTHONPATH={source}/platform/worker
cd {source}/platform/worker
/opt/yitong-uap/full/runtime/worker-venv/bin/python -m pytest integration_mvp/tests/test_harness_runtime.py -q --basetemp /opt/yitong-uap/full/cache/harness-native-{test_id} -p no:cacheprovider --junitxml /opt/yitong-uap/full/incoming/harness-native-{test_id}.xml
'''
    try:
        result=run(ssh,script,sudo=True,timeout=55);write(WORK/('native-test-'+test_id+'.json'),result);write(WORK/'native-test-result.json',result);print(result)
    finally:ssh.close()

def build():
    value=json.loads((WORK/'staged.json').read_text());source=shlex.quote(value['source']);ssh=connect()
    test_id=stamp()
    script=f'''set -e
root=/opt/yitong-uap/full
mkdir -p "$root/incoming/harness-checks-history/{test_id}"
for item in "$root"/incoming/harness-*.log "$root"/incoming/harness-worker.xml; do
 if [ -f "$item" ]; then cp "$item" "$root/incoming/harness-checks-history/{test_id}/"; fi
done
export PATH="$root/toolchain/node-v24.11.1-linux-x64/bin:$PATH"
export JAVA_HOME="$root/toolchain/jdk-21.0.9+10"
export PATH="$JAVA_HOME/bin:$root/toolchain/apache-maven-3.9.9/bin:$PATH"
export UAP_DSH_ROOT="$root/runtime/dsh"
export UAP_HARNESS_NODE="$root/toolchain/node-v24.11.1-linux-x64/bin/node"
cd {source}/platform/worker
$root/runtime/worker-venv/bin/python -m pytest tests integration_mvp/tests -q --basetemp "$root/cache/harness-final-{test_id}" -p no:cacheprovider --junitxml "$root/incoming/harness-worker.xml" > "$root/incoming/harness-worker.log" 2>&1
cd {source}/platform/studio
npm ci --ignore-scripts > "$root/incoming/harness-studio-deps.log" 2>&1
npm test > "$root/incoming/harness-studio-tests.log" 2>&1
UAP_STUDIO_BASE=/platform/ npm run build > "$root/incoming/harness-studio-build.log" 2>&1
cd {source}/platform/core
MAVEN_OPTS=-Xmx768m mvn -B -ntp -Dmaven.repo.local="$root/cache/m2" -DargLine=-Xmx768m test package > "$root/incoming/harness-core-build.log" 2>&1
printf 'HARNESS_BUILD_PASS\\n'
'''
    try:
        with ssh.open_sftp() as channel:
            with channel.open(REMOTE+'/incoming/harness-build.sh','w') as handle:handle.write(script)
        print(run(ssh,'nohup sudo -n bash '+REMOTE+'/incoming/harness-build.sh > '+REMOTE+'/incoming/harness-build.log 2>&1 < /dev/null &\n',timeout=10))
    finally:ssh.close()

def status():
    ssh=connect()
    try:
        result=run(ssh,"python3 - <<'PY'\nimport json,pathlib\nr=pathlib.Path('/opt/yitong-uap/full/incoming');print(json.dumps({n:(r/n).read_text()[-1800:] if (r/n).exists() else 'MISSING' for n in ['harness-build.log','harness-worker.log','harness-studio-tests.log','harness-studio-build.log','harness-core-build.log']}))\nPY",sudo=True)
        write(WORK/'build-current.json',result);print(result)
    finally:ssh.close()

def activate():
    from verify_full_platform import api
    tasks=api('/collaboration/projects/collaboration-live-pilot/tasks')
    if any(t['status']=='RUNNING' for t in tasks):raise RuntimeError('An existing collaboration task is active; preserve it before activation')
    overview=api('/workbench/overview')
    if any(r['status'] in {'RUNNING','CREATED'} for r in overview.get('runs',[])):raise RuntimeError('Platform runs are active; preserve them before activation')
    value=json.loads((WORK/'staged.json').read_text());ssh=connect()
    try:
        write(WORK/'host-pre-activate.json',audit(ssh))
        result=run(ssh,'python3 '+shlex.quote(value['source']+'/server/activate-harness-unification.py')+' '+shlex.quote(value['source'])+'\n',sudo=True,timeout=55)
        write(WORK/'activation.json',result)
        if result['exitCode']:raise RuntimeError('Activation did not complete successfully')
        from verify_full_platform import api
        for attempt in range(20):
            try:api('/workbench/design/assets');break
            except Exception:
                if attempt==19:raise
                time.sleep(1)
        print(result)
    finally:ssh.close()

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['stage','verify_native','build','status','activate']);args=parser.parse_args();globals()[args.action]()
