"""Independent QA caller: real legacy Agent runtime migration, multi-turn and original bytes."""
import argparse,json,pathlib,urllib.request,urllib.parse,hashlib,time
from shared_host_deploy import RUNTIME,write
from design_legacy_compatibility import call
from verify_full_platform import opener
WORK=RUNTIME/'platform-followup-20261105';BASE='https://124.221.210.78:9443'

def load(name):return json.loads((WORK/name).read_text(encoding='utf-8'))
def start():
 if (WORK/'PRODUCT-JOBS.json').exists():raise RuntimeError('Submissions exist; only query originals')
 definitions=[('chat','product-research-agent','项目代号HX79，做合成客户回访台账。只需新增、搜索、详情三个功能，无后端、不接真实客户数据。请简短整理目标与范围。'),
 ('requirements','product-requirements-agent','整理项目HX79的需求，仅包含客户回访台账的新增、搜索、详情；合成演示、无后端。按既定requirement/summary输出精简需求与验收。'),
 ('demo','product-demo-agent','项目HX79：生成完整但紧凑的合成客户回访台账。仅一个HTML文件，支持填写名称新增、按名称搜索、点击查看详情。清晰企业蓝布局、无外链/后端。summary/files/smokeSteps严格三字段，步骤3至8个并含实际结果断言。源码不超过9000字符。'),
 ('docx','product-materials-agent','生成一页精简项目说明，两个小节，合成演示。\n项目输入（JSON）：'+json.dumps({'format':'document','project':'HX79','requirement':'客户回访台账：新增、搜索、详情，无后端'},ensure_ascii=False)),
 ('pptx','product-materials-agent','生成两页精简汇报（目标、交互），每页2条要点，合成演示。\n项目输入（JSON）：'+json.dumps({'format':'pptx','project':'HX79','requirement':'客户回访台账：新增、搜索、详情，无后端'},ensure_ascii=False))]
 jobs=[]
 for case,agent,question in definitions:
  body={'agent':agent,'question':'本次请求编号：product-harness-'+case+'-20261105-v1；\n'+question}
  code,value=call('/api/open/v1/agent/chat',body);assert code in {200,202},value
  jobs.append({'case':case,'runId':value['runId'],'conversationId':value['conversationId'],'request':body});write(WORK/'PRODUCT-JOBS.json',jobs)
  write(WORK/('product/submission-'+case+'.json'),{'http':code,'response':value})
 print(json.dumps([{'case':j['case'],'runId':j['runId']} for j in jobs]))

def status():
 rows=[]
 for job in load('PRODUCT-JOBS.json'):
  code,value=call('/api/open/v1/agent/runs/'+job['runId']);write(WORK/('product/'+job['case']+'.json'),value)
  rows.append({'case':job['case'],'runId':job['runId'],'http':code,'status':value.get('status'),'error':value.get('error'),'artifacts':len(value.get('reportFiles') or [])})
 write(WORK/'PRODUCT-STATUS.json',rows);print(json.dumps(rows,ensure_ascii=False))

def followup():
 jobs=load('PRODUCT-JOBS.json')
 if any(j['case']=='chat-followup' for j in jobs):raise RuntimeError('Follow-up already submitted')
 parent=next(j for j in jobs if j['case']=='chat');code,result=call('/api/open/v1/agent/runs/'+parent['runId']);assert code==200 and result['status']=='SUCCEEDED'
 body={'agent':'product-research-agent','question':'本次请求编号：product-harness-chat-followup-20261105-v1；请复述前一轮的项目代号和三个功能，并增加一个“客户名称必填”的验收条件。仅三句话。','conversationId':parent['conversationId']}
 code,r=call('/api/open/v1/agent/chat',body);assert code in {200,202},r;jobs.append({'case':'chat-followup','runId':r['runId'],'conversationId':r['conversationId'],'request':body});write(WORK/'PRODUCT-JOBS.json',jobs);print(json.dumps({'runId':r['runId'],'conversationIdPreserved':r['conversationId']==parent['conversationId']}))

def collect():
 files=[];runs=[]
 for job in load('PRODUCT-JOBS.json'):
  code,value=call('/api/open/v1/agent/runs/'+job['runId']);assert code==200 and value['status']=='SUCCEEDED',value
  _,full=call('/api/admin/runs/'+job['runId'],admin=True);assert full['binding']['agentRuntime']['id'].startswith('deepseek-harness@')
  write(WORK/('product/'+job['case']+'-runtime.json'),full)
  if job['case']=='chat-followup':assert 'HX79' in value['answer'] and len(full['request'].get('history',[]))>=2
  if job['case']=='requirements':assert set(json.loads(value['answer']))=={'requirement','summary'}
  if job['case']=='demo':assert set(json.loads(value['answer']))=={'summary','files','smokeSteps'}
  token=(RUNTIME/'private/design-plugin-20261105/legacy-qa-token.txt').read_text().strip()
  for a in value.get('reportFiles') or []:
   assert a['runId']==job['runId'];url=urllib.parse.urljoin(BASE,a['url'])
   with opener.open(urllib.request.Request(url,headers={'Authorization':'Bearer '+token}),timeout=20) as response:raw=response.read()
   assert len(raw)==a['bytes'] and hashlib.sha256(raw).hexdigest()==a['sha256']
   target=WORK/'product'/job['case']/a['fileName'];target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(raw);files.append({**a,'localPath':str(target),'verified':True})
  native=[e for e in full['events'] if e['eventType']=='skill.native.loaded'];assert native
  runs.append({'case':job['case'],'runId':job['runId'],'status':value['status'],'agent':full['binding']['agent']['id'],'agentVersion':full['binding']['agent']['version'],'agentRuntime':full['binding']['agentRuntime'],
   'nativeSkillCount':len(native),'modelCalls':sum(e['stage']=='model' and e['eventType']=='STARTED' for e in full['events']),'answer':value['answer'],'reportFiles':value.get('reportFiles'),'conversationId':value['conversationId']})
 write(WORK/'PRODUCT-ACCEPTANCE.json',{'status':'PASS_REAL_DEEPSEEK_NATIVE_HARNESS','cases':runs,'verifiedFiles':files,'classification':'Actual model execution, native registry/session and controlled legacy seal; synthetic business inputs','browserGeneratedDemo':'NOT_RUN_HERE; independent QA below','productionOrBusinessAcceptance':'NOT_RUN'})
 print(json.dumps({'status':'PASS','realRuns':len(runs),'verifiedOriginalFiles':len(files),'nativeRuntime':'deepseek-harness'}))

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['start','status','followup','collect']);a=p.parse_args();globals()[a.action]()
