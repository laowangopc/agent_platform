import json
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from uap_worker.capabilities import call
from uap_worker.common import WorkerError
from uap_worker.execution import execute
from uap_worker.mcp import interact


@pytest.fixture
def config(monkeypatch, tmp_path):
    monkeypatch.setenv('UAP_LOCAL_MODE', 'true')
    monkeypatch.delenv('UAP_CORE_BASE_URL', raising=False)
    monkeypatch.setenv('UAP_WORKER_DATA', str(tmp_path))
    monkeypatch.setenv('UAP_MCP_ALLOW_PRIVATE', 'true')
    path = tmp_path / 'registry.json'
    monkeypatch.setenv('UAP_CAPABILITY_REGISTRY_FILE', str(path))
    return path, tmp_path


def context(**extra):
    return {'tenantId': 't1', 'subject': 'operator', 'runId': 'run-1', 'snapshotId': 'snapshot-1', **extra}


@pytest.mark.asyncio
async def test_csv_scope_and_sqlite_skill_execution(config):
    registry_path, root = config
    csv_path = root / 'input.csv'; csv_path.write_text('tenant,name,value\nt1,first,3\nt2,private,9', encoding='utf-8')
    db_path = root / 'source.sqlite'
    with sqlite3.connect(db_path) as db:
        db.execute('CREATE TABLE items(tenant TEXT,name TEXT,value INTEGER)')
        db.executemany('INSERT INTO items VALUES(?,?,?)', [('t1', 'first', 3), ('t2', 'private', 9)])
    registry_path.write_text(json.dumps({'csv.read': {'adapter': 'csv', 'effect': 'read', 'path': str(csv_path), 'root': str(root), 'tenantColumn': 'tenant', 'tenants': ['t1']}, 'db.read': {'adapter': 'sqlite', 'effect': 'read', 'database': str(db_path), 'root': str(root), 'sql': 'SELECT name,value FROM items WHERE tenant=:_tenant'}}), encoding='utf-8')
    result = await call('csv.read', {}, context())
    assert [r['name'] for r in result['result']['rows']] == ['first']
    package = {'id': 'p', 'version': '1.0.0', 'agents': [{'id': 'agent', 'skillIds': ['lookup']}], 'skills': [{'id': 'lookup', 'inputSchema': {'type': 'object'}, 'outputSchema': {'type': 'object', 'required': ['rows']}, 'toolIds': ['db.read']}]}
    run = await execute({'context': context(agentId='agent'), 'package': package, 'objects': [], 'decisions': [], 'mode': 'deterministic', 'inputs': {}})
    assert run['result']['skills'][0]['output']['rows'] == [{'name': 'first', 'value': 3}]
    assert run['result']['facts'][0]['kind'] == 'source_tool'
    assert run['evidence']['toolExecution'][0]['capabilityId'] == 'db.read'


@pytest.mark.asyncio
async def test_action_idempotency_approval_and_no_blind_replay(config):
    path, root = config; db_path = root / 'actions.sqlite'
    with sqlite3.connect(db_path) as db: db.execute('CREATE TABLE tickets(tenant TEXT,number INTEGER)')
    cap = {'adapter': 'sqlite', 'effect': 'write', 'database': str(db_path), 'root': str(root), 'sql': 'INSERT INTO tickets VALUES(:_tenant,:number)', 'inputSchema': {'type': 'object', 'required': ['number'], 'properties': {'number': {'type': 'integer'}}, 'additionalProperties': False}, 'approvalPolicy': 'human'}
    path.write_text(json.dumps({'create': cap}), encoding='utf-8')
    with pytest.raises(WorkerError, match='approval'): await call('create', {'number': 1}, context(), 'key-1')
    first = await call('create', {'number': 1}, context(approvalState='APPROVED'), 'key-1')
    second = await call('create', {'number': 1}, context(approvalState='APPROVED'), 'key-1')
    assert not first['replayedReceipt'] and second['replayedReceipt']
    with sqlite3.connect(db_path) as db: assert db.execute('SELECT count(*) FROM tickets').fetchone()[0] == 1
    with pytest.raises(WorkerError) as e: await call('create', {'number': 2}, context(approvalState='APPROVED'), 'key-1')
    assert e.value.code == 'IDEMPOTENCY_CONFLICT'
    cap['sql'] = 'INSERT INTO nonexistent VALUES(:_tenant,:number)'; path.write_text(json.dumps({'create': cap}), encoding='utf-8')
    with pytest.raises(WorkerError) as e: await call('create', {'number': 1}, context(approvalState='APPROVED'), 'key-2')
    assert e.value.code == 'UNKNOWN_EFFECT'
    with pytest.raises(WorkerError) as e: await call('create', {'number': 1}, context(approvalState='APPROVED'), 'key-2')
    assert e.value.code == 'UNKNOWN_EFFECT' and e.value.status == 409


