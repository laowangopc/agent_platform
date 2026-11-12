"""Versioned read-only application-auth HTTP connector; source facts never imply approval."""
from __future__ import annotations
import asyncio,base64,copy,hashlib,json,os,re,time
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import quote
import httpx
from .common import WorkerError

DEFAULT_BASE='https://bank-acdata-api-angxthygbv.cn-hangzhou.fcapp.run/api/data/v1'
# Bank 1.1.0 catalog entities have no customer owner. The bank still checks
# application scopes and this adapter still requires a current customer grant.
PUBLIC_ENTITIES=frozenset({'product','calendar','registered_product','product_share','product_terms','product_document','sales_channel','risk_scheme_mapping','product_identity_mapping','loan_policy','label_definition','check_definition','sale_state'})
MAX_BANK_CALLS=192
def canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def sha(value):return hashlib.sha256(canonical(value).encode()).hexdigest()
def instant(value):
    if not isinstance(value,str):return None
    try:
        d=datetime.fromisoformat(value.replace('Z','+00:00'));return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d
    except ValueError:return None
def catalog():
    path=os.getenv('UAP_BANK_CATALOG_FILE')
    if not path:return None
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def profile():
    path=os.getenv('UAP_BANK_PROFILE_FILE')
    if not path:raise WorkerError('BANK_PROFILE_NOT_CONFIGURED','银行服务尚未配置',503)
    p=Path(path)
    if p.is_symlink() or not p.is_file():raise WorkerError('BANK_PROFILE_NOT_CONFIGURED','银行服务配置不可读取',503)
    v=json.loads(p.read_text(encoding='utf-8-sig'))
    if v.get('baseUrl')!=DEFAULT_BASE or not v.get('subjectCustomers'):raise WorkerError('BANK_PROFILE_INVALID','银行服务范围配置无效',503)
    return v
def specifications():
    c=catalog()
    if not c:return {}
    public=profile();grant=list(public['subjectCustomers']);out={}
    for key,op in c['operations'].items():
        out[key]={'adapter':'banking','operation':key,'effect':'read','version':c['version'],'subjects':grant,'tenants':[public['tenantId']],'sourceMode':public.get('sourceMode','mixed'),'provider':'bank-data-service','dataVersion':'bank-data/v1','contractDigest':sha(op),'inputSchema':op['inputSchema'],'outputSchema':{'type':'object','required':['data','meta']}}
    out['bank.recommend.evaluate']={'adapter':'banking','operation':'recommend','effect':'read','version':'1.0.0','subjects':grant,'tenants':[public['tenantId']],'sourceMode':public.get('sourceMode','mixed'),'provider':'bank-data-service','dataVersion':'bank-data/v1','runtimeDigest':public['runtimeDigest'],'inputSchema':{'type':'object','required':['intent'],'properties':{'intent':{'type':'object'},'mode':{'enum':['wealth','loan']}},'additionalProperties':False},'outputSchema':{'type':'object','required':['state','product_indices','evaluations','toolRecords','ontologyBinding']}}
    schema={'type':'object','required':['mode','intent'],'properties':{'mode':{'enum':['wealth','loan','auto','unknown']},'intent':{'type':'object'},'message':{'type':'string','maxLength':16000}},'additionalProperties':False}
    for key,stage in [('bank.recommend.prepare','prepare'),('semantic.shacl.validate','validate'),('strategy.rank','rank'),('recommendation.deliver','deliver')]:
        out[key]={'adapter':'recommendation','operation':stage,'effect':'read','version':'1.0.0','subjects':grant,'tenants':[public['tenantId']],'sourceMode':'mixed','provider':'platform-controlled-tools','dataVersion':'uap.recommendation/1','inputSchema':schema,'outputSchema':{'type':'object'}}
    return out

