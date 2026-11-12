"""Real-model client and original-artifact proof for the frozen architecture."""
from __future__ import annotations
import argparse,copy,hashlib,json,pathlib,urllib.request,urllib.parse
from shared_host_deploy import RUNTIME,PROJECT
from design_plugin_acceptance import request,PRIVATE
from verify_full_platform import api as admin,opener

WORK=RUNTIME/'harness-unification-20261105'
def save(name,value):
 p=WORK/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def load(name):return json.loads((WORK/name).read_text(encoding='utf-8'))

def configure():
 code,cap=request('/capabilities');assert code==200,cap
 versions=admin('/workbench/design/assets')['items'];new=next((a for a in versions if a['kind']=='plugin-workflow' and a['id']=='uap-web-demo' and a['version']=='2'),None)
 if not new:
  old=admin('/workbench/design/assets/plugin-workflow/uap-web-demo/1')['content'];cfg=copy.deepcopy(old);cfg.update(adapter='web-demo-harness-v1',status='AVAILABLE',name='Web Demo 开发 · Harness',description='Harness 原生 Skill/Agent/工具，平台固定检查与封存；总修复一轮。',agentRuntime='deepseek-harness@0.2.2-alpha.3/uap-v1');cfg['resourceLimits'].update(maxModelCalls=6,maxRepairRounds=1)
  new=admin('/workbench/design/assets/plugin-workflow/uap-web-demo',cfg)
 assert new['version']=='2'
 admin('/workbench/design/default-workflow',{'id':'uap-web-demo','version':'2'})
 code,cap=request('/capabilities');assert code==200 and cap['agentRuntime']['nativeSkillRegistry']
 save('CAPABILITIES.json',cap);save('WORKFLOW-V2.json',new)
 print(json.dumps({'status':'CONFIGURED','workflowId':new['id'],'version':new['version'],'runtime':cap['agentRuntime']['id'],'credentialsChanged':False}))

def generate():
 if (WORK/'LIVE-JOBS.json').exists():raise RuntimeError('Original submissions already recorded; query them, do not generate again')
 old=RUNTIME/'design-assets-demo-plugin-20261105';jobs=json.loads((old/'FINAL-JOBS.json').read_text(encoding='utf-8'));blue=json.loads((old/'BLUE-RERUN.json').read_text(encoding='utf-8'))
 output=[]
 for job in jobs:
  body=copy.deepcopy(job.get('request') or blue['request']);body['requestId']='harness-live-'+job['case']+'-v1';body['workflowRef']={'id':'uap-web-demo','version':'2'}
  code,result=request('/workflows/execute',body);save('submissions/'+job['case']+'.json',{'request':body,'http':code,'response':result});assert code in {200,202},result
  output.append({'case':job['case'],'runId':result['runId'],'request':body});save('LIVE-JOBS.json',output)
 print(json.dumps([{'case':j['case'],'runId':j['runId']} for j in output]))

def status():
 rows=[]
 for job in load('LIVE-JOBS.json'):
  code,result=request('/runs/'+job['runId']);save('runs/'+job['case']+'.json',result)
  rows.append({'case':job['case'],'runId':job['runId'],'http':code,'status':result.get('status'),'phase':result.get('phase'),'runtime':result.get('agentRuntime',{}).get('id'),'quality':result.get('result',{}).get('qualityStatus'),'error':result.get('error'),'modelCalls':len([n for n in result.get('nodes',[]) if n['stage']=='model'])})
 save('LIVE-STATUS.json',rows);print(json.dumps(rows,ensure_ascii=False))

