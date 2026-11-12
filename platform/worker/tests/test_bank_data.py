import json
import httpx
import pytest
from uap_worker.bank_data import BankClient
from uap_worker.common import WorkerError

CONTEXT={'tenantId':'t','subject':'s'}
def test_revision_digest_is_retained_but_authorization_secrets_still_redact():
 from uap_worker.common import redact
 result=redact({'authorization_revision':'a'*64,'authorizationRevision':'b'*64,'Authorization':'Bearer REAL_SECRET','authorization_revision_bad':'a'*64,'client_secret':'REAL_SECRET'})
 assert result['authorization_revision']=='a'*64 and result['authorizationRevision']=='b'*64
 assert result['Authorization']==result['client_secret']==result['authorization_revision_bad']=='[REDACTED]'
 assert redact({'authorizationRevision':'Bearer X'})['authorizationRevision']=='[REDACTED]'
def client(tmp_path,handler):
 p=tmp_path/'credential.json';p.write_text(json.dumps({'client_id':'test-app','client_secret':'TEST_ONLY_NOT_A_REAL_SECRET'}))
 operations={'bank.access.read':{'path':'/access-context','method':'GET','operation':'access_context','inputSchema':{'type':'object','properties':{},'additionalProperties':False}},'bank.product.list':{'path':'/products','method':'GET','operation':'list_product','inputSchema':{'type':'object','properties':{'customer_id':{'type':'string'}}}},'bank.customer.get':{'path':'/customers/{id}','method':'GET','operation':'get_customer','inputSchema':{'type':'object','required':['id'],'properties':{'id':{'type':'string'}}}}}
 return BankClient({'tenantId':'t','subjectCustomers':{'s':'C1'},'baseUrl':'https://bank.example.invalid','credentialFile':str(p)},operations,transport=httpx.MockTransport(handler))
def envelope(data,**meta):return {'data':data,'meta':{'schema_version':'bank-data/v1','request_id':'TEST_ONLY','authorization_revision':'auth1',**meta}}
def access():return envelope({'authorization_revision':'auth1','customers':[{'customer_id':'C1','authorization_expires_at':'2099-01-01T00:00:00Z'}]})
@pytest.mark.asyncio
async def test_explicit_401_refreshes_once_and_never_exposes_credentials(tmp_path):
 counts={'auth':0,'read':0}
 def handler(r):
  if r.url.path=='/auth/token':counts['auth']+=1;return httpx.Response(200,json={'data':{'access_token':'TEST_ONLY_TOKEN_'+str(counts['auth']),'expires_in':3600}})
  if r.url.path=='/access-context':return httpx.Response(200,json=access())
  counts['read']+=1
  if counts['read']==1:return httpx.Response(401,json={'error':'expired'})
  return httpx.Response(200,json=envelope([]))
 c=client(tmp_path,handler);v=await c.call('bank.product.list',{},CONTEXT);assert v['data']==[];assert counts=={'auth':2,'read':2};assert 'TEST_ONLY_TOKEN' not in json.dumps(c.calls);assert 'client_secret' not in json.dumps(c.calls)
@pytest.mark.asyncio
async def test_403_and_revision_conflict_are_not_token_retry_loops(tmp_path):
 calls=[]
 def handler(r):
  calls.append(r.url.path)
  if r.url.path=='/auth/token':return httpx.Response(200,json={'data':{'access_token':'TEST_ONLY','expires_in':3600}})
  if r.url.path=='/access-context':return httpx.Response(200,json=access())
  return httpx.Response(403,json={'error':'denied'})
 c=client(tmp_path,handler)
 with pytest.raises(WorkerError) as e:await c.call('bank.product.list',{},CONTEXT)
 assert e.value.code=='BANK_SCOPE_DENIED';assert calls.count('/products')==1 and calls.count('/auth/token')==1
@pytest.mark.asyncio
async def test_customer_scope_is_bound_before_any_network_call(tmp_path):
 calls=[];c=client(tmp_path,lambda r:calls.append(r))
 for key,args in [('bank.product.list',{'customer_id':'C2'}),('bank.customer.get',{'id':'C2'})]:
  with pytest.raises(WorkerError):await c.call(key,args,CONTEXT,validate_access=False)
 assert calls==[]
@pytest.mark.asyncio
async def test_expired_authorization_cannot_be_restored_by_token_refresh(tmp_path):
 def handler(r):
  if r.url.path=='/auth/token':return httpx.Response(200,json={'data':{'access_token':'TEST_ONLY','expires_in':3600}})
  v=access();v['data']['customers'][0]['authorization_expires_at']='2020-01-01T00:00:00Z';return httpx.Response(200,json=v)
 c=client(tmp_path,handler)
 with pytest.raises(WorkerError) as e:await c.call('bank.product.list',{},CONTEXT)
 assert e.value.code=='BANK_AUTHORIZATION_EXPIRED'