class BankClient:
    def __init__(self,config,operations,*,transport=None):
        self.config=config;self.operations=operations;self.transport=transport;self.token=None;self.until=0.;self.lock=asyncio.Lock();self.calls=[];self.documents=[];self.authorization=None
    def customer(self,context):
        if context.get('tenantId')!=self.config.get('tenantId'):raise WorkerError('BANK_CUSTOMER_DENIED','当前租户没有银行授权',403)
        if 'businessSubject' in context:
            # This context is sealed by Core, independent of model arguments and UAP login users.
            bound=context['businessSubject'];app=self.config.get('externalApplications',{}).get(context.get('subject'),{})
            if not isinstance(bound,dict) or not isinstance(app,dict):raise WorkerError('BANK_USER_DENIED','银行用户上下文无效',403)
            expiry=instant(app.get('expiresAt'))
            user=bound.get('userId');customer=app.get('userCustomers',{}).get(user) if isinstance(user,str) else None
            if app.get('enabled') is not True or not expiry or expiry<=datetime.now(timezone.utc) or not customer:raise WorkerError('BANK_USER_DENIED','应用或银行用户未授权、已停用或到期',403)
            expected={'protocolVersion':'uap.bank-business-subject/1','tenantId':context['tenantId'],
                      'applicationId':app.get('applicationId'),'applicationSubject':context.get('subject'),
                      'userId':user,'customerId':customer,'grantRevision':app.get('revision'),
                      'expiresAt':app.get('expiresAt'),'identitySource':'MOBILE_BANK_BFF_SESSION'}
            if bound!=expected:raise WorkerError('BANK_USER_BINDING_CHANGED','原运行的银行用户或应用授权发生变化',403)
            return customer
        value=self.config.get('subjectCustomers',{}).get(context.get('subject'))
        if not value:raise WorkerError('BANK_CUSTOMER_DENIED','当前平台身份未绑定银行客户',403)
        return value
    async def _send(self,method,path,body=None,params=None,auth=True):
        headers={'Accept':'application/json'}
        if auth:headers['Authorization']='Bearer '+await self._token()
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(25),follow_redirects=False,trust_env=True,transport=self.transport) as client:
                r=await client.request(method,self.config['baseUrl']+path,headers=headers,json=body,params=params)
        except httpx.TimeoutException:raise WorkerError('BANK_TIMEOUT','银行服务超时；本次未确认成功，请续查原运行',504) from None
        except httpx.HTTPError:raise WorkerError('BANK_UNAVAILABLE','银行数据服务不可用',503) from None
        if len(r.content)>8_000_000:raise WorkerError('BANK_RESPONSE_LIMIT','银行响应超过大小限制',413)
        return r
    async def _token(self,force=False):
        async with self.lock:
            if not force and self.token and self.until>time.monotonic()+30:return self.token
            path=Path(self.config['credentialFile'])
            if path.is_symlink():raise WorkerError('BANK_CREDENTIAL_INVALID','银行凭据文件不能为链接',503)
            c=json.loads(path.read_text(encoding='utf-8-sig'))
            r=await self._send('POST','/auth/token',{'client_id':c['client_id'],'client_secret':c['client_secret'],'purpose':'平台已授权客户理财及贷款事实查询'},auth=False)
            if r.status_code!=200:raise WorkerError('BANK_APP_AUTH_FAILED','银行应用认证未成功；请核对当前应用授权',503)
            d=r.json().get('data',{});self.token=d.get('access_token');ttl=d.get('expires_in')
            if not isinstance(self.token,str) or not isinstance(ttl,int) or ttl<=0:raise WorkerError('BANK_AUTH_RESPONSE_INVALID','银行认证响应无效',502)
            self.until=time.monotonic()+ttl;return self.token
    async def access(self,context):
        customer=self.customer(context);result=await self.call('bank.access.read',{},context,validate_access=False)
        d=result['data'];match=next((x for x in d.get('customers',[]) if x.get('customer_id')==customer),None)
        expires=instant(match.get('authorization_expires_at')) if match else None
        if not match or not expires or expires<=datetime.now(timezone.utc):raise WorkerError('BANK_AUTHORIZATION_EXPIRED','客户未授权或授权已过期；刷新令牌不能恢复客户授权',403)
        revision=d.get('authorization_revision')
        if not revision:raise WorkerError('BANK_AUTHORIZATION_INVALID','银行授权上下文缺少修订',502)
        if self.authorization and self.authorization!=revision:raise WorkerError('BANK_AUTHORIZATION_CHANGED','授权范围已变化，不能合并本次事实',409)
        self.authorization=revision;return result
    async def call(self,key,args,context,validate_access=True):
        if key not in self.operations:raise WorkerError('BANK_OPERATION_DENIED','银行工具未登记',403)
        customer=self.customer(context);op=self.operations[key];values=copy.deepcopy(args)
        if len(self.calls)>=MAX_BANK_CALLS:raise WorkerError('BANK_CALL_BUDGET','本次银行取数达到192次上限',429)
        if values.get('customer_id',customer)!=customer:raise WorkerError('BANK_CUSTOMER_DENIED','请求客户与服务端身份绑定不一致',403)
        if key.split('.')[1] in PUBLIC_ENTITIES:values.pop('customer_id',None)
        if validate_access:await self.access(context)
        properties=op['inputSchema'].get('properties',{})
        entity=key.split('.')[1]
        if 'customer_id' in properties and entity not in PUBLIC_ENTITIES:values['customer_id']=customer
        from .schemas import validate_value
        validate_value(op['inputSchema'],values,'银行工具输入')
        path=op['path'];method=op['method']
        if '{id}' in path:
            if path.startswith('/customers/') and values['id']!=customer:raise WorkerError('BANK_CUSTOMER_DENIED','不能读取其他客户',403)
            path=path.replace('{id}',quote(str(values.pop('id')),safe=''))
        for tries in range(2):
            r=await self._send(method,path,body=values if method=='POST' else None,params=values if method=='GET' else None)
            if r.status_code==401 and tries==0:
                self.until=0;await self._token(force=True);continue
            break
        if r.status_code!=200:
            codes={400:'BANK_INPUT_INVALID',401:'BANK_AUTH_FAILED',403:'BANK_SCOPE_DENIED',404:'BANK_NOT_FOUND',409:'BANK_REVISION_CONFLICT',422:'BANK_INPUT_INVALID',429:'BANK_RATE_LIMIT',503:'BANK_UNAVAILABLE'}
            try:sourceCode=r.json().get('error',{}).get('code')
            except (ValueError,AttributeError):sourceCode=None
            if sourceCode=='SNAPSHOT_PAGE_REQUIRED' and key=='bank.snapshot.read':
                self.calls.append({'toolId':key,'httpMethod':method,'path':path,'httpStatus':409,'sourceCode':sourceCode,'responseSha256':hashlib.sha256(r.content).hexdigest()})
                raise WorkerError('BANK_SNAPSHOT_PAGE_REQUIRED','银行快照超过单域上限，需固定版本分页读取',409)
            raise WorkerError(codes.get(r.status_code,'BANK_SOURCE_FAILED'),'银行只读请求未成功，HTTP '+str(r.status_code),r.status_code if r.status_code in codes else 502)
        if key=='bank.product_document.content':
            raw=r.content;actual=hashlib.sha256(raw).hexdigest();expected=r.headers.get('x-content-sha256')
            if expected!=actual:raise WorkerError('BANK_DOCUMENT_HASH_MISMATCH','银行文件正文摘要不一致',502)
            value={'data':{'sha256':actual,'bytes':len(raw),'contentBase64':base64.b64encode(raw).decode(),'contentType':r.headers.get('content-type'),'documentOrigin':r.headers.get('x-document-origin')},'meta':{'schema_version':'uap.bank-document/1','authorization_revision':self.authorization}}
            self.calls.append({'toolId':key,'operation':op['operation'],'httpMethod':method,'path':path,'httpStatus':200,'requestDigest':sha(values),'responseSha256':actual,'responseBytes':len(raw),'authorizationRevision':self.authorization})
            self.documents.append({'toolId':key,'sha256':actual,'envelope':value});return value
        value=r.json()
        if not isinstance(value,dict) or 'data' not in value or not isinstance(value.get('meta'),dict):raise WorkerError('BANK_RESPONSE_INVALID','银行响应未保留data/meta',502)
        revision=value['meta'].get('authorization_revision')
        if self.authorization and revision and revision!=self.authorization:raise WorkerError('BANK_AUTHORIZATION_CHANGED','银行响应的授权修订变化',409)
        def scan(v):
            if isinstance(v,list):
                for x in v:scan(x)
            elif isinstance(v,dict):
                cid=v.get('customer_id')
                if cid is not None and not isinstance(cid,str):raise WorkerError('BANK_RESPONSE_INVALID','银行事实中的客户编号类型无效',502)
                if cid is not None and cid!=customer:raise WorkerError('BANK_RESPONSE_CUSTOMER_MISMATCH','银行响应包含非当前客户范围',502)
                for k,x in v.items():
                    if k not in {'scope_fields','customers'} and isinstance(x,(dict,list)):scan(x)
        if key not in {'bank.access.read','bank.schema.read','bank.dictionary.read','bank.capabilities.read'}:scan(value['data'])
        h=sha(value);self.calls.append({'toolId':key,'operation':op['operation'],'httpMethod':method,'path':path,'httpStatus':200,'requestDigest':sha(values),'responseSha256':h,'responseBytes':len(r.content),'requestId':value['meta'].get('request_id'),'authorizationRevision':revision or self.authorization,'meta':value['meta']});self.documents.append({'toolId':key,'sha256':h,'envelope':value})
        return value

    async def snapshot(self,kinds,context):
        """Use the bank snapshot, or explicit same-revision pages after its size signal."""
        try:return await self.call('bank.snapshot.read',{'customer_id':self.customer(context),'entity_types':kinds},context,validate_access=False)
        except WorkerError as e:
            if e.code!='BANK_SNAPSHOT_PAGE_REQUIRED':raise
        entities={};coverage={};revision=None;page_count=0
        for entity in kinds:
            rows=[];seen_ids=set();seen_cursors=set();cursor=None
            while True:
                if page_count>=64:raise WorkerError('BANK_PAGE_BUDGET','一致事实分页达到64页上限',429)
                params={'limit':200}
                if cursor:params['cursor']=cursor
                if revision is not None:params['expected_revision']=revision
                response=await self.call('bank.'+entity+'.list',params,context,validate_access=False);page_count+=1
                page=response['meta'].get('page',{});current=page.get('revision')
                if not isinstance(current,int) or isinstance(current,bool) or revision is not None and current!=revision:raise WorkerError('BANK_REVISION_CONFLICT','分页事实版本不一致',409)
                revision=current;coverage[entity]=response['meta'].get('domain_coverage',{})
                if not isinstance(response['data'],list):raise WorkerError('BANK_RESPONSE_INVALID','分页事实缺少列表',502)
                for row in response['data']:
                    ident=row.get('data',{}).get('id')
                    if not isinstance(ident,str) or ident in seen_ids:raise WorkerError('BANK_PAGE_INCONSISTENT','分页事实编号缺失或重复',502)
                    seen_ids.add(ident);rows.append(row)
                cursor=page.get('next_cursor')
                if not cursor:break
                if not isinstance(cursor,str) or cursor in seen_cursors:raise WorkerError('BANK_PAGE_INCONSISTENT','分页游标重复或无效',502)
                seen_cursors.add(cursor)
            entities[entity]=rows
        # Verify that the source has not changed after the last domain was read.
        await self.call('bank.product.list',{'limit':1,'expected_revision':revision},context,validate_access=False)
        return {'data':{'customer_id':self.customer(context),'revision':revision,'entities':entities,'domain_coverage':coverage,'complete':all(v.get('complete') is True for v in coverage.values()),'authorization_revision':self.authorization,'snapshotMode':'VERSION_PINNED_PAGES','pageCount':page_count},'meta':{'schema_version':'uap.bank-paged-snapshot/1','authorization_revision':self.authorization}}

def client():return BankClient(profile(),catalog()['operations'])
async def execute(config,args,context):
    c=client()
    if config.get('operation')=='recommend':
        from .bank_recommendation import recommend
        return await recommend(c,args,context)
    return await c.call(config['operation'],args,context)