def direct():
 if (WORK/'DIRECT-JOBS.json').exists():raise RuntimeError('Query original direct runs; do not re-execute')
 generation=load('LIVE-JOBS.json');jobs=[]
 for case,skill,question in [('direct-ia','design-ia','将合成客户事项台账整理为信息架构和字段；请实际执行 requirements.parse，不要只给建议。'),('direct-static','demo-static','请实际检查原生成源码并报告工具结果。'),('direct-browser','demo-browser','请实际运行隔离浏览器与交互检查，引用真实截图及检查结果。')]:
  body={'requestId':'harness-'+case+'-v1','projectRef':'uap-design-acceptance-ledger-slate','skillRef':{'id':skill,'version':'1'},'input':{'question':question}}
  if case!='direct-ia':
   job=next(j for j in generation if j['case']=='ledger-slate');code,r=request('/runs/'+job['runId']);assert code==200 and r['status']=='SUCCEEDED'
   body['input']['sourceArtifactRef']=next(a['artifactId'] for a in r['reportFiles'] if a['name']=='answer.json' and a['role']=='FINAL_ANSWER')
  code,r=request('/capabilities/execute',body);assert code in {200,202},r
  jobs.append({'case':case,'runId':r['runId'],'request':body});save('DIRECT-JOBS.json',jobs)
 print(json.dumps([{'case':j['case'],'runId':j['runId']} for j in jobs]))

def direct_status():
 rows=[]
 for job in load('DIRECT-JOBS.json'):
  code,r=request('/runs/'+job['runId']);save('direct/'+job['case']+'.json',r);rows.append({'case':job['case'],'http':code,'runId':job['runId'],'status':r.get('status'),'result':r.get('result'),'error':r.get('error')})
 save('DIRECT-STATUS.json',rows);print(json.dumps(rows,ensure_ascii=False))

def collect():
 descriptors=[];cases=[];knowledge=[];runtime=[]
 for group in ['LIVE-JOBS.json','DIRECT-JOBS.json']:
  for job in load(group):
   code,r=request('/runs/'+job['runId']);assert code==200 and r['status']=='SUCCEEDED',{'case':job['case'],'status':r.get('status'),'error':r.get('error')}
   save('final/'+job['case']+'/run.json',r);assert r['agentRuntime']['id'].startswith('deepseek-harness@')
   if group=='LIVE-JOBS.json':assert set(r['result']['demo'])=={'summary','files','smokeSteps'} and r['result']['qualityStatus']=='PASS'
   for artifact in r['reportFiles']:
    assert artifact['runId']==r['runId'];url=urllib.parse.urljoin('https://124.221.210.78:9443',artifact['downloadUrl'])
    assert url.startswith('https://124.221.210.78:9443/platform/api/open/v1/design/artifacts/')
    headers={'Authorization':'Bearer '+(PRIVATE/'business-token.txt').read_text().strip()}
    with opener.open(urllib.request.Request(url,headers=headers),timeout=25) as response:raw=response.read()
    assert len(raw)==artifact['bytes'] and hashlib.sha256(raw).hexdigest()==artifact['sha256']
    target=WORK/'final'/job['case']/'artifacts'/(artifact['artifactId']+'-'+artifact['name'].split('/')[-1]);target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(raw)
    descriptors.append({**artifact,'case':job['case'],'localPath':str(target),'verified':True})
    if artifact['role']=='KNOWLEDGE_EVIDENCE':knowledge.append({'runId':r['runId'],'case':job['case'],'artifact':artifact,'result':json.loads(raw)})
    if artifact['role']=='RUNTIME_EVIDENCE':runtime.append({'runId':r['runId'],'case':job['case'],'artifact':artifact,'result':json.loads(raw)})
   cases.append({'case':job['case'],'runId':r['runId'],'status':r['status'],'agentRuntime':r['agentRuntime'],'models':[n for n in r['nodes'] if n['stage']=='model'],'tools':[n for n in r['nodes'] if n.get('callId')],'result':{k:v for k,v in r['result'].items() if k!='demo'}})
 save('ARTIFACTS-VERIFIED.json',descriptors);save('REAL-EVIDENCE.json',{'cases':cases,'knowledge':knowledge,'runtime':runtime})
 print(json.dumps({'status':'PASS','runs':len(cases),'originalDownloads':len(descriptors),'knowledgeReceipts':len(knowledge),'nativeRuntimeReceipts':len(runtime)}))

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['configure','generate','status','direct','direct_status','collect']);args=p.parse_args();globals()[args.action]()