@pytest.mark.asyncio
async def test_foreign_customer_in_response_never_reaches_a_skill(tmp_path):
 def handler(r):
  if r.url.path=='/auth/token':return httpx.Response(200,json={'data':{'access_token':'TEST_ONLY','expires_in':3600}})
  if r.url.path=='/access-context':return httpx.Response(200,json=access())
  return httpx.Response(200,json=envelope([{'data':{'customer_id':'C2'},'meta':{}}]))
 c=client(tmp_path,handler)
 with pytest.raises(WorkerError) as e:await c.call('bank.product.list',{},CONTEXT)
 assert e.value.code=='BANK_RESPONSE_CUSTOMER_MISMATCH'
@pytest.mark.asyncio
async def test_schema_field_definitions_are_metadata_and_cannot_crash_customer_validation(tmp_path):
 def handler(r):
  if r.url.path=='/auth/token':return httpx.Response(200,json={'data':{'access_token':'TEST_ONLY','expires_in':3600}})
  if r.url.path=='/access-context':return httpx.Response(200,json=access())
  return httpx.Response(200,json=envelope({'properties':{'customer_id':{'type':'string'}}}))
 c=client(tmp_path,handler);c.operations['bank.schema.read']={'path':'/schema','method':'GET','operation':'schema','inputSchema':{'type':'object'}};v=await c.call('bank.schema.read',{},CONTEXT);assert v['data']['properties']['customer_id']['type']=='string'

@pytest.mark.asyncio
async def test_public_product_catalog_does_not_disappear_behind_customer_filter(tmp_path):
 def handler(r):
  if r.url.path=='/auth/token':return httpx.Response(200,json={'data':{'access_token':'TEST_ONLY','expires_in':3600}})
  if r.url.path=='/access-context':return httpx.Response(200,json=access())
  records=[] if 'customer_id' in r.url.params else [{'data':{'id':'P1'},'meta':{'customer_id':None}}]
  return httpx.Response(200,json=envelope(records))
 v=await client(tmp_path,handler).call('bank.product.list',{},CONTEXT)
 assert [x['data']['id'] for x in v['data']]==['P1']

@pytest.mark.asyncio
async def test_private_account_list_is_filtered_to_bound_customer(tmp_path):
 def handler(r):
  if r.url.path=='/auth/token':return httpx.Response(200,json={'data':{'access_token':'TEST_ONLY','expires_in':3600}})
  if r.url.path=='/access-context':return httpx.Response(200,json=access())
  assert r.url.params['customer_id']=='C1'
  return httpx.Response(200,json=envelope([{'data':{'id':'A1','customer_id':'C1'},'meta':{}}]))
 c=client(tmp_path,handler);c.operations['bank.account.list']={**c.operations['bank.product.list'],'path':'/accounts','operation':'list_account'}
 assert (await c.call('bank.account.list',{},CONTEXT))['data'][0]['data']['customer_id']=='C1'

@pytest.mark.asyncio
async def test_batch_query_does_not_receive_unsupported_customer_field(tmp_path):
 def handler(r):
  if r.url.path=='/auth/token':return httpx.Response(200,json={'data':{'access_token':'TEST_ONLY','expires_in':3600}})
  if r.url.path=='/access-context':return httpx.Response(200,json=access())
  assert json.loads(r.content)=={'entity_type':'product','ids':['P1']}
  return httpx.Response(200,json=envelope([{'data':{'id':'P1'},'meta':{'customer_id':None}}]))
 c=client(tmp_path,handler);c.operations['bank.entities.batch']={'path':'/query','method':'POST','operation':'query','inputSchema':{'type':'object','required':['entity_type','ids'],'additionalProperties':False,'properties':{'entity_type':{'type':'string'},'ids':{'type':'array','items':{'type':'string'}}}}}
 assert (await c.call('bank.entities.batch',{'entity_type':'product','ids':['P1']},CONTEXT))['data'][0]['data']['id']=='P1'

def paged_client(tmp_path,handler):
 c=client(tmp_path,handler)
 schema={'type':'object','properties':{'limit':{'type':'integer'},'cursor':{'type':'string'},'expected_revision':{'type':'integer'}},'additionalProperties':False}
 c.operations['bank.product.list']['inputSchema']=schema
 c.operations['bank.snapshot.read']={'path':'/snapshot','method':'POST','operation':'snapshot','inputSchema':{'type':'object'}}
 return c

