"""Isolated faults with durable response evidence. Explicit TEST_ONLY, no provider calls."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import httpx
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from integration_mvp.app import create_app
from integration_mvp.store import MVPError
from legacy.product_studio_bootstrap import install_product_assets

# Durable evidence on the original Windows workstation; elsewhere a temporary directory (never a relative 'D:' folder).
WORK=Path(os.environ.get('UAP_FAILURE_EVIDENCE_DIR') or ('D:/CodexRuntime/yitong-universal-agent-platform/product-studio-integration/isolated-failures'
    if os.name == 'nt' else tempfile.mkdtemp(prefix='uap-failure-evidence-')))
ADMIN='TEST_ONLY_admin_'+('a'*40)
TOKEN='TEST_ONLY_product_'+('b'*40)

@pytest.mark.parametrize('scenario,expected',[
    ('model-unreachable','FAILED'),('model-timeout','UNKNOWN'),('truncated','FAILED'),
    ('file-registration','FAILED'),('rejected-tool-partial','PARTIAL')])
def test_faults_are_not_success_and_keep_distinct_api_samples(tmp_path,scenario,expected,monkeypatch):
    app=create_app(tmp_path/'data',ADMIN);store=app.state.store
    store.put_credential('m',{'purpose':'model','allowedTarget':'https://api.deepseek.com','expiryKnown':False},'TEST_ONLY_model_key_not_real')
    store.put_asset('model','generic-model',{'baseUrl':'https://api.deepseek.com','model':'TEST_ONLY_synthetic_provider',
        'credentialRef':{'id':'m','version':'1'}});store.set_asset_status('model','generic-model','1','AVAILABLE')
    install_product_assets(store,{'productStudio':{'egressMode':'direct-authorized','directAuthorizationRef':'TEST_ONLY_network_fault_fixture'}})
    cred=store.put_credential('caller-key',{'purpose':'platform','allowedTarget':'http://testserver'},TOKEN)
    store.put_asset('caller','TEST_ONLY_product',{'credentialRef':{'id':cred['id'],'version':cred['version']},
        'agents':['product-requirements-agent'],'capabilities':['agent:chat','agent:chat/report'],'waitSeconds':0})
    store.set_asset_status('caller','TEST_ONLY_product','1','AVAILABLE')
    calls=[]
    async def boundary(method,url,headers,**kwargs):
        calls.append(url)
        request=httpx.Request(method,url)
        if scenario=='model-unreachable':raise httpx.ConnectError('TEST_ONLY provider unreachable',request=request)
        if scenario=='model-timeout':raise httpx.ReadTimeout('TEST_ONLY provider timeout',request=request)
        message={'role':'assistant','content':json.dumps({'requirement':'# TEST_ONLY 需求\n合成故障测试，不是用户交付。','summary':'TEST_ONLY'})}
        if scenario=='rejected-tool-partial' and len(calls)==1:
            message={'role':'assistant','content':None,'tool_calls':[{'type':'function','id':'TEST_ONLY_unbound_call',
                'function':{'name':'unbound_tool','arguments':'{}'}}]}
        r=httpx.Response(200,json={'model':'TEST_ONLY_synthetic_provider','choices':[{'message':message,
            'finish_reason':'length' if scenario=='truncated' else 'tool_calls' if message.get('tool_calls') else 'stop'}],
            'usage':{'prompt_tokens':2,'completion_tokens':2,'total_tokens':4}},request=request)
        return r,r.content
    app.state.engine._request=boundary
    if scenario=='file-registration':
        def fail(*args,**kwargs):raise MVPError('ARTIFACT_DIGEST_MISMATCH','TEST_ONLY file registration mismatch',422)
        monkeypatch.setattr(store,'register_artifact',fail)
    with TestClient(app,base_url='http://testserver') as client:
        auth={'Authorization':'Bearer '+TOKEN};request={'agent':'product-requirements-agent','question':'TEST_ONLY 隔离故障：'+scenario}
        response=client.post('/api/open/v1/agent/chat',headers=auth,json=request)
        initial={'httpStatus':response.status_code,'body':response.json()};rid=response.json()['runId']
        for _ in range(100):
            response=client.get('/api/open/v1/agent/runs/'+rid,headers=auth)
            if response.status_code!=202:break
            time.sleep(.02)
        body=response.json();assert body['status']==expected
        assert response.status_code==(200 if expected=='PARTIAL' else 503)
        assert body['taskId'] and body['conversationId']
        if expected in {'FAILED','UNKNOWN'}:assert body['error']
        detail=client.get('/api/admin/runs/'+rid,headers={'Authorization':'Bearer '+ADMIN}).json()
        folder=WORK/scenario;folder.mkdir(parents=True,exist_ok=True)
        evidence={'classification':'TEST_ONLY_ISOLATED_FAULT','scenario':scenario,'expectedStatus':expected,
            'realProviderInvoked':False,'request':request,'initial':initial,'final':{'httpStatus':response.status_code,'body':body},
            'fixtureBoundaryCalls':len(calls),'runDetail':detail}
        (folder/'EVIDENCE.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    store.close()
