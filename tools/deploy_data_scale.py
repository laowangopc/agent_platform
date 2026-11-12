"""Build data paging/retention in an isolated release; publish owned UAP services only."""
import argparse,json,shlex,os
from shared_host_deploy import RUNTIME,connect,run,write,audit,stamp
import deploy_design_plugin as sources

WORK=RUNTIME/os.environ.get('UAP_WORKSPACE_RELEASE_TASK','data-scale-20261106');ROOT='/opt/yitong-uap/full';sources.WORK=WORK
def stage():
 WORK.mkdir(parents=True,exist_ok=True)
 if (WORK/'published.json').exists():raise RuntimeError('Published release is immutable')
 path=WORK/'staged.json'
 if path.exists():value=json.loads(path.read_text())
 else:value={'release':stamp()+'-data-scale-v1'};value['source']=ROOT+'/releases/'+value['release'];write(path,value)
 ssh=connect()
 try:print(json.dumps({**value,'sourceFiles':sources.sync(ssh,value['source'])}))
 finally:ssh.close()
def build():
 value=json.loads((WORK/'staged.json').read_text());ssh=connect();source=shlex.quote(value['source']);logs=ROOT+'/incoming/data-scale/'+value['release']
 script=f'''set -e
export PATH="{ROOT}/toolchain/node-v24.11.1-linux-x64/bin:$PATH"
export JAVA_HOME="{ROOT}/toolchain/jdk-21.0.9+10"
export PATH="$JAVA_HOME/bin:{ROOT}/toolchain/apache-maven-3.9.9/bin:$PATH"
export npm_config_cache="{ROOT}/cache/npm"
export UAP_DSH_ROOT="{ROOT}/runtime/dsh"
export UAP_HARNESS_NODE="{ROOT}/toolchain/node-v24.11.1-linux-x64/bin/node"
cd {source}/platform/worker
{ROOT}/runtime/worker-venv/bin/python -m pytest tests integration_mvp/tests -q --basetemp {ROOT}/cache/data-scale-tests-{value['release']} -p no:cacheprovider --junitxml {ROOT}/incoming/data-scale-worker.xml > {ROOT}/incoming/data-scale-worker-tests.log 2>&1
cd {source}/platform/core
MAVEN_OPTS=-Xmx768m mvn -B -ntp -Dmaven.repo.local={ROOT}/cache/m2 -DargLine=-Xmx768m test package > {ROOT}/incoming/data-scale-core-build.log 2>&1
cd {source}/platform/studio
npm ci --ignore-scripts > {ROOT}/incoming/data-scale-studio-deps.log 2>&1
UAP_STUDIO_BASE=/platform/ npm run build > {ROOT}/incoming/data-scale-studio-build.log 2>&1
printf 'DATA_SCALE_BUILD_PASS\\n'
'''
 script='mkdir -p '+shlex.quote(logs)+'\n'+script.replace(ROOT+'/incoming/data-scale-',logs+'/data-scale-')
 try:
  with ssh.open_sftp() as s:
   with s.open(ROOT+'/incoming/data-scale-build.sh','w') as f:f.write(script)
  print(run(ssh,'install -d -m 0755 '+shlex.quote(logs)+'\nnohup sudo -n bash '+ROOT+'/incoming/data-scale-build.sh > '+shlex.quote(logs+'/data-scale-build.log')+' 2>&1 < /dev/null &\n',timeout=10))
 finally:ssh.close()
def status():
 value=json.loads((WORK/'staged.json').read_text());ssh=connect();logs=ROOT+'/incoming/data-scale/'+value['release']
 try:
  result=run(ssh,"python3 - <<'PY'\nimport pathlib,json\np=pathlib.Path("+repr(logs)+");print(json.dumps({n:(p/n).read_text()[-2500:] if (p/n).exists() else 'NOT_STARTED' for n in ['data-scale-build.log','data-scale-worker-tests.log','data-scale-core-build.log','data-scale-studio-build.log']}))\nPY",sudo=True);write(WORK/'build-current.json',result);print(result)
 finally:ssh.close()
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['stage','build','status']);args=p.parse_args();globals()[args.action]()
