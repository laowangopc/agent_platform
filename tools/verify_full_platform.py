"""Actual authenticated full-platform checks; credentials remain restricted runtime files."""
import argparse,base64,hashlib,json,pathlib,ssl,time,urllib.request,urllib.error,urllib.parse
ROOT=pathlib.Path('D:/CodexRuntime/yitong-universal-agent-platform');WORK=ROOT/'full-platform-20261104';PRIVATE=ROOT/'private/full-platform-12422121078'
CA=pathlib.Path(__file__).resolve().parents[1]/'server/certs/124.221.210.78-product-ca.pem'
BASE='https://124.221.210.78:9443/platform/api'
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=str(CA))))
def api(path,body=None,method=None):
 session=json.loads((PRIVATE/'browser-session.json').read_text());token=session['access_token'];payload=token.split('.')[1];claims=json.loads(base64.urlsafe_b64decode(payload+'='*(-len(payload)%4)))
 if claims['exp']<time.time()+30:
  data=urllib.parse.urlencode({'grant_type':'refresh_token','client_id':'uap-studio','refresh_token':session['refresh_token']}).encode()
  with opener.open(urllib.request.Request('https://124.221.210.78:9443/identity/realms/uap/protocol/openid-connect/token',data=data),timeout=15) as response:session=json.load(response)
  (PRIVATE/'browser-session.json').write_text(json.dumps(session));token=session['access_token']
 req=urllib.request.Request(BASE+path,data=json.dumps(body,ensure_ascii=False).encode() if body is not None else None,headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'},method=method)
 try:
  with opener.open(req,timeout=30) as res:return json.load(res)
 except urllib.error.HTTPError as exc:
  details=exc.read().decode();raise RuntimeError('HTTP '+str(exc.code)+' '+path+' '+details[:1000]) from None
def save(name,value):(WORK/name).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
def configure():
 api('/workbench/overview')
 credentials=api('/workbench/credentials');models=api('/workbench/assets/model');networks=api('/workbench/assets/network')
 if not any(c['id']=='platform-deepseek-key' for c in credentials):
  api('/workbench/credentials',{'id':'platform-deepseek-key','metadata':{'purpose':'model','allowedTarget':['https://api.deepseek.com'],'expiryKnown':False,'scope':['chat-completions']},'secret':(ROOT/'private/model-api-key.txt').read_text().strip()})
 if not any(n['id']=='platform-cloud-direct' for n in networks):
  api('/workbench/assets/network',{'id':'platform-cloud-direct','config':{'name':'云服务器直连模型','status':'AVAILABLE','internalOrigins':[],'externalOrigins':['https://api.deepseek.com'],'routePolicy':'explicit-direct-allowlist','directAuthorizationRef':'user-20261104-cloud-services-direct-no-proxy'}})
 if not any(m['id']=='platform-deepseek-flash' for m in models):
  api('/workbench/assets/model',{'id':'platform-deepseek-flash','config':{'name':'平台共享 DeepSeek Flash','status':'AVAILABLE','provider':'deepseek','protocol':'chat-completions','model':'deepseek-flash','baseUrl':'https://api.deepseek.com','credentialRef':{'id':'platform-deepseek-key','version':'1'},'networkProfileRef':{'id':'platform-cloud-direct','version':'1'},'parameters':{'max_tokens':8192}}})
 policy=api('/workbench/policies/model',{'modelRef':{'id':'platform-deepseek-flash','version':1},'responseFormat':'json_object','thinkingMode':'disabled','maxOutputTokens':8192})
 save('managed-model-policy.json',policy);print(json.dumps({'modelPolicy':policy,'secretValuesPrinted':False},ensure_ascii=False))
def start():
 projects=api('/collaboration/projects')
 if not any(p['id']=='collaboration-live-pilot' for p in projects):api('/collaboration/projects',{'id':'collaboration-live-pilot','name':'项目协作真实模型联调'})
 tasks=[]
 request={'clientTaskId':'pilot-requirements-r1','title':'轻量任务看板需求整理','type':'requirements','prompt':'创建一个纯静态中文任务看板，面向产品研发小组，包含待处理、进行中、已完成三栏、任务新增、编辑、删除、搜索、优先级和本地保存。无登录，无服务器数据，无网络依赖。由分析和独立复核两位成员协作。请整理完整需求，输出 requirement.json 与 summary.json，并明确浏览器验证由产研平台完成。','dependencies':[]}
 first=api('/collaboration/projects/collaboration-live-pilot/tasks',request);tasks.append(first)
 save('live-pilot-tasks.json',tasks);print(json.dumps([{'id':t['id'],'status':t['status'],'runId':t['runId']} for t in tasks]))
def pipeline():
 current=api('/collaboration/projects/collaboration-live-pilot/tasks');first=next(t for t in current if t['type']=='requirements')
 tasks=[first]
 definitions=[('design','静态看板接口与组件契约','根据前序 requirement.json 和 summary.json，形成轻量静态看板的状态、存储接口与组件设计。只输出 architecture.md、api-contract.json。无后端、无网络。必须两名 teammate，一名接口分析、一名独立复核。保持简洁可实施，团队成员完成一次交付后停止；Lead 最多修订一轮。最终 JSON 使用 files:[] 收集已保存的文件。'),('web','任务看板完整静态源码','严格使用前序设计契约，实施一个纯静态中文任务看板。交付 index.html、styles.css、app.js，支持三栏、新增编辑删除、搜索、优先级、刷新本地保存；无后端和网络依赖。必须两名 teammate：一名实现建议、一名独立源码审查，Lead 是唯一文件写者并负责最终完整实现。成员不要反复轮询，Lead 收到内容就写入后送审，最多修订一轮。platform_read_file 读取前序不是路径来源，前序完整内容已在输入上下文；当前文件写入后可读取。最终严格 JSON：status/summary/questions/files:[]/smokeSteps；不宣称已运行浏览器。'),('test','独立系统测试设计与源码复核','独立于 Web 任务执行质量检查，仔细读取前序交付的完整静态源码，由测试用例成员与独立一致性复核成员协作。输出 system-test-cases.json 和 quality-review.md，涵盖 CRUD、搜索、优先级、存储故障、权限边界和响应式。清楚区分源码静态检查与尚未执行的浏览器测试，不冒称浏览器已通过。本任务的交付是测试设计及静态复核，浏览器执行由产研承担；若设计及静态复核完整则执行 SUCCEEDED，浏览器执行状态保持 NOT_RUN。成员最多各一次交付，Lead 最多修订一轮，最终严格 JSON 用 files:[] 收集保存文件。')]
 for kind,title,prompt in definitions:
  task=api('/collaboration/projects/collaboration-live-pilot/tasks',{'clientTaskId':'pilot-'+kind+'-r1','title':title,'type':kind,'prompt':prompt,'dependencies':[tasks[-1]['id']]});tasks.append(task)
 save('live-pipeline.json',tasks);print(json.dumps([{'id':t['id'],'type':t['type'],'status':t['status'],'runId':t['runId']} for t in tasks]))
def status():
 tasks=api('/collaboration/projects/collaboration-live-pilot/tasks');save('live-pilot-current.json',tasks)
 for task in tasks:
  events=api('/collaboration/tasks/'+task['id']+'/events');save('events-'+task['id']+'.json',events)
  if task['runId']:save('run-'+task['runId']+'.json',api('/runs/'+task['runId']))
  print(json.dumps({'id':task['id'],'status':task['status'],'runId':task['runId'],'rootSessionId':task['rootSessionId'],'summary':task['result'].get('summary'),'events':len(events),'files':task['reportFiles']},ensure_ascii=False))
def retry():
 tasks=api('/collaboration/projects/collaboration-live-pilot/tasks');save('pilot-before-retry-'+str(int(time.time()))+'.json',tasks)
 for task in tasks:
  if task['status'] in ['FAILED','PARTIAL','CANCELED']:print(json.dumps(api('/collaboration/tasks/'+task['id']+'/actions',{'action':'retry','expectedRevision':task['revision']}),ensure_ascii=False)[:500])
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['configure','start','pipeline','status','retry']);args=p.parse_args();globals()[args.action]()
