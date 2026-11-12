"""Isolated gateway contracts. No test result claims a vendor or DSH execution."""
import base64, hashlib, hmac, json, time
import httpx, pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from uap_worker import collaboration_gateway as gateway
from uap_worker.common import WorkerError

def signed(**changes):
 value={'taskId':'task-a','runId':'run-a','activationId':'activation-a','tenantId':'tenant-a','expires':time.time()+60};value.update(changes)
 payload=base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip('=')
 return payload+'.'+hmac.new(b'TEST_ONLY_GATEWAY',payload.encode(),hashlib.sha256).hexdigest()

@pytest.fixture
def app(monkeypatch,tmp_path):
 monkeypatch.setenv('UAP_DSH_GATEWAY_SECRET','TEST_ONLY_GATEWAY');monkeypatch.setenv('UAP_WORKER_DATA',str(tmp_path))
 app=FastAPI();gateway.install(app)
 @app.exception_handler(WorkerError)
 async def error(_,exc):return JSONResponse({'code':exc.code},status_code=exc.status)
 return app

def test_grants_reject_tamper_expiry_and_authority_override(app):
 with TestClient(app) as client:
  for token in [signed(expires=1),signed()+'a',signed(tenantId='other')[:-1]+'x','']:
   assert client.post('/collaboration/llm/v1/chat/completions',headers={'Authorization':'Bearer '+token},json={'model':'uap-managed','messages':[]}).status_code==401

def test_atomic_budget_is_bound_to_original_run(monkeypatch,tmp_path):
 monkeypatch.setenv('UAP_WORKER_DATA',str(tmp_path))
 for _ in range(60):gateway.reserve({'runId':'a'})
 with pytest.raises(WorkerError):gateway.reserve({'runId':'a'})
 gateway.reserve({'runId':'b'})

def test_project_capability_rejects_missing_grant(app):
 with TestClient(app) as client:
  assert client.post('/collaboration/capabilities',json={}).status_code==401
  assert client.post('/collaboration/capabilities/search',json={'query':'design'}).status_code==401

@pytest.mark.parametrize('stream',[False,True])
def test_tools_usage_and_fixed_vendor_route_roundtrip(app,monkeypatch,stream):
 observed=[];events=[]
 async def core(path,body):events.append((path,body));return {}
 monkeypatch.setattr(gateway,'core',core)
 monkeypatch.setattr(gateway.models,'_pin',lambda _: {'policy':{'modelRef':{'id':'managed-deepseek','version':'1'}}})
 monkeypatch.setattr(gateway.models,'configuration',lambda: {'baseUrl':'https://api.deepseek.com','model':'deepseek-flash','thinkingMode':'disabled','maxOutputTokens':512,'routeId':'managed-deepseek'})
 monkeypatch.setattr(gateway.models,'secret',lambda: 'TEST_ONLY_VENDOR_KEY')
 class Catalog:
  def get_asset(self,kind,ident,version):
   if kind=='model':return {'config':{'networkProfileRef':{'id':'direct','version':'1'}}}
   return {'id':'direct','version':'1','digest':'a'*64,'status':'AVAILABLE','config':{'externalOrigins':['https://api.deepseek.com'],'internalOrigins':[],'routePolicy':'explicit-direct-allowlist','directAuthorizationRef':'TEST_ONLY_AUTHORITY'}}
 monkeypatch.setattr(gateway.models,'_store',lambda _:Catalog())
 def upstream(request):
  observed.append((str(request.url),json.loads(request.content),request.headers.get('authorization')))
  data={'choices':[{'message':{'tool_calls':[{'id':'call-a','function':{'name':'read_input','arguments':'{}'}}]},'delta':{'tool_calls':[{'id':'call-a','function':{'name':'read_input','arguments':'{}'}}]},'finish_reason':'tool_calls'}],'usage':{'total_tokens':30}}
  raw=('data: '+json.dumps(data)+'\n\ndata: [DONE]\n\n').encode() if stream else json.dumps(data).encode()
  return httpx.Response(200,content=raw)
 original=httpx.AsyncClient
 monkeypatch.setattr(gateway.httpx,'AsyncClient',lambda **kw:original(transport=httpx.MockTransport(upstream),**kw))
 with TestClient(app) as client:
  result=client.post('/collaboration/llm/v1/chat/completions',headers={'Authorization':'Bearer '+signed()},json={'model':'uap-managed','messages':[{'role':'user','content':'TEST_ONLY'}],'stream':stream,'max_tokens':9999,'tools':[{'type':'function','function':{'name':'read_input','parameters':{'type':'object'}}}]})
 assert result.status_code==200
 assert observed[0][0]=='https://api.deepseek.com/chat/completions'
 assert observed[0][1]['model']=='deepseek-flash' and observed[0][1]['max_tokens']==512
 assert events[-1][1]['data']['usage']['total_tokens']==30
 assert events[-1][1]['data']['toolCalls'][0]['id']=='call-a'
 assert events[-1][1]['data']['network']['routeMode']=='DIRECT_EXTERNAL_AUTHORIZED'
 assert 'TEST_ONLY_VENDOR_KEY' not in result.text
