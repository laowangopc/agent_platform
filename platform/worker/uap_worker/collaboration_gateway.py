"""Assignment-bound DSH inference; vendor credentials never leave the platform vault."""
from __future__ import annotations
import asyncio, base64, hashlib, hmac, json, os, time, uuid
from pathlib import Path
import httpx
from fastapi import Request
from fastapi.responses import JSONResponse, StreamingResponse
from .common import WorkerError
from . import state_db
from . import workbench_models as models

def decode_grant(token):
 try:
  payload,signature=token.split('.')
  secret=os.environ['UAP_DSH_GATEWAY_SECRET'].encode()
  expected=hmac.new(secret,payload.encode(),hashlib.sha256).hexdigest()
  if not hmac.compare_digest(signature,expected):raise ValueError()
  value=json.loads(base64.urlsafe_b64decode(payload+'='*(-len(payload)%4)))
  if set(value)!={'taskId','runId','activationId','tenantId','expires'} or value['expires']<time.time():raise ValueError()
  return value
 except Exception:raise WorkerError('GATEWAY_UNAUTHENTICATED','A valid unexpired assignment grant is required',401) from None

async def core(path,body):
 async with httpx.AsyncClient(trust_env=False,timeout=10) as client:
  r=await client.post(os.environ['UAP_CORE_BASE_URL'].rstrip('/')+'/api/internal/collaboration/'+path,json=body,headers={'X-UAP-Service-Token':os.environ['UAP_SERVICE_TOKEN']})
  if r.status_code!=200:raise WorkerError('ASSIGNMENT_INACTIVE','Current project authorization or activation is unavailable',409)
  return r.json()

STORE=state_db.Store('collaboration-budget','collaboration-budget.sqlite3',
 ['CREATE TABLE IF NOT EXISTS calls (run_id TEXT PRIMARY KEY, calls INTEGER NOT NULL)'],
 ['CREATE TABLE IF NOT EXISTS calls (run_id TEXT PRIMARY KEY, calls INTEGER NOT NULL)'],['calls'],
 sqlite_path=lambda:Path(os.environ['UAP_WORKER_DATA'])/'collaboration-budget.sqlite3')

def reserve(grant):
 with state_db.transaction(STORE,lock=grant['runId']) as db:
  db.execute('INSERT INTO calls (run_id,calls) VALUES (?,0) ON CONFLICT DO NOTHING',(grant['runId'],))
  if db.execute('UPDATE calls SET calls=calls+1 WHERE run_id=? AND calls<60',(grant['runId'],)).rowcount!=1:raise WorkerError('MODEL_BUDGET_EXCEEDED','This activation reached its fixed 60-call limit',429)

