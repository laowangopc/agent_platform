"""Shared application shell; no bank-acceptance business fields in this module."""
import asyncio
import base64
from contextlib import asynccontextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
import uuid

from fastapi import FastAPI, HTTPException, Request, Query
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
import httpx

from .adapter import DEFAULT_CONFIG, validate_config, http_request, at, redact, ACTIVE, DONE, FAILED, request_payload
from .agent_chat import execute_chat, artifact_list
from .auth import Auth, SESSION_SECONDS
from .batch_execution import run_cases, validate_concurrency
from .common import dumps, digest, now, CATEGORIES
from .connection import validate_connection_config, test_connection
from .data_api import Reader, router_for, load_token
from .domain import Domain, ROOT
from .reports import normalize_report
from .materials import MaterialArchive
from .scoring import score, summarize
from .store import Store, Conflict

def create_app(instance_file=None,runtime=None,admin_password=None):
    domain=Domain(instance_file); store=Store(domain,runtime); auth=Auth(store,admin_password)
    material_archive=MaterialArchive(store.root)
    tasks=set(); batches=set(); cookie='bank_'+domain.instance['id'].replace('-','_')
    config_file=store.root/'platform.json'
    @asynccontextmanager
    async def lifespan(app):
        yield
        for task in list(tasks): task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
    app=FastAPI(title=domain.instance['title'],docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)
    app.state.store=store; app.state.domain=domain; app.state.tasks=tasks
    app.include_router(router_for(Reader(store.path,domain),load_token()))
    app.mount('/static',StaticFiles(directory=ROOT/'static'),name='static')
    def config():
        if config_file.exists(): return validate_config(json.loads(config_file.read_text('utf-8')))
        return deepcopy(DEFAULT_CONFIG)
    def spawn(coro):
        task=asyncio.create_task(coro); tasks.add(task); task.add_done_callback(tasks.discard); return task
    def required_case(ident):
        case=store.case(ident)
        if case is None: raise HTTPException(404,'业务不存在')
        return case
    def required_job(ident):
        job=store.one('SELECT * FROM jobs WHERE id=?',(ident,))
        if job is None: raise HTTPException(404,'任务不存在')
        return job
    def public_case(case):
        return {'applicationId':case['id'],'revision':case['revision'],'data':case['data'],
                'customer':domain.customer(case['data']),'updatedAt':case['updated_at']}
    def public_job(job,details=False):
        result={k:job[k] for k in ('id','application_id','snapshot_id','state','remote_id','created_at','updated_at','error','report_type','report_digest','evaluation_id')}
        result['binding']={k:v for k,v in json.loads(job['binding']).items() if k not in ('authEnv','authHeader','authPrefix')}
        result['observations']=json.loads(job['report_structured'] or '{}')
        if details:
            result['artifacts']=artifact_list(store,job['id'])
            result['events']=[{**r,'payload':json.loads(r['payload'])} for r in store.all('SELECT * FROM events WHERE job_id=? ORDER BY id',(job['id'],))]
            result['reviews']=store.all('SELECT * FROM reviews WHERE job_id=? ORDER BY rowid DESC',(job['id'],))
            snap=store.one('SELECT * FROM snapshots WHERE id=?',(job['snapshot_id'],))
            result['snapshot']={k:v for k,v in snap.items() if k!='payload'}
            case=required_case(job['application_id'])
            latest=store.one('SELECT id FROM jobs WHERE application_id=? ORDER BY rowid DESC LIMIT 1',(job['application_id'],))
            result['canReview']=job['state']=='COMPLETED' and case['revision']==snap['revision'] and latest['id']==job['id']
        return result
    async def execute(ident,resume=False):
        job=required_job(ident); c=json.loads(job['binding'])
        if not c['enabled']:
            store.update_job(ident,'NOT_CONFIGURED',error='尚未配置本业务智能体，未调用平台或生成报告'); return
        try:
            if c['protocol']=='agent-chat':
                await execute_chat(store,ident,c,store.update_job,domain,resume=resume); return
            snap=store.one('SELECT * FROM snapshots WHERE id=?',(job['snapshot_id'],))
            store.update_job(ident,'SUBMITTING')
            payload=request_payload(c,json.loads(snap['payload']),ident,snap['digest'])
            store.event(ident,'REQUEST',redact({'method':'POST','path':c['submitPath'],'body':payload},c))
            raw=await http_request(c,'POST',c['submitPath'],payload,ident)
            remote=None
            for _ in range(c['maxPolls']):
                data=at(raw,c['resultPath'])
                if not isinstance(data,dict): raise ValueError('平台返回结果路径未匹配对象')
                remote=at(data,c['idPath']) or remote
                state=str(at(data,c['statusField'],'')).upper()
                store.event(ident,'RESPONSE',redact(raw,c))
                store.update_job(ident,'RUNNING',remote_id=str(remote) if remote is not None else None,result=dumps(redact(raw,c)))
                if state in DONE:
                    body,media,checksum,observations=normalize_report(at(data,c['reportPath']),c,domain=domain)
                    token=os.environ.get(c['authEnv'],'')
                    if token and token.encode() in body: raise ValueError('平台报告含鉴权凭据，已阻止保存')
                    store.update_job(ident,'COMPLETED',error=None,report_content=body,report_type=media,report_digest=checksum,report_structured=dumps(observations)); return
                if state in FAILED: raise ValueError('平台返回失败状态：'+state)
                if state not in ACTIVE or not remote: raise ValueError('无法安全识别平台任务状态或编号')
                await asyncio.sleep(c['pollIntervalSeconds'])
                from urllib.parse import quote
                raw=await http_request(c,'GET',c['statusPath'].replace('{id}',quote(str(remote),safe='')))
            store.update_job(ident,'UNKNOWN',error='轮询截止，请核实原任务；未自动重发')
        except (TimeoutError,httpx.TimeoutException):
            store.update_job(ident,'UNKNOWN',error='请求超时，平台执行结果待确认；未自动重发')
        except httpx.RequestError:
            store.update_job(ident,'UNKNOWN',error='平台通信中断，提交结果待确认；未自动重发')
        except (ValueError,KeyError,TypeError) as exc:
            store.update_job(ident,'FAILED',error=redact(str(exc),c))
            store.event(ident,'FAILED',{'message':redact(str(exc),c)})
    app.state.execute=execute

    @app.exception_handler(Conflict)
    async def conflict(request,exc): return JSONResponse({'detail':str(exc)},status_code=409)
    @app.exception_handler(ValueError)
    async def invalid(request,exc): return JSONResponse({'detail':str(exc)},status_code=422)
    @app.middleware('http')
    async def access(request,call_next):
        path=request.url.path
        public=path in ('/login','/api/auth/login','/api/public/instance','/healthz') or path.startswith('/static/') or path.startswith('/api/business/v1/')
        if request.method not in ('GET','HEAD','OPTIONS'):
            origin=request.headers.get('origin')
            if origin and origin!=str(request.base_url).rstrip('/'):
                return JSONResponse({'detail':'请求来源与当前系统不一致'},status_code=403)
        if not public:
            user=auth.user(request.cookies.get(cookie))
            if not user:
                if path.startswith('/api/'): return JSONResponse({'detail':'请先登录'},status_code=401)
                return RedirectResponse('/login',status_code=303)
            request.state.user=user
        response=await call_next(request)
        response.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','X-Frame-Options':'SAMEORIGIN'})
        return response
    @app.get('/healthz')
    def health(): return {'status':'UP','instanceId':domain.instance['id'],'version':domain.instance['version']}
    @app.get('/api/public/instance')
    def public_instance(): return {'title':domain.instance['title'],'instanceId':domain.instance['id']}
    @app.get('/login')
    def login_page(): return FileResponse(ROOT/'static/login.html')
    @app.post('/api/auth/login')
    async def login(request:Request):
        body=await request.json(); token=auth.login(body.get('username'),body.get('password'),request.cookies.get(cookie))
        if not token: raise HTTPException(401,'账号或密码错误')
        response=JSONResponse({'user':auth.user(token)})
        response.set_cookie(cookie,token,max_age=SESSION_SECONDS,httponly=True,samesite='strict',secure=request.url.scheme=='https',path='/')
        return response
    @app.post('/api/auth/logout')
    def logout(request:Request):
        auth.logout(request.cookies.get(cookie)); response=JSONResponse({'ok':True}); response.delete_cookie(cookie); return response
    @app.get('/api/auth/me')
    def me(request:Request): return request.state.user
    @app.get('/')
    def root(): return RedirectResponse('/business',status_code=303)
    @app.get('/business')
    @app.get('/evaluation')
    def workspace(): return FileResponse(ROOT/'static/index.html')
    @app.get('/api/instance')
    def instance(): return domain.public()
    @app.get('/api/applications')
    def applications(q:str='',page:int=Query(1,ge=1),limit:int=Query(15,ge=1,le=100)):
        rows=[public_case(store.case(r['id'])) for r in store.all('SELECT id FROM cases ORDER BY updated_at DESC,id')]
        if q: rows=[r for r in rows if q.lower() in dumps(r).lower()]
        start=(page-1)*limit
        return {'items':rows[start:start+limit],'total':len(rows),'page':page,'limit':limit}
    @app.get('/api/applications/{ident}')
    def application(ident:str):
        case=public_case(required_case(ident)); case['jobs']=[public_job(j) for j in store.all('SELECT * FROM jobs WHERE application_id=? ORDER BY rowid DESC',(ident,))]; return case
    @app.post('/api/applications')
    async def add_application(request:Request):
        body=await request.json(); return public_case(store.save_case(body.get('data')))
    @app.put('/api/applications/{ident}')
    async def save_application(ident:str,request:Request):
        required_case(ident); body=await request.json()
        if body.get('data',{}).get('applicationId')!=ident: raise ValueError('申请编号不能在更正时改变')
        return public_case(store.save_case(body.get('data'),body.get('revision')))
    @app.post('/api/applications/{ident}/review')
    async def review(ident:str,request:Request):
        required_case(ident); body=await request.json()
        job,created=store.create_job(ident,config(),confirm_unknown=body.get('confirmUnknown') is True)
        if created: spawn(execute(job['id']))
        return {**public_job(job),'created':created}
    @app.get('/api/applications/{ident}/materials')
    def materials(ident:str):
        case=required_case(ident)
        return material_archive.catalog(case)
    @app.post('/api/applications/{ident}/materials/{material}')
    async def upload_material(ident:str,material:str,request:Request):
        case=required_case(ident); body=await request.json()
        content=body.get('contentBase64')
        if not isinstance(content,str) or len(content)>12*1024*1024: raise ValueError('材料内容无效或超过8MiB')
        try: content=base64.b64decode(content,validate=True)
        except ValueError: raise ValueError('材料内容不是有效Base64') from None
        result,created=material_archive.register(case,material,content,body.get('mediaType'),body.get('fileName'),body.get('inputDigest'),source_type='UPLOADED_ORIGINAL',provenance={'uploadedBy':request.state.user['username']})
        store.audit('MATERIAL_REGISTERED',{'applicationId':ident,'materialId':material,'sha256':result['sha256'],'created':created})
        return {**result,'created':created}
    @app.get('/api/applications/{ident}/material-images/{image}/content')
    def material_content(ident:str,image:str):
        required_case(ident); result=material_archive.file(ident,image)
        if not result: raise HTTPException(404,'材料原件不存在')
        row,path=result
        return FileResponse(path,media_type=row['media_type'],headers={'Content-Security-Policy':"sandbox; default-src 'none'; frame-ancestors 'self'"})
    @app.get('/api/jobs')
    def jobs(): return {'items':[public_job(j) for j in store.all('SELECT * FROM jobs ORDER BY rowid DESC LIMIT 200')]}
    @app.get('/api/jobs/{ident}')
    def job(ident:str): return public_job(required_job(ident),True)
    @app.post('/api/jobs/{ident}/resume-download')
    async def resume_download(ident:str):
        row=required_job(ident)
        if row['state']!='FAILED' or not json.loads(row['result'] or '{}').get('reportFiles'): raise Conflict('只有已取得报告清单且下载失败的任务可以续取原件')
        store.update_job(ident,'RUNNING',error=None); spawn(execute(ident,True)); return {'ok':True}
    @app.get('/api/jobs/{ident}/report')
    def report(ident:str,download:bool=False):
        row=required_job(ident)
        if not row['report_digest']: raise HTTPException(404,'报告原件尚未保存')
        media=row['report_type']; headers={'Content-Security-Policy':"sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:; frame-ancestors 'self'"}
        if download: headers['Content-Disposition']='attachment; filename="report-'+ident+('.pdf' if media=='application/pdf' else '.html' if media=='text/html' else '.txt')+'"'
        return Response(row['report_content'],media_type=media,headers=headers)
    @app.get('/api/jobs/{ident}/artifacts/{artifact}')
    def artifact(ident:str,artifact:str):
        required_job(ident); row=store.one('SELECT * FROM job_artifacts WHERE id=? AND job_id=?',(artifact,ident))
        if not row: raise HTTPException(404,'报告附件不存在')
        from urllib.parse import quote
        return Response(row['content'],media_type=row['media_type'],headers={'Content-Disposition':"attachment; filename*=UTF-8''"+quote(row['file_name'])})
    @app.post('/api/jobs/{ident}/human-review')
    async def human_review(ident:str,request:Request):
        body=await request.json(); row=required_job(ident); public=public_job(row,True)
        if not public['canReview'] or body.get('reportDigest')!=row['report_digest'] or body.get('snapshotId')!=row['snapshot_id']: raise Conflict('报告或业务快照已变化，历史报告仅供查阅')
        if body.get('decision') not in ('APPROVE','SUPPLEMENT','REJECT','MANUAL'): raise ValueError('请选择办理意见')
        opinion=body.get('opinion','')
        if not isinstance(opinion,str) or not 8<=len(opinion.strip())<=3000: raise ValueError('请填写8至3000字意见及依据')
        if body.get('confirmed') is not True: raise ValueError('请确认已核对报告与业务资料')
        with store.db() as db:
            ident_review=str(uuid.uuid4())
            db.execute('INSERT INTO reviews VALUES(?,?,?,?,?,?,?,?)',(ident_review,ident,row['snapshot_id'],row['report_digest'],request.state.user['username'],body['decision'],opinion.strip(),now()))
        store.audit('HUMAN_REVIEW_RECORDED',{'reviewId':ident_review,'jobId':ident}); return {'id':ident_review}
    @app.get('/api/platform')
    def platform():
        c=config(); return {'config':c,'credentialConfigured':bool(os.environ.get(c['authEnv'])),'dataApiConfigured':bool(load_token())}
    @app.put('/api/platform')
    async def save_platform(request:Request):
        c=validate_config(await request.json())
        temporary=config_file.with_suffix('.tmp'); temporary.write_text(dumps(c),encoding='utf-8'); temporary.replace(config_file)
        store.audit('PLATFORM_CONFIGURED',{'protocol':c['protocol'],'agentKey':c['agentKey'],'enabled':c['enabled']}); return c
    @app.post('/api/platform/test-connection')
    async def connection(request:Request): return await test_connection(validate_connection_config(await request.json()))

    def require_evaluation():
        if not domain.evaluation: raise HTTPException(404,'此实例未启用评测功能')
    @app.get('/api/evaluations/cases')
    def evaluation_cases():
        require_evaluation()
        return {'items':[{**public_case(store.case(r['id'])),'family':r['family'],'split':r['split'],'scenario':r['scenario'],'title':r['title'],'gold':json.loads(r['gold'])} for r in store.all('SELECT * FROM cases ORDER BY id')]}
    @app.put('/api/evaluations/cases/{ident}/gold')
    async def gold(ident:str,request:Request):
        require_evaluation(); case=required_case(ident); body=await request.json(); value=body.get('gold')
        if body.get('revision')!=case['revision']: raise Conflict('标准答案对应的业务版本已变化')
        if not isinstance(value,dict) or value.get('status') not in ('PENDING_REVIEW','CONFIRMED'): raise ValueError('标准答案须有明确审阅状态')
        if value['status']=='CONFIRMED' and not value.get('source'): raise ValueError('确认标准答案前须填写独立来源依据')
        with store.db() as db:
            db.execute('UPDATE cases SET gold=? WHERE id=?',(dumps(value),ident))
            if case['split']=='holdout': db.execute("UPDATE cases SET split='regression' WHERE family=?",(case['family'],))
        store.audit('GOLD_REVISED',{'applicationId':ident,'revision':case['revision'],'source':value.get('source'),'retiredFamily':case['family'] if case['split']=='holdout' else None}); return {'ok':True}
    @app.get('/api/evaluations')
    def evaluations():
        require_evaluation(); return {'items':[{**r,'summary':json.loads(r['summary'] or 'null'),'items':json.loads(r['items'])} for r in store.all('SELECT * FROM evaluations ORDER BY rowid DESC')]}
    async def run_batch(ident,items,c,concurrency):
        results=[]
        try:
            async def one(item):
                case=required_case(item['applicationId'])
                if case['revision']!=item['revision'] or digest(case['data'])!=item['inputDigest']:
                    raise Conflict('选定案例的业务资料已变化，批次已中断；未改用新输入评分')
                row,created=store.create_job(case['id'],c,evaluation=ident)
                if not created: raise Conflict('该业务已有执行中任务，本批次未重复提交')
                await execute(row['id']); job=required_job(row['id'])
                results.append({'applicationId':case['id'],'jobId':row['id'],'state':job['state'],'score':score(item['gold'],public_job(job))})
                with store.db() as db: db.execute('UPDATE evaluations SET summary=? WHERE id=?',(dumps({**summarize(results),'results':results}),ident))
                return job['state']
            scheduling=await run_cases(items,concurrency,one)
            state='INTERRUPTED' if scheduling['interrupted'] else 'COMPLETED'
            by_id={r['applicationId']:r for r in results}
            complete_results=[by_id.get(item['applicationId']) or {'applicationId':item['applicationId'],'jobId':None,'state':'NOT_RUN','score':score(item['gold'],{'state':'NOT_RUN','observations':{},'report_digest':None})} for item in items]
            summary={**summarize(complete_results),'results':complete_results,'scheduling':scheduling,'selected':len(items),'unexecuted':len(items)-len(results)}
            with store.db() as db: db.execute('UPDATE evaluations SET state=?,summary=?,completed_at=? WHERE id=?',(state,dumps(summary),now(),ident))
        finally: batches.discard(ident)
    @app.post('/api/evaluations')
    async def create_evaluation(request:Request):
        require_evaluation(); body=await request.json()
        if batches: raise Conflict('当前已有执行中的批次，请等待结束')
        ids=body.get('applicationIds'); concurrency=validate_concurrency(body.get('concurrency',1))
        if not isinstance(ids,list) or not ids or len(ids)>200 or len(set(ids))!=len(ids): raise ValueError('请选择1至200个不重复案例')
        items=[]
        for ident in ids:
            case=required_case(ident)
            latest=store.one('SELECT state FROM jobs WHERE application_id=? ORDER BY rowid DESC LIMIT 1',(ident,))
            if latest and latest['state'] in ('QUEUED','SUBMITTING','RUNNING','UNKNOWN'): raise Conflict('选中业务存在执行中或结果待确认的任务')
            items.append({'applicationId':ident,'revision':case['revision'],'inputDigest':digest(case['data']),'gold':case['gold']})
        ident=str(uuid.uuid4()); c=config()
        with store.db() as db: db.execute('INSERT INTO evaluations VALUES(?,?,?,?,?,?,?)',(ident,'RUNNING',dumps(c),dumps(items),now(),None,None))
        batches.add(ident); spawn(run_batch(ident,items,c,concurrency)); return {'id':ident,'state':'RUNNING','selected':len(items)}
    @app.get('/api/evaluations/{ident}')
    def evaluation(ident:str):
        require_evaluation(); row=store.one('SELECT * FROM evaluations WHERE id=?',(ident,))
        if not row: raise HTTPException(404,'批次不存在')
        return {**row,'binding':json.loads(row['binding']),'items':json.loads(row['items']),'summary':json.loads(row['summary'] or 'null')}
    @app.get('/api/feedback')
    def feedback():
        require_evaluation(); return {'items':store.all('SELECT * FROM feedback ORDER BY rowid DESC')}
    @app.post('/api/feedback')
    async def add_feedback(request:Request):
        require_evaluation(); body=await request.json(); required_case(body.get('applicationId'))
        if body.get('category') not in CATEGORIES or not isinstance(body.get('title'),str) or not 2<=len(body['title'])<=200: raise ValueError('请填写有效的问题分类和标题')
        description=body.get('description','')
        if not isinstance(description,str) or not 2<=len(description)<=5000: raise ValueError('请填写2至5000字问题描述')
        job=body.get('jobId')
        if job and required_job(job)['application_id']!=body['applicationId']: raise Conflict('报告与业务不匹配')
        ident=str(uuid.uuid4()); stamp=now()
        with store.db() as db: db.execute('INSERT INTO feedback VALUES(?,?,?,?,?,?,?,?,?,?)',(ident,body['applicationId'],job,body['category'],body['title'],description,'OPEN','',stamp,stamp))
        return {'id':ident}
    @app.patch('/api/feedback/{ident}')
    async def update_feedback(ident:str,request:Request):
        require_evaluation(); body=await request.json()
        if body.get('status') not in ('OPEN','IN_PROGRESS','RESOLVED'): raise ValueError('问题状态无效')
        if not isinstance(body.get('review',''),str) or len(body.get('review',''))>5000: raise ValueError('处理说明无效')
        with store.db() as db:
            if not db.execute('SELECT id FROM feedback WHERE id=?',(ident,)).fetchone(): raise HTTPException(404,'问题不存在')
            db.execute('UPDATE feedback SET status=?,review=?,updated_at=? WHERE id=?',(body['status'],body.get('review',''),now(),ident))
        return {'ok':True}
    @app.get('/api/feedback-export')
    def feedback_export():
        require_evaluation()
        data={'instance':domain.public(),'feedback':feedback()['items'],'evaluations':evaluations()['items'],'exportedAt':now()}
        return Response(dumps(data),media_type='application/json',headers={'Content-Disposition':'attachment; filename="feedback.json"'})
    @app.get('/api/audit')
    def audit(): return {'items':[{**r,'payload':json.loads(r['payload'])} for r in store.all('SELECT * FROM audit ORDER BY id DESC LIMIT 200')]}
    return app
