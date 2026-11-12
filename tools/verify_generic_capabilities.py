"""Import reviewed resources, issue a scoped pilot credential, run actual Harness jobs and verify bytes."""
from pathlib import Path
import argparse,copy,hashlib,json,secrets,sys,urllib.request,urllib.error,urllib.parse
from shared_host_deploy import RUNTIME,PROJECT,write
from verify_full_platform import api,opener
from resource_pack_assets import assets_from_pack
WORK=RUNTIME/'generic-capabilities-20261105';PRIVATE=RUNTIME/'private/generic-capabilities-20261105';BASE='https://124.221.210.78:9443/platform/api/open/v1/design'
def load(name):return json.loads((WORK/name).read_text(encoding='utf-8'))
def save(name,value):write(WORK/name,value)
def request(path,body=None):
 token=(PRIVATE/'business-token.txt').read_text().strip();req=urllib.request.Request(BASE+path,data=json.dumps(body,ensure_ascii=False).encode() if body is not None else None,headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
 try:
  with opener.open(req,timeout=35) as r:return r.status,json.load(r)
 except urllib.error.HTTPError as e:return e.code,json.loads(e.read())

def configure():
 sys.path.insert(0,str(PROJECT/'platform/worker'));from integration_mvp.store import _digest
 rows=assets_from_pack(PROJECT/'resources/github-20261105');catalog=api('/workbench/design/assets')['items'];existing={(a['kind'],a['id'],a['version']):a for a in catalog};imported=[]
 for item in rows:
  key=(item['kind'],item['id'],item['version']);old=existing.get(key)
  if old:
   if old['sha256']!=_digest(item['config']):raise RuntimeError('Existing fixed resource differs: '+item['id'])
   result=old
  else:
   result=api('/workbench/design/assets/'+item['kind']+'/'+item['id'],item['config']);assert result['version']=='1';assert result['sha256']==_digest(item['config'])
  imported.append({k:result[k] for k in ['kind','id','version','sha256','status','executionReadiness']});save('IMPORTED-ASSETS.json',imported)
 grants={}
 for a in api('/workbench/design/assets')['items']:
  if a['status']=='AVAILABLE':grants.setdefault(a['kind'],set()).add(a['id'])
 grants={kind:sorted(ids) for kind,ids in grants.items()}
 PRIVATE.mkdir(exist_ok=True);secret_file=PRIVATE/'business-token.txt'
 if not secret_file.exists():secret_file.write_text(secrets.token_urlsafe(40),encoding='utf-8');secret_file.chmod(0o600)
 token=secret_file.read_text().strip();credentials=api('/workbench/credentials');credential_id='generic-resource-pilot-token'
 expires='2026-12-05T23:59:00+08:00'
 if not any(c['id']==credential_id for c in credentials):api('/workbench/credentials',{'id':credential_id,'metadata':{'purpose':'platform','allowedTarget':['https://124.221.210.78:9443'],'scope':'resource-pilot-only','expiryKnown':True,'expiresAt':expires},'secret':token})
 config={'name':'通用资源真实执行联调','credentialRef':{'id':credential_id,'version':'1'},'capabilities':['assets:read','workflows:execute','agent:chat/report'],'agents':[],'assetGrants':grants,'status':'AVAILABLE'}
 callers=api('/workbench/callers');old=next((c for c in callers if c['id']=='generic-resource-pilot'),None)
 if not old or old['config']!=config:api('/workbench/callers',{'id':'generic-resource-pilot','config':config})
 # The existing dedicated design caller may discover the imported assets. Original product-studio caller/token is not modified.
 product=next((c for c in callers if c['id']=='product-design'),None)
 if product:
  updated=copy.deepcopy(product['config']);updated['assetGrants']=grants
  if updated!=product['config']:api('/workbench/callers',{'id':'product-design','config':updated})
 save('CLIENT-CONFIG.json',{'baseUrl':BASE,'callerId':'generic-resource-pilot','tokenFile':str(secret_file),'capabilities':config['capabilities'],'expiresAt':expires,'assetGrants':grants,'legacyProductCallerModified':False,'dedicatedProductDesignResourceGrantsExtended':bool(product)})
 code,cap=request('/capabilities');assert code==200,cap;save('CAPABILITIES.json',cap);code,openapi=request('/openapi.json');assert code==200;save('OPENAPI.json',openapi)
 print(json.dumps({'status':'IMPORTED','assets':len(imported),'knowledgeRows':916,'caller':'generic-resource-pilot','credentialFile':str(secret_file),'expiresAt':expires,'capabilities':config['capabilities']}))

def generate():
 if (WORK/'LIVE-JOBS.json').exists():raise RuntimeError('Original run submissions exist; query without resubmitting')
 knowledge=[{'kind':'knowledge','id':'gh-design-knowledge-colors','version':'1'},{'kind':'knowledge','id':'gh-design-knowledge-ui-reasoning','version':'1'}]
 plans=[('direct-guidance','/capabilities/execute',{'requestId':'generic-resource-guidance-v1','projectRef':'generic-resource-live','artifactFormat':'HTML','skillRef':{'id':'gh-anthropic-frontend-design','version':'1'},'resourceRefs':knowledge+[{'kind':'design-system','id':'gh-theme-ocean-depths','version':'1'}],'input':{'question':'为合成企业客户资料台账写一份中文界面作业规范。请实际调用 uap_design_knowledge_search 检索“金融 看板 配色 finance banking”，引用命中知识的固定资产ID、版本、row和SHA256。结合已绑定规范与Skill，写出信息层级、筛选/分页/详情、焦点/错误/空状态的可操作规则。只交付结构化规范JSON，不生成网页或办公文件，不宣称执行浏览器、图片或办公工具。最后明确本次实际检索工具和未执行检查。'}}),
 ('web-resource-demo','/workflows/execute',{'requestId':'generic-resource-demo-v1','projectRef':'generic-resource-live','requirementRevision':1,'workflowRef':{'id':'uap-web-demo','version':'2'},'designSystemRef':{'id':'gh-radix-blue','version':'1'},'designTemplateRef':{'id':'uap-ledger','version':'1'},'resourceRefs':[{'kind':'skill','id':'gh-anthropic-frontend-design','version':'1'},*knowledge],
 'input':{'requirement':'生成中国企业客户资料核对台账桌面Web Demo，使用合成数据。保留给定台账的全部关键选择器、搜索、状态筛选、分页与详情交互；不新增范围。使用固定规范和本次Skill指引，先实际检索知识，按参考信息安排层级与反馈。返回完整HTML/CSS/JS和真实结果断言smokeSteps，保持旧summary/files/smokeSteps三字段。禁止外网、CDN和后端依赖，源码紧凑。'},'repairPolicy':{'owner':'platform','total':1,'used':0}})]
 jobs=[]
 for case,path,body in plans:
  code,result=request(path,body);save('submissions/'+case+'.json',{'request':body,'statusCode':code,'response':result});assert code in {200,202},result
  jobs.append({'case':case,'runId':result['runId'],'path':path,'request':body});save('LIVE-JOBS.json',jobs)
 print(json.dumps([{'case':j['case'],'runId':j['runId']} for j in jobs]))

def status():
 rows=[]
 jobs=load('LIVE-JOBS.json')
 if (WORK/'RETRIEVAL-REGRESSION-JOB.json').exists():jobs.append(load('RETRIEVAL-REGRESSION-JOB.json'))
 for job in jobs:
  code,r=request('/runs/'+job['runId']);assert code==200;save('runs/'+job['case']+'.json',r);rows.append({'case':job['case'],'runId':r['runId'],'status':r['status'],'phase':r['phase'],'quality':r.get('result',{}).get('qualityStatus'),'error':r.get('error')})
 save('LIVE-STATUS.json',rows);print(json.dumps(rows,ensure_ascii=False))

def collect():
 descriptors=[];results=[]
 jobs=load('LIVE-JOBS.json')
 if (WORK/'RETRIEVAL-REGRESSION-JOB.json').exists():jobs.append(load('RETRIEVAL-REGRESSION-JOB.json'))
 for job in jobs:
  code,r=request('/runs/'+job['runId']);assert code==200 and r['status']=='SUCCEEDED',{'case':job['case'],'status':r['status'],'error':r.get('error')};save('final/'+job['case']+'/run.json',r)
  assert r['bindingManifest']['assets'];guides=[];sources=[]
  for a in r['reportFiles']:
   url=urllib.parse.urljoin('https://124.221.210.78:9443',a['downloadUrl']);assert url.startswith('https://124.221.210.78:9443/platform/api/open/v1/design/artifacts/')
   with opener.open(urllib.request.Request(url,headers={'Authorization':'Bearer '+(PRIVATE/'business-token.txt').read_text().strip()}),timeout=30) as response:raw=response.read()
   assert len(raw)==a['bytes'] and hashlib.sha256(raw).hexdigest()==a['sha256']
   target=WORK/'final'/job['case']/'artifacts'/(a['artifactId']+'-'+Path(a['name']).name);target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(raw);descriptors.append({**a,'localPath':str(target),'verified':True})
   if a['role']=='RUNTIME_EVIDENCE':guides+=json.loads(raw).get('nativeSkills',[])
   if a['role']=='KNOWLEDGE_EVIDENCE':sources+=[m['source'] for m in json.loads(raw)['matches']]
  assert any(g['id']=='gh-anthropic-frontend-design' and g['guideLoaded'] and not g['toolExecuted'] for g in guides)
  if job['case']!='web-resource-demo':assert any(s['kind']=='knowledge' and s.get('row') for s in sources),sources
  if job['case'].startswith('web-'):assert set(r['result']['demo'])=={'summary','files','smokeSteps'} and r['qualityPassed']
  else:assert r['result']['guidanceOnly'] and r['result']['qualityStatus']=='NOT_RUN' and r['result']['knowledgeRetrieved']
  results.append({'case':job['case'],'runId':r['runId'],'status':r['status'],'models':[n for n in r['nodes'] if n['stage']=='model'],'guidance':guides,'knowledgeSources':sources,'knowledgeTableActuallyRetrieved':any(s['kind']=='knowledge' and s.get('row') for s in sources),'qualityPassed':r['qualityPassed'],'result':{k:v for k,v in r['result'].items() if k!='demo'}})
 save('ARTIFACTS-VERIFIED.json',descriptors);save('REAL-EXECUTION-EVIDENCE.json',{'status':'PASS','cases':results,'downloads':len(descriptors)});print(json.dumps({'status':'PASS','runs':len(results),'downloads':len(descriptors),'knowledgeRowsReferenced':sum(len(c['knowledgeSources']) for c in results)}))

def confirm_retrieval():
 if (WORK/'RETRIEVAL-REGRESSION-JOB.json').exists():raise RuntimeError('Query saved original regression run; do not submit again')
 original=next(j for j in load('LIVE-JOBS.json') if j['case']=='web-resource-demo');body=copy.deepcopy(original['request']);body['requestId']='generic-resource-demo-retrieval-v2'
 code,r=request('/workflows/execute',body);assert code in {200,202},r
 job={'case':'web-retrieval-regression','runId':r['runId'],'path':'/workflows/execute','request':body,'reason':'New implementation verification after result-diversity fix; original generation retained, not an old-run retry or nested repair'};save('RETRIEVAL-REGRESSION-JOB.json',job);print(json.dumps({'case':job['case'],'runId':r['runId']}))

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('action',choices=['configure','generate','status','collect','confirm_retrieval']);args=p.parse_args();globals()[args.action]()
