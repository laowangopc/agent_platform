import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from uap_worker.execution import execute
from uap_worker.common import WorkerError


class SyntheticModel(BaseHTTPRequestHandler):
    selections = []
    calls = []
    def log_message(self, *args): pass
    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        SyntheticModel.calls.append(request)
        schema_name = request['response_format']['json_schema']['name']
        if schema_name == 'agent_step':
            output = SyntheticModel.selections.pop(0)
        else:
            output = {'summary': 'Synthetic model fixture: retrieved value is seven [tool-1].', 'citations': ['tool-1'], 'limitations': ['SYNTHETIC MODEL FIXTURE; no real model provider was used']}
        self.send_response(200); self.send_header('Content-Type', 'application/json'); self.end_headers()
        self.wfile.write(json.dumps({'id':'synthetic-model-fixture','choices':[{'message':{'content':json.dumps(output)}}], 'usage': {'total_tokens': 50}}).encode())


@pytest.fixture
def model_config(monkeypatch, tmp_path):
    monkeypatch.setenv('UAP_LOCAL_MODE', 'true')
    monkeypatch.delenv('UAP_CORE_BASE_URL', raising=False)
    csv = tmp_path/'data.csv'; csv.write_text('tenant,value\nt1,7', encoding='utf-8')
    registry = tmp_path/'registry.json'
    registry.write_text(json.dumps({'read': {'adapter':'csv','effect':'read','path':str(csv),'root':str(tmp_path),'tenantColumn':'tenant'}}),encoding='utf-8')
    monkeypatch.setenv('UAP_CAPABILITY_REGISTRY_FILE',str(registry)); monkeypatch.setenv('UAP_WORKER_DATA',str(tmp_path))
    server = ThreadingHTTPServer(('127.0.0.1',0), SyntheticModel)
    thread = threading.Thread(target=server.serve_forever,daemon=True); thread.start()
    monkeypatch.setenv('UAP_MODEL_BASE_URL', f'http://127.0.0.1:{server.server_port}/v1')
    monkeypatch.setenv('UAP_MODEL_NAME','synthetic-fixture'); monkeypatch.setenv('UAP_MODEL_API_KEY','synthetic-fixture-secret')
    SyntheticModel.calls=[]
    yield
    server.shutdown(); server.server_close(); thread.join(timeout=3)


def body():
    return {'context': {'tenantId':'t1','subject':'operator','runId':'run-1','snapshotId':'s1','agentId':'a'},'package': {'id':'sample','version':'1.0.0','agents':[{'id':'a','instructions':'Retrieve a value','skillIds':['lookup']}], 'skills':[{'id':'lookup','toolIds':['read'],'inputSchema': {'type':'object','additionalProperties':False},'outputSchema': {'type':'object','required':['rows']}}]},'objects':[],'decisions':[],'inputs':{},'mode':'model','prompt':'Find the value'}


@pytest.mark.asyncio
async def test_structured_model_selects_and_observes_real_skill(model_config):
    SyntheticModel.selections=[{'action':'skill','skillId':'lookup','arguments':{},'reason':'Need source data'}, {'action':'finish','skillId':'','arguments':{},'reason':'Source data available'}]
    result=await execute(body())
    assert result['status']=='COMPLETED' and result['result']['modelUsed'] is True
    assert len(result['evidence']['agentTrace'])==2
    assert result['result']['skills'][0]['output']['rows'][0]['value']=='7'
    second=json.loads(SyntheticModel.calls[1]['messages'][1]['content'])
    assert second['completedSkills'][0]['output']['rows'][0]['value']=='7'
    assert result['evidence']['modelRoute']['model']=='synthetic-fixture'


@pytest.mark.asyncio
async def test_model_cannot_select_unlisted_skill(model_config):
    SyntheticModel.selections=[{'action':'skill','skillId':'unlisted','arguments':{},'reason':'Attempt unauthorized skill'}]
    with pytest.raises(WorkerError) as error: await execute(body())
    assert error.value.code=='AGENT_SKILL_DENIED'


@pytest.mark.asyncio
async def test_agent_step_budget_enforced(model_config,monkeypatch):
    monkeypatch.setenv('UAP_AGENT_MAX_STEPS','1')
    SyntheticModel.selections=[{'action':'skill','skillId':'lookup','arguments':{},'reason':'Need source data'}]
    with pytest.raises(WorkerError) as error: await execute(body())
    assert error.value.code=='AGENT_STEP_BUDGET'
