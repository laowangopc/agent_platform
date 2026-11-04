"""TEST_ONLY ASGI contracts for the integrated Core/Worker trust boundary; no external calls."""
import base64
import asyncio
import json
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from integration_mvp.store import Store
from integration_mvp.workbench_auth import owner_for
from uap_worker import workbench


TOKEN = 'TEST_ONLY_INTERNAL_SERVICE_IDENTITY'


def headers(tenant='local', subject='builder-a', roles='BUILDER', **extra):
    def encoded(value):
        return base64.urlsafe_b64encode(value.encode()).rstrip(b'=').decode()
    return {'X-UAP-Service-Token': TOKEN, 'X-UAP-Workbench-Mode': 'management',
            'X-UAP-Tenant': encoded(tenant), 'X-UAP-Subject': encoded(subject),
            'X-UAP-Roles': roles, **extra}


@pytest_asyncio.fixture
async def bridge(tmp_path, monkeypatch):
    legacy = tmp_path / 'legacy'
    Store(legacy).close()
    monkeypatch.setenv('UAP_SERVICE_TOKEN', TOKEN)
    monkeypatch.setenv('UAP_WORKBENCH_LEGACY_TENANT', 'local')
    monkeypatch.setenv('UAP_WORKBENCH_LEGACY_ROOT', str(legacy))
    monkeypatch.setenv('UAP_WORKBENCH_DATA_ROOT', str(tmp_path / 'tenants'))
    monkeypatch.setenv('UAP_WORKBENCH_PUBLIC_ORIGIN', 'http://127.0.0.1:15173')
    manager = workbench.TenantRuntimes()
    monkeypatch.setattr(workbench, '_manager', manager)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=workbench.WorkbenchBridge()), base_url='http://worker.test') as client:
        yield client, manager, tmp_path
    await manager.shutdown()


@pytest.mark.asyncio
async def test_direct_worker_identity_headers_and_old_admin_token_do_not_authorize(bridge):
    client, _, _ = bridge
    request_headers = headers(roles='ADMIN')
    request_headers.pop('X-UAP-Service-Token')
    result = await client.get('/manage/overview', headers={**request_headers, 'Authorization': 'Bearer TEST_ONLY_OLD_ADMIN'})
    assert result.status_code == 401
    assert result.json()['code'] == 'SERVICE_UNAUTHENTICATED'


@pytest.mark.asyncio
async def test_roles_and_model_policy_are_enforced_before_plugin_routes(bridge):
    client, _, _ = bridge
    for role in ('ADMIN', 'BUILDER', 'REVIEWER'):
        assert (await client.get('/manage/overview', headers=headers(roles=role))).status_code == 200
        assert (await client.get('/manage/policies/model', headers=headers(roles=role))).status_code == 200
    for role in ('BUILDER', 'REVIEWER'):
        for path in ('credentials', 'callers', 'policies/retention', 'archives', 'open-logs'):
            assert (await client.get('/manage/' + path, headers=headers(roles=role))).status_code == 403
        assert (await client.post('/manage/policies/model', headers=headers(roles=role), json={'modelRef': None})).status_code == 403
    assert (await client.get('/manage/overview', headers=headers(roles='BUSINESS_USER'))).status_code == 403
    assert (await client.post('/manage/assets/model', headers=headers(roles='REVIEWER'), json={})).status_code == 403
    assert (await client.post('/manage/assets/skill', headers=headers(), json={})).status_code == 403
    assert (await client.post('/manage/policies/model', headers=headers(roles='ADMIN'), json={'modelRef': None})).status_code == 200


@pytest.mark.asyncio
async def test_configuration_audit_has_core_actor_and_never_jwt_or_service_secret(bridge):
    client, manager, _ = bridge
    result = await client.post('/manage/policies/model', headers=headers(subject='persisted-subject', roles='ADMIN', Authorization='Bearer TEST_ONLY_BROWSER_JWT'), json={'modelRef': None})
    assert result.status_code == 200
    store = manager.apps['local'].state.store
    rows = store._db.execute("SELECT data FROM audit WHERE action='workspace.policy.updated'").fetchall()
    audit = json.loads(rows[-1]['data'])
    assert audit['platformActor'] == {'tenantId': 'local', 'subject': 'persisted-subject', 'roles': ['ADMIN']}
    assert TOKEN not in json.dumps(audit)
    assert 'TEST_ONLY_BROWSER_JWT' not in json.dumps(audit)