def page_response(rows,cursor=None,revision=7):return httpx.Response(200,json=envelope([{'data':{'id':x},'meta':{}} for x in rows],page={'revision':revision,'next_cursor':cursor},domain_coverage={'complete':True}))

@pytest.mark.asyncio
async def test_oversized_snapshot_reads_all_pages_at_one_revision_and_rechecks_end(tmp_path):
 reads=[]
 def handler(r):
  if r.url.path=='/auth/token':return httpx.Response(200,json={'data':{'access_token':'TEST_ONLY','expires_in':3600}})
  if r.url.path=='/snapshot':return httpx.Response(409,json={'error':{'code':'SNAPSHOT_PAGE_REQUIRED'}})
  reads.append(dict(r.url.params))
  if r.url.params.get('cursor'):assert r.url.params['expected_revision']=='7';return page_response(['P2'])
  if r.url.params.get('limit')=='1':assert r.url.params['expected_revision']=='7';return page_response(['P1'],'cursor1')
  return page_response(['P1'],'cursor1')
 c=paged_client(tmp_path,handler);v=await c.snapshot(['product'],CONTEXT)
 assert [x['data']['id'] for x in v['data']['entities']['product']]==['P1','P2'] and len(reads)==3
 assert v['data']['snapshotMode']=='VERSION_PINNED_PAGES' and any(x['httpStatus']==409 for x in c.calls)

@pytest.mark.asyncio
async def test_paged_snapshot_never_accepts_a_changed_revision(tmp_path):
 def handler(r):
  if r.url.path=='/auth/token':return httpx.Response(200,json={'data':{'access_token':'TEST_ONLY','expires_in':3600}})
  if r.url.path=='/snapshot':return httpx.Response(409,json={'error':{'code':'SNAPSHOT_PAGE_REQUIRED'}})
  return page_response(['P2'],revision=8) if r.url.params.get('cursor') else page_response(['P1'],'cursor1')
 with pytest.raises(WorkerError) as e:await paged_client(tmp_path,handler).snapshot(['product'],CONTEXT)
 assert e.value.code=='BANK_REVISION_CONFLICT'

@pytest.mark.asyncio
async def test_paged_snapshot_detects_repeated_cursor_before_unbounded_calls(tmp_path):
 calls=[]
 def handler(r):
  if r.url.path=='/auth/token':return httpx.Response(200,json={'data':{'access_token':'TEST_ONLY','expires_in':3600}})
  if r.url.path=='/snapshot':return httpx.Response(409,json={'error':{'code':'SNAPSHOT_PAGE_REQUIRED'}})
  calls.append(r.url);return page_response(['P'+str(len(calls))],'same-cursor')
 with pytest.raises(WorkerError) as e:await paged_client(tmp_path,handler).snapshot(['product'],CONTEXT)
 assert e.value.code=='BANK_PAGE_INCONSISTENT' and len(calls)==2

@pytest.mark.asyncio
async def test_document_content_checks_actual_bytes_against_bank_hash(tmp_path):
 import hashlib,base64
 raw=b'actual TEST_ONLY document'
 def handler(r):
  if r.url.path=='/auth/token':return httpx.Response(200,json={'data':{'access_token':'TEST_ONLY','expires_in':3600}})
  if r.url.path=='/access-context':return httpx.Response(200,json=access())
  return httpx.Response(200,content=raw,headers={'x-content-sha256':hashlib.sha256(raw).hexdigest(),'content-type':'application/pdf','x-document-origin':'TEST_ONLY_BANK_RECORDS'})
 c=client(tmp_path,handler);c.operations['bank.product_document.content']={'path':'/product-documents/{id}/content','method':'GET','operation':'content','inputSchema':{'type':'object','required':['id'],'properties':{'id':{'type':'string'}}}}
 value=await c.call('bank.product_document.content',{'id':'doc1'},CONTEXT)
 assert base64.b64decode(value['data']['contentBase64'])==raw and value['data']['bytes']==len(raw)

@pytest.mark.asyncio
async def test_document_hash_mismatch_is_not_a_successful_evidence_read(tmp_path):
 def handler(r):
  if r.url.path=='/auth/token':return httpx.Response(200,json={'data':{'access_token':'TEST_ONLY','expires_in':3600}})
  if r.url.path=='/access-context':return httpx.Response(200,json=access())
  return httpx.Response(200,content=b'different',headers={'x-content-sha256':'0'*64})
 c=client(tmp_path,handler);c.operations['bank.product_document.content']={'path':'/product-documents/{id}/content','method':'GET','operation':'content','inputSchema':{'type':'object'}}
 with pytest.raises(WorkerError) as e:await c.call('bank.product_document.content',{'id':'doc1'},CONTEXT)
 assert e.value.code=='BANK_DOCUMENT_HASH_MISMATCH'