def install(app):
 @app.post('/collaboration/capabilities')
 async def capability_binding(request:Request):
  header=request.headers.get('authorization','');grant=decode_grant(header[7:] if header.startswith('Bearer ') else '')
  context={k:grant[k] for k in ('runId','activationId')};await core('tasks/'+grant['taskId']+'/inspect',context)
  from .workbench import get_tenant_store
  from integration_mvp.reusable_assets import AssetRegistry
  from integration_mvp.store import _digest
  catalog=get_tenant_store(grant['tenantId']);key='collaboration-capabilities:'+grant['runId']
  existing=catalog.protocol_get('workspace_policy',key,grant['tenantId'])
  if existing:return existing
  registry=AssetRegistry(catalog);assets=[]
  for kind,ident in [('skill','design-ia'),('design-system','uap-enterprise-slate')]:
   try:assets.append(registry.resolve(kind,{'id':ident,'version':'1'}))
   except Exception as error:
    if getattr(error,'code',None) not in {'ASSET_NOT_FOUND','ASSET_NOT_AVAILABLE'}:raise
  manifest={'schemaVersion':'uap-project-capabilities/v1','runId':grant['runId'],'taskId':grant['taskId'],'activationId':grant['activationId'],
    'assets':assets,'toolPermissions':['design.knowledge.search'],'installedPolicy':'uap-project-readonly-design-v1','noAdditionalAuthority':True}
  manifest['sha256']=_digest(manifest);catalog.protocol_put('workspace_policy',key,grant['tenantId'],manifest)
  await core('tasks/'+grant['taskId']+'/events',{**context,'eventId':str(uuid.uuid4()),'type':'capabilities.bound','at':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),'data':manifest})
  return manifest

 @app.post('/collaboration/capabilities/search')
 async def capability_search(request:Request):
  header=request.headers.get('authorization','');grant=decode_grant(header[7:] if header.startswith('Bearer ') else '')
  context={k:grant[k] for k in ('runId','activationId')};await core('tasks/'+grant['taskId']+'/inspect',context)
  from .workbench import get_tenant_store
  from integration_mvp.harness_runtime import search_frozen_knowledge,KNOWLEDGE_TOOL
  from integration_mvp.reusable_assets import validate_schema
  payload=await request.json();validate_schema(payload,KNOWLEDGE_TOOL['inputSchema'])
  catalog=get_tenant_store(grant['tenantId']);manifest=catalog.protocol_get('workspace_policy','collaboration-capabilities:'+grant['runId'],grant['tenantId'])
  if not manifest:raise WorkerError('CAPABILITY_NOT_BOUND','Bind project capability before execution',409)
  for asset in manifest['assets']:
   if catalog.get_asset(asset['kind'],asset['id'],asset['version'])['status']!='AVAILABLE':raise WorkerError('CAPABILITY_REVOKED','Bound capability disabled for new calls',403)
  result=search_frozen_knowledge(manifest,payload['query'])
  await core('tasks/'+grant['taskId']+'/events',{**context,'eventId':str(uuid.uuid4()),'type':'capability.tool.completed','at':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),'data':{'tool':'design.knowledge.search','result':result}})
  return result

 @app.post('/collaboration/llm/v1/chat/completions')
 async def chat(request:Request):
  header=request.headers.get('authorization','')
  grant=decode_grant(header[7:] if header.startswith('Bearer ') else '')
  raw=await request.body()
  if len(raw)>2000000:raise WorkerError('REQUEST_TOO_LARGE','Model context exceeds gateway limit',413)
  try:body=json.loads(raw)
  except ValueError:raise WorkerError('INVALID_REQUEST','Expected a JSON request',422) from None
  if not isinstance(body,dict):raise WorkerError('INVALID_REQUEST','Expected a JSON object',422)
  if set(body)-{'model','messages','tools','tool_choice','parallel_tool_calls','stream','stream_options','temperature','max_tokens','max_completion_tokens','response_format','reasoning_effort'}:raise WorkerError('GATEWAY_PARAMETER_DENIED','Model gateway rejects unsupported overrides',422)
  if body.get('model')!='uap-managed' or not isinstance(body.get('messages'),list):raise WorkerError('MODEL_BINDING_REQUIRED','Only the platform-bound model is available',422)
  context={k:grant[k] for k in ('runId','activationId')}
  await core('tasks/'+grant['taskId']+'/inspect',context)
  reserve(grant)
  # Pin once per run, then verify fixed asset digest and credentials on every call.
  selected=models._pin({'tenantId':grant['tenantId'],'runId':grant['runId']})
  binding=models._binding.set(selected)
  try:
   cfg=models.configuration();key=models.secret()
   from integration_mvp.network import freeze_profile, resolve_route
   catalog=models._store(grant['tenantId'])
   asset=catalog.get_asset('model',selected['policy']['modelRef']['id'],selected['policy']['modelRef']['version'])
   network={};freeze_profile(catalog,network,asset['config'])
   route=resolve_route(catalog,network,asset['config'],cfg['baseUrl'])
  finally:models._binding.reset(binding)
  if cfg['baseUrl'].rstrip('/') not in {'https://api.deepseek.com','https://api.deepseek.com/v1'}:raise WorkerError('MODEL_EGRESS_DENIED','Collaboration currently permits the configured DeepSeek route only',403)
  requested=body.pop('max_completion_tokens',body.pop('max_tokens',cfg['maxOutputTokens']))
  if isinstance(requested,bool) or not isinstance(requested,int) or requested<1:raise WorkerError('INVALID_TOKEN_LIMIT','Invalid model output limit',422)
  body['model']=cfg['model'];body['max_tokens']=min(requested,cfg['maxOutputTokens']);body['thinking']={'type':cfg['thinkingMode'] if cfg['thinkingMode']!='default' else 'disabled'}
  streaming=body.get('stream',False)
  if streaming:body['stream_options']={'include_usage':True}
  client=httpx.AsyncClient(timeout=httpx.Timeout(180,connect=15),**route.client_options())
  upstream=None;event_id=str(uuid.uuid4());started=time.time()
  async def record(status,usage=None,tool_calls=None):
   await core('tasks/'+grant['taskId']+'/events',{**context,'eventId':event_id,'type':'model.completed' if status=='SUCCEEDED' else 'model.failed','at':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),'data':{'modelRef':selected['policy']['modelRef'],'routeId':cfg['routeId'],'network':route.public,'status':status,'usage':usage or {},'toolCalls':tool_calls or [],'durationMs':round((time.time()-started)*1000)}})
  try:
   upstream=await client.send(client.build_request('POST',cfg['baseUrl'].rstrip('/')+'/chat/completions',json=body,headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'}),stream=True)
   if upstream.status_code!=200:
    await upstream.aclose();await client.aclose();await record('FAILED')
    raise WorkerError('MODEL_UPSTREAM_ERROR','Configured model returned HTTP '+str(upstream.status_code),502)
   if not streaming:
    raw=await upstream.aread();result=json.loads(raw);await upstream.aclose();await client.aclose()
    calls=[{'id':c.get('id'),'name':c.get('function',{}).get('name')} for choice in result.get('choices',[]) for c in choice.get('message',{}).get('tool_calls',[])]
    await record('SUCCEEDED',result.get('usage'),calls);return JSONResponse(result)
   async def relay():
    usage={};calls=[];last_check=time.monotonic();done=False
    try:
     async for line in upstream.aiter_lines():
      if await request.is_disconnected():raise asyncio.CancelledError()
      if time.monotonic()-last_check>2:await core('tasks/'+grant['taskId']+'/inspect',context);last_check=time.monotonic()
      if line.startswith('data: '):
       if line[6:]=='[DONE]':done=True
       else:
        chunk=json.loads(line[6:]);usage=chunk.get('usage') or usage
        for choice in chunk.get('choices',[]):
         for call in choice.get('delta',{}).get('tool_calls',[]):
          if call.get('function',{}).get('name'):calls.append({'id':call.get('id'),'name':call['function']['name']})
      if done:
       await record('SUCCEEDED',usage,calls)
       yield (line+'\n\n').encode()
       return
      yield (line+'\n').encode()
     await record('SUCCEEDED' if done else 'FAILED',usage,calls)
    finally:await upstream.aclose();await client.aclose()
   return StreamingResponse(relay(),media_type='text/event-stream',headers={'Cache-Control':'no-cache'})
  except BaseException:
   if upstream is not None:await upstream.aclose()
   await client.aclose();raise
