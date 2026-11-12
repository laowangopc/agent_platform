"""Independent authorized client for A01-A10. Never modifies Product Studio."""
from __future__ import annotations
import argparse,base64,hashlib,json,pathlib,secrets,sys,time,urllib.error,urllib.parse,urllib.request
from verify_full_platform import api as management,opener,PRIVATE as ADMIN_PRIVATE
from shared_host_deploy import RUNTIME,PROJECT
WORK=RUNTIME/'design-assets-demo-plugin-20261105';PRIVATE=RUNTIME/'private/design-plugin-20261105';BASE='https://124.221.210.78:9443/platform/api/open/v1/design'
def save(name,value):
    p=WORK/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def request(path,body=None,token=None,method=None):
    token=token or (PRIVATE/'business-token.txt').read_text().strip();req=urllib.request.Request(BASE+path,data=json.dumps(body,ensure_ascii=False).encode() if body is not None else None,headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'},method=method)
    try:
        with opener.open(req,timeout=20) as res:return res.status,json.load(res)
    except urllib.error.HTTPError as error:
        try:body=json.load(error)
        except Exception:body={'message':'No JSON response'}
        return error.code,body
def setup():
    PRIVATE.mkdir(parents=True,exist_ok=True);secret_file=PRIVATE/'business-token.txt'
    if not secret_file.exists():secret_file.write_text(secrets.token_urlsafe(40));secret_file.chmod(0o600)
    token=secret_file.read_text().strip()
    management('/workbench/design/seed',{})
    from integration_mvp.design_seeds import fixtures
    grants={}
    for kind,ident,cfg in fixtures():grants.setdefault(kind,[]).append(ident)
    credentials=management('/workbench/credentials')
    if not any(c['id']=='product-design-token' for c in credentials):management('/workbench/credentials',{'id':'product-design-token','metadata':{'purpose':'platform','allowedTarget':['https://124.221.210.78:9443'],'scope':'design-workflow-only','expiryKnown':True,'expiresAt':'2026-12-05T23:59:00+08:00'},'secret':token})
    callers=management('/workbench/callers')
    config={'name':'产研设计插件独立业务接入','status':'AVAILABLE','credentialRef':{'id':'product-design-token','version':'1'},'capabilities':['assets:read','workflows:execute','agent:chat/report'],'agents':[],'assetGrants':grants}
    if not any(c['id']=='product-design' for c in callers):management('/workbench/callers',{'id':'product-design','config':config})
    models=management('/workbench/assets/model');model=next(m for m in models if m['id']=='platform-deepseek-flash' and m['version']=='1');cfg=model['config']
    if not any(m['id']=='platform-deepseek-flash' and m['version']=='2' for m in models):
        cfg['parameters']={'max_tokens':32768};cfg['description']='Same managed DeepSeek, bounded full static-source output for design plugin';management('/workbench/assets/model',{'id':model['id'],'config':cfg})
    management('/workbench/policies/model',{'modelRef':{'id':'platform-deepseek-flash','version':2},'responseFormat':'json_object','thinkingMode':'disabled','maxOutputTokens':8192})
    save('CLIENT-CONFIG.json',{'baseUrl':BASE,'callerId':'product-design','tokenFile':str(secret_file),'capabilities':config['capabilities'],'assetGrants':grants,'expiresAt':'2026-12-05T23:59:00+08:00','legacyCallerModified':False,'productStudioConnectionRequired':'Product owner wires new client; no Product Studio source/service modified'})
    print(json.dumps({'caller':'product-design','credentialFile':str(secret_file),'capabilities':config['capabilities'],'expiresAt':'2026-12-05T23:59:00+08:00','secretsPrinted':False}))
def previews():
    jobs=[]
    for template in ['uap-ledger','uap-form-detail','uap-kanban']:
        for system in ['uap-enterprise-slate','uap-editorial-jade']:
            result=management('/workbench/design/previews',{'designSystemRef':{'id':system,'version':'1'},'designTemplateRef':{'id':template,'version':'1'}})
            jobs.append({'template':template,'system':system,'runId':result['runId'],'status':result['status']})
    save('PREVIEW-JOBS.json',jobs);print(json.dumps(jobs))
def preview_status():
    rows=[]
    for job in json.loads((WORK/'PREVIEW-JOBS.json').read_text()):
        result=management('/workbench/design/runs/'+job['runId']);save('previews/'+job['runId']+'.json',result);rows.append({**job,'status':result['status'],'quality':result.get('result',{}).get('qualityStatus'),'error':result.get('error')})
    save('PREVIEW-RESULT.json',rows);print(json.dumps(rows,ensure_ascii=False))
def publish():
    for template in ['uap-ledger','uap-form-detail','uap-kanban']:management('/workbench/design/assets/design-template/'+template+'/1/status',{'status':'AVAILABLE'})
    management('/workbench/design/assets/plugin-workflow/uap-web-demo/1/status',{'status':'AVAILABLE'})
    status,value=request('/capabilities');save('CAPABILITIES.json',value);assert status==200;print('Published; available assets',len(value['assets']))
def generate():
    jobs=[]
    for key,template,system,title in [('ledger-slate','uap-ledger','uap-enterprise-slate','客户资料核对台账'),('ledger-jade','uap-ledger','uap-editorial-jade','客户资料核对台账'),('form','uap-form-detail','uap-enterprise-slate','客户事项登记与详情'),('kanban','uap-kanban','uap-editorial-jade','研发交付事项看板')]:
        body={'requestId':'design-live-'+key+'-v1','projectRef':'uap-design-acceptance-'+key,'requirementRevision':1,'workflowRef':{'id':'uap-web-demo','version':'1'},'designSystemRef':{'id':system,'version':'1'},'designTemplateRef':{'id':template,'version':'1'},'input':{'requirement':'生成 '+title+' 桌面 Web Demo。使用给定模板和固定 token，保留其全部关键选择器和交互。使用中国企业业务语境的合成数据，不含真实个人信息。保持源代码完整紧凑，功能不增加范围：台账支持筛选、分页、详情；表单支持必填校验、保存详情、状态推进；看板支持创建、搜索、推进。返回完整 HTML/CSS/JS，旧三字段 answer 契约；smokeSteps 与实际数据一致且有结果断言。'},'repairPolicy':{'owner':'platform','total':1,'used':0}}
        status,value=request('/workflows/execute',body);save('live/'+key+'-submission.json',{'statusCode':status,'request':body,'response':value})
        if status not in {200,202}:raise RuntimeError(str(value))
        jobs.append({'case':key,'runId':value['runId'],'request':body})
    save('LIVE-JOBS.json',jobs);print(json.dumps([{k:v for k,v in row.items() if k!='request'} for row in jobs]))
def live_status():
    rows=[]
    for job in json.loads((WORK/'LIVE-JOBS.json').read_text()):
        status,value=request('/runs/'+job['runId']);save('live/'+job['case']+'-result.json',value);rows.append({'case':job['case'],'http':status,'runId':job['runId'],'status':value.get('status'),'phase':value.get('phase'),'quality':value.get('result',{}).get('qualityStatus'),'error':value.get('error'),'repairs':value.get('result',{}).get('repairBudget')})
    save('LIVE-RESULT.json',rows);print(json.dumps(rows,ensure_ascii=False))
if __name__=='__main__':
    # Imports only project-owned Python packages; no provider credentials are printed.
    sys.path.insert(0,str(PROJECT/'platform/worker'))
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['setup','previews','preview_status','publish','generate','live_status']);args=parser.parse_args();globals()[args.action]()
