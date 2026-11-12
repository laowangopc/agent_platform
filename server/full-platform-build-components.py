"""Bounded parallel build; every component keeps its actual independent result."""
import concurrent.futures, json, os, pathlib, subprocess, sys, tarfile, time
ROOT=pathlib.Path('/opt/yitong-uap/full');SOURCE=pathlib.Path(sys.argv[1]);TOOL=ROOT/'toolchain'
if not SOURCE.is_relative_to(ROOT/'releases'):raise RuntimeError('Invalid build source')
for archive in ('node-v24.11.1-linux-x64.tar.xz','maven-3.9.9.tar.gz','microsoft-jdk-21.0.9-linux-x64.tar.gz'):
 with tarfile.open(ROOT/'cache'/archive) as t:t.extractall(TOOL,filter='data')
jdk=next(TOOL.glob('jdk-21*'));env=dict(os.environ,JAVA_HOME=str(jdk),PATH=str(jdk/'bin')+':'+str(TOOL/'apache-maven-3.9.9/bin')+':'+str(TOOL/'node-v24.11.1-linux-x64/bin')+':'+os.environ['PATH'],MAVEN_OPTS='-Xmx768m',npm_config_cache=str(ROOT/'cache/npm'),npm_config_registry='https://registry.npmjs.org',npm_config_audit='false',npm_config_fund='false',UAP_STUDIO_BASE='/platform/')
def build(name,commands,cwd):
 logfile=ROOT/'incoming'/(name+'-build.log')
 with logfile.open('w') as log:
  for command in commands:
   result=subprocess.run(command,cwd=cwd,env=env,stdout=log,stderr=subprocess.STDOUT)
   if result.returncode:break
 receipt={'component':name,'exitCode':result.returncode,'log':str(logfile),'finishedAt':time.time()};(ROOT/'incoming'/(name+'-result.json')).write_text(json.dumps(receipt));return receipt
def java():
 results=[]
 for name in ('core','semantic'):results.append(build(name,[['mvn','-B','-ntp','-Dmaven.repo.local='+str(ROOT/'cache/m2'),'test','package']],SOURCE/'platform'/name))
 return results
def studio():return build('studio',[['npm','run','build']],SOURCE/'platform/studio')
def dsh():
 cwd=ROOT/'runtime/dsh';cwd.mkdir(parents=True,exist_ok=True)
 if not (cwd/'package.json').exists():(cwd/'package.json').write_text('{"name":"uap-dsh-host","private":true,"type":"module"}')
 return build('dsh-dependencies',[['npm','install','--ignore-scripts','--save-exact','@deepseek-ai/dsh-sdk-minimal@0.2.2-alpha.3','@deepseek-ai/dsh-experimental-agent-team-profile@0.2.2-alpha.3','@deepseek-ai/dsh-llm-pi-ai@0.2.2-alpha.3','tsx@4.20.6','zod@4.4.3']],cwd)
with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
 for result in pool.map(lambda f:f(),(java,studio,dsh)):print(json.dumps(result),flush=True)
