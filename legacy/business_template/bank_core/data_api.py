"""Agent pull API: separate bearer credential and read-only SQLite access."""
from contextlib import contextmanager
import hmac
import json
import os
from pathlib import Path
import re
import sqlite3
import uuid

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from .common import digest

PREFIX='/api/business/v1'

class Reader:
    def __init__(self,path,domain): self.path=Path(path).resolve(); self.domain=domain
    @contextmanager
    def db(self):
        try:
            db=sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True,timeout=5)
            db.row_factory=sqlite3.Row; db.execute('PRAGMA query_only=ON')
            identity=db.execute("SELECT value FROM meta WHERE key='identity'").fetchone()
            try: identity=json.loads(identity['value']) if identity else {}
            except (ValueError,TypeError): raise HTTPException(503,'业务库身份记录无效') from None
            if identity!={'instance':self.domain.instance['id'],'domain':self.domain.instance['domain'],'version':self.domain.version}:
                raise HTTPException(503,'业务库与当前实例或业务定义不符，未跨业务取数')
            yield db
        except sqlite3.Error: raise HTTPException(503,'业务库不可读，未建立空库或返回空数据') from None
        finally:
            if 'db' in locals(): db.close()
    def all(self,sql,args=()):
        with self.db() as db: return [dict(r) for r in db.execute(sql,args)]
    def one(self,sql,args=()):
        rows=self.all(sql,args)
        if not rows: raise HTTPException(404,'记录不存在')
        return rows[0]
    def input(self,row):
        data=json.loads(row.get('payload',row.get('data','null')))
        if row.get('digest') and digest(data)!=row['digest']: raise HTTPException(503,'输入快照摘要不一致')
        return self.domain.platform_input(data)

def load_token():
    token=os.environ.get('BANK_DATA_API_TOKEN',''); file=os.environ.get('BANK_DATA_API_TOKEN_FILE','')
    if token and file: raise ValueError('取数令牌与令牌文件只能配置一项')
    if file: token=Path(file).read_text('utf-8').rstrip('\r\n')
    if token and (not 32<=len(token)<=512 or not token.isascii() or any(ord(c)<33 or ord(c)>126 for c in token)):
        raise ValueError('独立取数令牌须为32至512位无空白ASCII文本')
    return token

def router_for(reader,token):
    async def authorized(request:Request):
        supplied=request.headers.get('authorization','')
        if not token: raise HTTPException(503,'业务取数接口尚未配置独立令牌')
        if not hmac.compare_digest(supplied.encode(),('Bearer '+token).encode()): raise HTTPException(401,'业务取数鉴权失败',headers={'WWW-Authenticate':'Bearer'})
    router=APIRouter(prefix=PREFIX,dependencies=[Depends(authorized)])
    def output(row,response):
        value=reader.input(row); checksum=digest(value)
        response.headers.update({'X-Input-Digest':checksum,'ETag':'"'+checksum+'"','X-Business-Digest':digest(value['businessData']['applications'][0]),'X-Application-Revision':str(row['revision']),'Cache-Control':'no-store'})
        if row.get('snapshot_id') or row.get('id') and 'payload' in row: response.headers['X-Snapshot-Id']=row.get('snapshot_id',row['id'])
        return value
    @router.get('/readyz')
    def ready():
        reader.all('SELECT id FROM cases LIMIT 1'); return {'status':'READY'}
    @router.get('/customers')
    def customers(limit:int=Query(20,ge=1,le=100),offset:int=Query(0,ge=0)):
        groups={}
        for row in reader.all('SELECT data FROM cases ORDER BY id'):
            try: c=reader.domain.customer(json.loads(row['data']))
            except ValueError: raise HTTPException(503,'业务客户标识缺失') from None
            item=groups.setdefault(c['id'],{'customerId':c['id'],'customerName':c['name'],'customerNames':[],'applicationCount':0})
            if c['name'] not in item['customerNames']: item['customerNames'].append(c['name'])
            item['applicationCount']+=1
        items=[{**g,'nameConflict':len(g['customerNames'])>1} for g in groups.values()]
        return {'items':items[offset:offset+limit],'total':len(items),'limit':limit,'offset':offset,'hasMore':offset+limit<len(items)}
    @router.get('/applications')
    def applications(customerId:str|None=None,limit:int=Query(20,ge=1,le=100),offset:int=Query(0,ge=0)):
        items=[]
        for row in reader.all('SELECT id,revision,data FROM cases ORDER BY id'):
            data=json.loads(row['data']); customer=reader.domain.customer(data)
            if customerId and customer['id']!=customerId: continue
            items.append({'applicationId':row['id'],'revision':row['revision'],'customerId':customer['id'],'customerName':customer['name'],'businessDate':data.get('businessDate'),'businessType':data.get('businessType')})
        return {'items':items[offset:offset+limit],'total':len(items),'limit':limit,'offset':offset,'hasMore':offset+limit<len(items)}
    @router.get('/applications/{ident}')
    def application(ident:str):
        row=reader.one('SELECT id,revision,data FROM cases WHERE id=?',(ident,))
        return {'applicationId':row['id'],'revision':row['revision'],'businessData':json.loads(row['data'])}
    @router.get('/applications/{ident}/input')
    def application_input(ident:str,response:Response,revision:int|None=Query(None,ge=1)):
        current=reader.one('SELECT id,revision,data FROM cases WHERE id=?',(ident,))
        if revision is not None:
            rows=reader.all('SELECT application_id,revision,data,digest FROM case_versions WHERE application_id=? AND revision=?',(ident,revision))
            if not rows: raise HTTPException(409,'指定业务修订号不存在，未改读最新版本')
            current=rows[0]
        return output(current,response)
    @router.get('/snapshots/{ident}/input')
    def snapshot_input(ident:str,response:Response): return output(reader.one('SELECT * FROM snapshots WHERE id=?',(ident,)),response)
    @router.get('/report-jobs/{ident}/input')
    def job_input(ident:str,response:Response):
        row=reader.one('SELECT s.*,j.snapshot_id FROM jobs j JOIN snapshots s ON s.id=j.snapshot_id WHERE j.id=?',(ident,))
        return output(row,response)
    @router.get('/openapi.json',include_in_schema=False)
    def openapi():
        api=FastAPI(title='银行业务取数接口',version='1.0.0'); api.include_router(router)
        doc=api.openapi(); doc.setdefault('components',{})['securitySchemes']={'BusinessToken':{'type':'http','scheme':'bearer'}}
        for operations in doc['paths'].values():
            for operation in operations.values(): operation['security']=[{'BusinessToken':[]}]
        return doc
    return router

def create_data_api(domain,database,token=None):
    app=FastAPI(title='银行业务独立取数服务',docs_url=None,redoc_url=None,openapi_url=None)
    app.include_router(router_for(Reader(database,domain),load_token() if token is None else token))
    @app.get('/healthz')
    def health(): return {'status':'UP','service':'bank-business-data-api'}
    @app.middleware('http')
    async def headers(request,call_next):
        response=await call_next(request); response.headers['Cache-Control']='no-store'
        supplied=request.headers.get('X-Request-Id','')
        response.headers['X-Request-Id']=supplied if re.fullmatch(r'[A-Za-z0-9_.-]{1,64}',supplied) else str(uuid.uuid4())
        return response
    return app