@pytest.mark.asyncio
async def test_tenant_and_subject_ownership_and_legacy_admin_history(bridge):
    client, manager, _ = bridge
    local = manager.app('local').state.store
    old = local.create_run({'question': 'TEST_ONLY old'}, {}, 'administrator', mode='TEST_ONLY')
    own = local.create_run({'question': 'TEST_ONLY own'}, {}, owner_for({'tenant': 'local', 'subject': 'builder-a'}), mode='TEST_ONLY')
    local.update_run(old['runId'], status='SUCCEEDED')
    local.update_run(own['runId'], status='SUCCEEDED')
    assert (await client.get('/manage/runs/' + old['runId'], headers=headers())).status_code == 404
    assert (await client.get('/manage/runs/' + old['runId'], headers=headers(roles='ADMIN'))).status_code == 200
    assert (await client.get('/manage/runs/' + own['runId'], headers=headers())).status_code == 200
    assert (await client.get('/manage/runs/' + own['runId'], headers=headers(subject='builder-b'))).status_code == 404
    assert (await client.get('/manage/runs/' + own['runId'], headers=headers(tenant='foreign', roles='ADMIN'))).status_code == 404
    listing = (await client.get('/manage/overview', headers=headers())).json()
    assert [run['runId'] for run in listing['runs']] == [own['runId']]
    assert listing['credentials'] == []
    assert listing['identity']['publicOrigin'] == 'http://127.0.0.1:15173'


@pytest.mark.asyncio
async def test_public_unknown_tenant_does_not_create_root_and_known_tenant_checks_opaque_token(bridge):
    client, manager, tmp_path = bridge
    key = 'a' * 64
    public_headers = {'X-UAP-Service-Token': TOKEN, 'X-UAP-Workbench-Mode': 'public', 'Authorization': 'Bearer TEST_ONLY_OPAQUE'}
    assert (await client.get('/public/' + key + '/api/open/v1/me', headers=public_headers)).status_code == 404
    assert not (tmp_path / 'tenants' / key).exists()
    assert (await client.get('/public/legacy/api/open/v1/me', headers=public_headers)).status_code == 401
    await client.get('/manage/overview', headers=headers(tenant='foreign', roles='ADMIN'))
    assert (await client.get('/public/' + workbench.tenant_key('foreign') + '/api/open/v1/me', headers=public_headers)).status_code == 401
    assert manager.apps['local'].state.store.root != manager.apps['foreign'].state.store.root


@pytest.mark.asyncio
async def test_caller_token_is_scoped_to_the_selected_tenant_and_cannot_become_admin(bridge):
    client, manager, _ = bridge
    await client.get('/manage/overview', headers=headers(roles='ADMIN'))
    await client.get('/manage/overview', headers=headers(tenant='foreign', roles='ADMIN'))
    local = manager.apps['local'].state.store
    secret = 'TEST_ONLY_PLATFORM_CALLER_OPAQUE_TOKEN'
    credential = local.put_credential('caller-key', {'purpose': 'platform', 'allowedTarget': 'http://127.0.0.1:15173',
        'businessSystemId': 'TEST_ONLY', 'environment': 'TEST_ONLY'}, secret)
    local.put_asset('caller', 'client-a', {'status': 'AVAILABLE', 'credentialRef': {'id': credential['id'], 'version': credential['version']}, 'agents': [], 'capabilities': ['report:download']})
    public_headers = {'X-UAP-Service-Token': TOKEN, 'X-UAP-Workbench-Mode': 'public', 'Authorization': 'Bearer ' + secret}
    assert (await client.get('/public/legacy/api/open/v1/me', headers=public_headers)).status_code == 200
    assert (await client.get('/public/' + workbench.tenant_key('foreign') + '/api/open/v1/me', headers=public_headers)).status_code == 401
    assert (await client.get('/manage/overview', headers=public_headers)).status_code == 404


@pytest.mark.asyncio
async def test_response_links_rewrite_json_and_split_sse_without_reexecuting(bridge):
    client, manager, _ = bridge
    key = workbench.tenant_key('local')
    executions = []
    async def fake_runtime(scope, receive, send):
        executions.append(scope['path'])
        assert dict(scope['headers'])[b'host'] == b'127.0.0.1:15173'
        await send({'type': 'http.response.start', 'status': 200, 'headers': [(b'content-type', b'text/event-stream')]})
        raw = b'event: answer\ndata: {"queryURL":"/api/open/v1/agent/runs/run_test","reportUrl":"/api/reports/download?file=test","url":"http://127.0.0.1:15173/a2a/test"}\n\n'
        await send({'type': 'http.response.body', 'body': raw[:33], 'more_body': True})
        await send({'type': 'http.response.body', 'body': raw[33:], 'more_body': False})
    manager.apps['local'] = fake_runtime
    try:
        response = await client.get('/public/' + key + '/api/open/v1/agent/chat/stream', headers={'X-UAP-Service-Token': TOKEN, 'X-UAP-Workbench-Mode': 'public'})
        assert response.status_code == 200
        payload = json.loads(next(line[5:] for line in response.text.splitlines() if line.startswith('data:')))
        assert payload['queryURL'].startswith('/t/' + key + '/api/open/v1/')
        assert payload['reportUrl'].startswith('/t/' + key + '/api/reports/')
        assert payload['url'].startswith('http://127.0.0.1:15173/t/' + key + '/a2a/')
        assert len(executions) == 1
    finally:
        manager.apps.pop('local')