@pytest.mark.asyncio
async def test_automatic_write_policy_and_schema(config, monkeypatch):
    path, root = config; db_path = root / 'auto.sqlite'
    with sqlite3.connect(db_path) as db: db.execute('CREATE TABLE tickets(tenant TEXT,number INTEGER)')
    cap = {'adapter': 'sqlite', 'effect': 'write', 'database': str(db_path), 'root': str(root), 'sql': 'INSERT INTO tickets VALUES(:_tenant,:number)', 'inputSchema': {'type': 'object', 'required': ['number'], 'properties': {'number': {'type': 'integer'}}}, 'approvalPolicy': 'automatic', 'tenants': ['t1'], 'subjects': ['operator']}
    path.write_text(json.dumps({'create': cap}), encoding='utf-8')
    # Fixture represents a current Core grant, not a caller-set context marker.
    async def verified_grant(ctx):
        return {'allowed': True, 'policyRevision': 'SYNTHETIC-CURRENT-GRANT', 'approvalPolicy': 'automatic', 'automaticGrantVerified': True}
    monkeypatch.setattr('uap_worker.capabilities.reauthorize', verified_grant)
    out = await call('create', {'number': 4}, context(), 'auto-key')
    assert out['result']['affectedRows'] == 1
    with pytest.raises(WorkerError): await call('create', {'number': 'bad'}, context(), 'bad-key')
    with pytest.raises(WorkerError): await call('create', {'number': 4}, context(tenantId='t2'), 'private-key')


class FixtureServer(BaseHTTPRequestHandler):
    calls = []
    get_paths = []
    def log_message(self, *args): pass
    def do_GET(self):
        FixtureServer.get_paths.append(self.path)
        self.send_response(200); self.send_header('Content-Type', 'application/json'); self.end_headers(); self.wfile.write(b'{"records":[{"value":7}]}')
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        FixtureServer.calls.append(body)
        if self.path == '/write':
            self.send_response(200); self.send_header('Content-Type','application/json'); self.end_headers()
            self.wfile.write(b'{"receiptId":"synthetic-only-receipt"}')
            return
        if body.get('method') == 'notifications/initialized': self.send_response(202); self.end_headers(); return
        if body.get('method') == 'initialize': result = {'protocolVersion': '2025-03-26', 'capabilities': {'tools': {}}, 'serverInfo': {'name': 'test-fixture', 'version': '1'}}
        elif body.get('method') == 'tools/list': result = {'tools': [{'name': 'read_value', 'description': 'Synthetic protocol fixture', 'inputSchema': {'type': 'object', 'properties': {'id': {'type': 'integer'}}, 'required': ['id']}}]}
        elif body.get('method') == 'tools/call': result = {'content': [{'type': 'text', 'text': '{"value":7}'}]}
        else: result = {'receiptId': 'synthetic-fixture-receipt'}
        self.send_response(200); self.send_header('Content-Type', 'application/json'); self.end_headers(); self.wfile.write(json.dumps({'jsonrpc':'2.0','id':body.get('id'),'result':result}).encode())


@pytest.fixture
def server():
    fixture = ThreadingHTTPServer(('127.0.0.1', 0), FixtureServer)
    thread = threading.Thread(target=fixture.serve_forever, daemon=True); thread.start()
    yield f'http://127.0.0.1:{fixture.server_port}'
    fixture.shutdown(); fixture.server_close(); thread.join(timeout=3)


