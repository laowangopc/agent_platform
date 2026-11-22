"""Fetch pinned build inputs into UAP-owned storage, without host package changes."""
import concurrent.futures, hashlib, json, pathlib, subprocess, time
ROOT=pathlib.Path('/opt/yitong-uap/full')
CACHE=ROOT/'cache';CACHE.mkdir(parents=True,exist_ok=True)
INPUTS={
 'node-v24.11.1-linux-x64.tar.xz':'https://nodejs.org/dist/v24.11.1/node-v24.11.1-linux-x64.tar.xz',
 'maven-3.9.9.tar.gz':'https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven/3.9.9/apache-maven-3.9.9-bin.tar.gz',
 'temurin-21.0.9_10.tar.gz':'https://github.com/adoptium/temurin21-binaries/releases/download/jdk-21.0.9%2B10/OpenJDK21U-jdk_x64_linux_hotspot_21.0.9_10.tar.gz',
}
# Upstream orchestration sources are pinned only in platform/collaboration/orchestration.lock.json.
LOCK=json.loads((pathlib.Path(__file__).resolve().parents[1]/'platform/collaboration/orchestration.lock.json').read_text())
for key,name in (('harness','harness'),('superagent','superagent')):
 section=LOCK[key].get('referenceSource',LOCK[key]);commit=section['commit']
 INPUTS[name+'-'+commit[:7]+'.tar.gz']='https://codeload.github.com/'+section['repo']+'/tar.gz/'+commit
def fetch(item):
 name,url=item;p=CACHE/name
 if not p.exists():
  r=subprocess.run(['curl','--noproxy','*','--fail','-L','--connect-timeout','15','--max-time','300','--retry','1','-sS',url,'-o',str(p)+'.partial'],capture_output=True,text=True)
  if r.returncode:return {'name':name,'url':url,'status':'FAILED','error':r.stderr[-400:]}
  pathlib.Path(str(p)+'.partial').replace(p)
 return {'name':name,'url':url,'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'bytes':p.stat().st_size,'status':'FETCHED'}
def pull(image):
 for registry in ('docker.m.daocloud.io','docker.1ms.run'):
  ref=registry+'/'+image
  try:
   r=subprocess.run(['docker','pull',ref],capture_output=True,text=True,timeout=150)
   if r.returncode==0:
    digest=subprocess.check_output(['docker','image','inspect',ref,'--format','{{.Id}}'],text=True).strip()
    return {'image':image,'reference':ref,'imageId':digest,'status':'FETCHED'}
  except subprocess.TimeoutExpired:pass
 return {'image':image,'status':'FAILED'}
if __name__=='__main__':
 result={'startedAt':time.time(),'inputs':[],'images':[]}
 with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
  for row in pool.map(fetch,INPUTS.items()):
   result['inputs'].append(row);print(json.dumps(row),flush=True)
   (CACHE/'input-manifest.json').write_text(json.dumps(result,indent=2))
 with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
  for row in pool.map(pull,['pgvector/pgvector:0.8.0-pg16','openpolicyagent/opa:1.4.2-static','minio/minio:RELEASE.2025-04-22T22-12-26Z','minio/mc:RELEASE.2025-04-16T18-13-26Z','temporalio/auto-setup:1.27.2']):
   result['images'].append(row);print(json.dumps(row),flush=True)
   (CACHE/'input-manifest.json').write_text(json.dumps(result,indent=2))
 result['completedAt']=time.time();(CACHE/'input-manifest.json').write_text(json.dumps(result,indent=2))