@pytest.mark.asyncio
async def test_foreign_subject_artifact_is_rejected_before_original_file_io(bridge, monkeypatch):
    from integration_mvp import app as mvp_app
    client, manager, _ = bridge
    store = manager.app('local').state.store
    run = store.create_run({'question': 'TEST_ONLY'}, {}, owner_for({'tenant': 'local', 'subject': 'builder-a'}), mode='TEST_ONLY')
    span = store.start_span(run['runId'], 'artifact', {})
    path = Path(run['outputDir']) / 'TEST_ONLY.txt'
    path.write_text('TEST_ONLY artifact', encoding='utf-8')
    artifact = store.register_artifact(run['runId'], span, path)
    def forbidden(*args, **kwargs):
        pytest.fail('Original file preparation must not occur before owner authorization')
    monkeypatch.setattr(mvp_app, 'prepare_download', forbidden)
    assert (await client.get('/manage/artifacts/' + artifact['artifactId'], headers=headers(subject='builder-b'))).status_code == 404


@pytest.mark.asyncio
async def test_sse_disconnect_keeps_one_actual_background_task_and_later_completes(bridge, monkeypatch):
    client, manager, _ = bridge
    runtime = manager.app('local')
    store = runtime.state.store
    secret = 'TEST_ONLY_DETACHED_CALLER_TOKEN'
    credential = store.put_credential('chat-key', {'purpose': 'platform', 'allowedTarget': 'http://127.0.0.1:15173',
        'businessSystemId': 'TEST_ONLY', 'environment': 'TEST_ONLY'}, secret)
    store.put_asset('agent', 'TEST_ONLY-agent', {'status': 'AVAILABLE'})
    store.put_asset('caller', 'chat-client', {'status': 'AVAILABLE', 'credentialRef': {'id': credential['id'], 'version': credential['version']},
        'agents': ['TEST_ONLY-agent'], 'capabilities': ['agent:chat']})
    monkeypatch.setattr(runtime.state.engine, 'resolve_binding', lambda *args: {'agent': {'id': 'TEST_ONLY-agent'}})
    released = asyncio.Event()
    calls = []
    async def execute(run_id):
        calls.append(run_id)
        store.update_run(run_id, status='RUNNING')
        await released.wait()
        store.update_run(run_id, status='SUCCEEDED', result={'answer': 'TEST_ONLY completed'})
    monkeypatch.setattr(runtime.state.engine, 'execute', execute)
    sent, started = [], asyncio.Event()
    first = True
    async def receive():
        nonlocal first
        if first:
            first = False
            return {'type': 'http.request', 'body': json.dumps({'agent': 'TEST_ONLY-agent', 'question': 'TEST_ONLY detached'}).encode(), 'more_body': False}
        await started.wait()
        return {'type': 'http.disconnect'}
    async def send(message):
        sent.append(message)
        if message['type'] == 'http.response.start':
            started.set()
    scope = {'type': 'http', 'asgi': {'version': '3.0', 'spec_version': '2.3'}, 'method': 'POST',
        'scheme': 'http', 'path': '/public/legacy/api/open/v1/agent/chat/stream', 'raw_path': b'/public/legacy/api/open/v1/agent/chat/stream',
        'root_path': '', 'query_string': b'', 'http_version': '1.1', 'server': ('worker.test', 80), 'client': ('127.0.0.1', 1),
        'headers': [(b'x-uap-service-token', TOKEN.encode()), (b'x-uap-workbench-mode', b'public'),
                    (b'authorization', ('Bearer ' + secret).encode()), (b'content-type', b'application/json')]}
    try:
        await asyncio.wait_for(workbench.WorkbenchBridge()(scope, receive, send), timeout=3)
        runs = store.list_runs()
        assert len(runs) == len(calls) == 1
        assert runs[0]['status'] == 'RUNNING'
        assert any(not task.done() for task in runtime.state.active)
    finally:
        released.set()
        if runtime.state.active:
            await asyncio.gather(*tuple(runtime.state.active), return_exceptions=True)
    assert store.list_runs()[0]['status'] == 'SUCCEEDED'
    assert len(store.conversation_history(store.list_runs()[0]['request']['conversationId'], 'chat-client', 'TEST_ONLY-agent')) == 2