@pytest.mark.asyncio
async def test_real_http_and_mcp_protocol_fixture(config, server, monkeypatch):
    path, _ = config
    path.write_text(json.dumps({'http.read': {'adapter': 'http', 'effect': 'read', 'url': server+'/data', 'allowedHosts': ['127.0.0.1']}}), encoding='utf-8')
    result = await call('http.read', {}, context())
    assert result['result']['records'][0]['value'] == 7
    monkeypatch.setenv('UAP_MCP_ALLOWED_HOSTS', '127.0.0.1'); monkeypatch.setenv('UAP_MCP_READ_TOOLS', 'read_value')
    discovered = await interact({'url': server+'/mcp', 'allowedHosts': ['127.0.0.1']})
    assert discovered['tools'][0]['name'] == 'read_value'
    result = await interact({'url': server+'/mcp', 'name':'read_value','arguments':{'id':1}}, call=True)
    assert result['result']['content'][0]['text'] == '{"value":7}'
    with pytest.raises(WorkerError): await interact({'url': server+'/mcp', 'name':'read_value','arguments':{'id':'invalid'}}, call=True)
    monkeypatch.delenv('UAP_MCP_READ_TOOLS')
    with pytest.raises(WorkerError) as e: await interact({'url': server+'/mcp', 'name':'read_value','arguments':{'id':1}}, call=True)
    assert e.value.code == 'MCP_EFFECT_POLICY_REQUIRED'


@pytest.mark.asyncio
async def test_registered_http_projection_preserves_approved_business_fields(config,server):
    from uap_worker.capabilities import _adapter
    FixtureServer.calls.clear()
    fields = ['customerId','expectedSourceVersion','changes','changeRequestId','templateDigest','approvalDigest','expectedRevision']
    command = {'customerId':'synthetic-customer','expectedSourceVersion':7,'changes':{'phone':'synthetic-only'},
               'changeRequestId':'request-1','templateDigest':'a'*64,'approvalDigest':'b'*64,'expectedRevision':3,'targetId':'platform-object'}
    registered = {'adapter':'http','effect':'write','method':'POST','url':server+'/write','allowedHosts':['127.0.0.1'],'requestFields':fields}
    await _adapter(registered,command,context(),'synthetic-idempotency')
    assert FixtureServer.calls[-1] == {key:command[key] for key in fields}
    assert not {'targetId','_tenant','_subject'} & set(FixtureServer.calls[-1])
    # Trusted identity may only be sent when that exact revision lists it.
    await _adapter({**registered,'requestFields':['customerId','_tenant','_subject']},
                   {**command,'_tenant':'forged','_subject':'forged'},context(),None)
    assert FixtureServer.calls[-1] == {'customerId':'synthetic-customer','_tenant':'t1','_subject':'operator'}
    before = len(FixtureServer.calls)
    with pytest.raises(WorkerError) as failure:
        await _adapter({**registered,'requestFields':['changes.phone']},command,context(),None)
    assert failure.value.code == 'CONNECTOR_REQUEST_MAPPING_INVALID' and len(FixtureServer.calls) == before


@pytest.mark.asyncio
async def test_read_http_projection_never_serializes_large_workflow_history(config,server):
    from urllib.parse import parse_qs, urlsplit
    from uap_worker.capabilities import _adapter
    FixtureServer.get_paths.clear()
    result=await _adapter({'adapter':'http','effect':'read','method':'GET','url':server+'/data',
                           'allowedHosts':['127.0.0.1'],'requestFields':['id','customerId']},
                          {'id':'synthetic-customer','nodes':{'draft':{'body':'sensitive-history'*20000}},
                           'nodesById':{'review':{'formData':'sensitive-history'*20000}},'skills':{'method':'internal'}},context(),None)
    assert result['records'][0]['value']==7
    assert parse_qs(urlsplit(FixtureServer.get_paths[-1]).query)=={'id':['synthetic-customer']}
    assert len(FixtureServer.get_paths[-1])<200
