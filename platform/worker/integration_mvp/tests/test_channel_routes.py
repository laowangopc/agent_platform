"""TEST_ONLY: product-studio agents through the Core channel bridge versus the old /api/open/v1 gateway.

The model boundary is a local fixture reply (never a real provider); the product engine, output contract
validation and artifact sealing are the real ones. The product assets come from the archived installer
(`legacy/product_studio_bootstrap.py`, read only).
"""
import asyncio
import base64
import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import patch

import httpx
import pytest
import pytest_asyncio

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))

from integration_mvp.network import Route
from integration_mvp.store import Store
from uap_worker import workbench

SERVICE = 'TEST_ONLY_INTERNAL_SERVICE_IDENTITY'
CALLER_TOKEN = 'TEST_ONLY-product-caller-' + 'c' * 40
ORIGIN = 'http://127.0.0.1:15173'
AGENTS = {'chat': 'product-research-agent', 'requirements': 'product-requirements-agent',
          'demo': 'product-demo-agent', 'materials': 'product-materials-agent'}


def encoded(value):
    return base64.urlsafe_b64encode(value.encode()).rstrip(b'=').decode()


def channel_headers(channel='product-studio', tenant='local', **extra):
    return {'X-UAP-Service-Token': SERVICE, 'X-UAP-Workbench-Mode': 'channel',
            'X-UAP-Tenant': encoded(tenant), 'X-UAP-Channel': encoded(channel), **extra}


def demo():
    script = ('document.querySelector("#add").onclick=()=>{const x=document.createElement("li");'
              'x.textContent=document.querySelector("#name").value;document.querySelector("#list").append(x)}')
    return {'summary': 'TEST_ONLY 回访演示', 'files': [{'path': 'index.html', 'encoding': 'utf8',
            'content': '<!doctype html><meta charset="utf-8"><p>合成演示</p><input id="name"><button id="add">新增</button>'
                       '<ul id="list"></ul><script>' + script + '</script>'}],
            'smokeSteps': [{'action': 'fill', 'selector': '#name', 'value': '测试甲'}, {'action': 'click', 'selector': '#add'},
                           {'action': 'assertText', 'selector': '#list', 'value': '测试甲'}]}


REPLIES = {
    'chat': '合成客户回访需求：保持同一项目和前轮约束。',
    'requirements': json.dumps({'requirement': '合成回访台账，查询和详情。', 'summary': 'TEST_ONLY完整需求'}, ensure_ascii=False),
    'demo': json.dumps(demo(), ensure_ascii=False),
    'materials': json.dumps({'format': 'document', 'title': '合成需求简报', 'summary': 'TEST_ONLY材料',
                             'sections': [{'heading': '范围', 'paragraphs': ['仅供技术验证。']}]}, ensure_ascii=False),
}


def question(mode):
    text = 'TEST_ONLY 产研请求'
    if mode == 'materials':
        text += '\n项目输入（JSON）：' + json.dumps({'format': 'document'})
    return text


@pytest_asyncio.fixture
async def bridge(tmp_path, monkeypatch):
    from legacy.product_studio_bootstrap import install_product_assets
    legacy = tmp_path / 'legacy'
    store = Store(legacy)
    store.put_credential('model-key', {'purpose': 'model', 'allowedTarget': 'https://api.deepseek.com', 'environment': 'TEST_ONLY',
                                       'expiryKnown': False}, 'TEST_ONLY_secret_not_real')
    store.put_asset('model', 'generic-model', {'baseUrl': 'https://api.deepseek.com', 'model': 'deepseek-flash',
                                               'credentialRef': {'id': 'model-key', 'version': '1'}})
    store.set_asset_status('model', 'generic-model', '1', 'AVAILABLE')
    install_product_assets(store, {})
    credential = store.put_credential('product-studio-key', {'purpose': 'platform', 'allowedTarget': ORIGIN}, CALLER_TOKEN)
    for caller in ('product-studio', 'other-studio'):
        store.put_asset('caller', caller, {'agents': list(AGENTS.values()) + ['generic-agent'],
                        'capabilities': ['agent:chat', 'agent:chat/report'], 'waitSeconds': 30,
                        'credentialRef': {'id': credential['id'], 'version': credential['version']}})
        store.set_asset_status('caller', caller, '1', 'AVAILABLE')
    store.put_asset('agent', 'generic-agent', {'displayName': 'not product'})
    store.set_asset_status('agent', 'generic-agent', '1', 'AVAILABLE')
    store.close()
    monkeypatch.setenv('UAP_SERVICE_TOKEN', SERVICE)
    monkeypatch.setenv('UAP_WORKBENCH_LEGACY_TENANT', 'local')
    monkeypatch.setenv('UAP_WORKBENCH_LEGACY_ROOT', str(legacy))
    monkeypatch.setenv('UAP_WORKBENCH_DATA_ROOT', str(tmp_path / 'tenants'))
    monkeypatch.setenv('UAP_WORKBENCH_PUBLIC_ORIGIN', ORIGIN)
    manager = workbench.TenantRuntimes()
    monkeypatch.setattr(workbench, '_manager', manager)
    runtime = manager.app('local')
    calls = []

    async def provider(method, url, headers, **kw):
        assert url == 'https://api.deepseek.com/chat/completions' and not kw['payload'].get('tools')
        system = kw['payload']['messages'][0]['content']
        mode = next(m for m, marker in (('materials', '按项目输入JSON中的format'), ('demo', '只返回一个完整JSON对象'),
                                         ('requirements', '对象只能包含 requirement 和 summary'), ('chat', '多轮需求对话'))
                    if marker in system)
        calls.append(mode)
        body = {'id': 'TEST_ONLY_PROVIDER', 'model': 'TEST_ONLY_FIXTURE', 'choices': [{'message': {'role': 'assistant',
                'content': REPLIES[mode]}, 'finish_reason': 'stop'}], 'usage': {'prompt_tokens': 30, 'completion_tokens': 30, 'total_tokens': 60}}
        response = httpx.Response(200, json=body, request=httpx.Request('POST', url))
        return response, response.content

    monkeypatch.setattr(runtime.state.engine, '_request', provider)
    with patch('integration_mvp.runtime.resolve_route', return_value=Route({'routeMode': 'TEST_ONLY', 'directFallback': False})):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=workbench.WorkbenchBridge()), base_url='http://worker.test') as client:
            yield client, runtime, calls
    await manager.shutdown()


async def settle(client, run_id, headers=None):
    for _ in range(400):
        value = (await client.get('/channel/runs/' + run_id, headers=headers or channel_headers())).json()
        if value.get('status') not in {'CREATED', 'RUNNING'}:
            return value
        await asyncio.sleep(.02)
    raise AssertionError('run did not finish')


def artifact_view(payload):
    return sorted((item['fileName'], item['kind']) for item in payload['reportFiles'] or [])


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', list(AGENTS))
async def test_channel_matches_open_gateway_output_and_artifacts(bridge, mode):
    client, _, calls = bridge
    agent = AGENTS[mode]
    old = await client.post('/public/legacy/api/open/v1/agent/chat', json={'agent': agent, 'question': question(mode)},
                            headers={'X-UAP-Service-Token': SERVICE, 'Authorization': 'Bearer ' + CALLER_TOKEN})
    assert old.status_code == 200, old.text
    old = old.json()

    created = await client.post('/channel/conversations', json={'agent': agent}, headers=channel_headers())
    assert created.status_code == 200 and created.json()['revision'] == 1
    cid = created.json()['conversationId']
    turn = await client.post(f'/channel/conversations/{cid}/turns', headers=channel_headers(),
                             json={'question': question(mode), 'clientTurnId': 'turn-1', 'expectedRevision': 1})
    assert turn.status_code == 200, turn.text
    new = await settle(client, turn.json()['runId'])
    assert new['status'] == old['status'] == 'SUCCEEDED', new.get('error')
    assert new['answer'] == old['answer']
    assert artifact_view(new) == artifact_view(old)
    if mode != 'chat':
        assert new['reportFiles'], 'product modes seal artifacts'
        for item in new['reportFiles']:
            download = await client.get('/channel/files/' + item['file'], headers=channel_headers())
            assert download.status_code == 200
            assert hashlib.sha256(download.content).hexdigest() == item['sha256'] == download.headers['x-content-sha256']
    assert calls == [mode, mode]
    state = (await client.get('/channel/conversations/' + cid, headers=channel_headers())).json()
    assert state['revision'] == 2 and state['busy'] is False


@pytest.mark.asyncio
async def test_turn_replay_revision_and_history(bridge):
    client, _, calls = bridge
    cid = (await client.post('/channel/conversations', json={'agent': AGENTS['chat']}, headers=channel_headers())).json()['conversationId']
    first = await client.post(f'/channel/conversations/{cid}/turns', headers=channel_headers(),
                              json={'question': '前轮项目代号 HX73', 'clientTurnId': 'turn-1', 'expectedRevision': 1})
    run_id = first.json()['runId']
    await settle(client, run_id)
    replay = await client.post(f'/channel/conversations/{cid}/turns', headers=channel_headers(),
                               json={'question': '前轮项目代号 HX73', 'clientTurnId': 'turn-1', 'expectedRevision': 1})
    assert replay.status_code == 200 and replay.json()['runId'] == run_id and calls == ['chat']
    conflict = await client.post(f'/channel/conversations/{cid}/turns', headers=channel_headers(),
                                 json={'question': '另一个问题', 'clientTurnId': 'turn-1', 'expectedRevision': 1})
    assert conflict.status_code == 409 and conflict.json()['code'] == 'REQUEST_ID_CONFLICT'
    stale = await client.post(f'/channel/conversations/{cid}/turns', headers=channel_headers(),
                              json={'question': '第二轮', 'clientTurnId': 'turn-2', 'expectedRevision': 1})
    assert stale.status_code == 409 and stale.json()['code'] == 'REVISION_CONFLICT'
    resolved = await client.get(f'/channel/conversations/{cid}/turns/turn-1', headers=channel_headers())
    assert resolved.json() == {'runId': run_id}
    assert (await client.get(f'/channel/conversations/{cid}/turns/turn-9', headers=channel_headers())).json() == {'runId': ''}
    second = await client.post(f'/channel/conversations/{cid}/turns', headers=channel_headers(),
                               json={'question': '第二轮', 'clientTurnId': 'turn-2', 'expectedRevision': 2})
    assert second.status_code == 200
    await settle(client, second.json()['runId'])
    events = (await client.get(f"/channel/runs/{second.json()['runId']}/events", headers=channel_headers())).json()
    assert events['events'] and events['nextCursor'] == events['events'][-1]['seq']
    assert set(events['events'][0]) == {'seq', 'stage', 'type', 'status', 'name', 'createdAt'}


@pytest.mark.asyncio
async def test_channel_isolation_and_catalog(bridge):
    client, runtime, _ = bridge
    catalog = (await client.get('/channel/agents', headers=channel_headers())).json()['agents']
    assert sorted(a['id'] for a in catalog) == sorted(AGENTS.values())  # generic-agent is not a product agent
    refused = await client.post('/channel/conversations', json={'agent': 'generic-agent'}, headers=channel_headers())
    assert refused.status_code == 403
    cid = (await client.post('/channel/conversations', json={'agent': AGENTS['requirements']}, headers=channel_headers())).json()['conversationId']
    run_id = (await client.post(f'/channel/conversations/{cid}/turns', headers=channel_headers(),
                                json={'question': question('requirements'), 'clientTurnId': 'turn-1', 'expectedRevision': 1})).json()['runId']
    payload = await settle(client, run_id)
    other = channel_headers('other-studio')
    assert (await client.get('/channel/conversations/' + cid, headers=other)).status_code == 404
    assert (await client.get('/channel/runs/' + run_id, headers=other)).status_code == 404
    assert (await client.get('/channel/files/' + payload['reportFiles'][0]['file'], headers=other)).status_code == 404
    unknown = channel_headers('unregistered')
    assert (await client.get('/channel/agents', headers=unknown)).status_code == 403
    runtime.state.store.set_asset_status('caller', 'product-studio', '1', 'DISABLED')
    assert (await client.get('/channel/agents', headers=channel_headers())).status_code == 403


@pytest.mark.asyncio
async def test_bridge_requires_service_identity_and_a_known_route(bridge):
    client, runtime, _ = bridge
    missing = channel_headers()
    missing.pop('X-UAP-Service-Token')
    assert (await client.get('/channel/agents', headers=missing)).status_code == 401
    assert (await client.get('/channel/runs/a/b/c', headers=channel_headers())).status_code == 404
    assert (await client.get('/channel/../manage/overview', headers=channel_headers())).status_code == 404
    assert (await client.get('/channel/agents', headers=channel_headers(tenant='never-admitted'))).status_code == 404
    # The channel routes do not exist without the bridge identity, even inside the tenant application.
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=runtime), base_url=ORIGIN) as direct:
        assert (await direct.get('/api/channel/v1/agents', headers={'Authorization': 'Bearer ' + CALLER_TOKEN})).status_code == 404


@pytest.mark.asyncio
async def test_old_gateway_download_through_the_bridge_keeps_sealed_json_bytes(bridge):
    # Regression: the bridge used to re-serialise every JSON response, including requirements.json downloads.
    client, _, _ = bridge
    headers = {'X-UAP-Service-Token': SERVICE, 'Authorization': 'Bearer ' + CALLER_TOKEN}
    reply = (await client.post('/public/legacy/api/open/v1/agent/chat', headers=headers,
                               json={'agent': AGENTS['requirements'], 'question': question('requirements')})).json()
    files = {item['fileName']: item for item in reply['reportFiles']}
    assert 'requirements.json' in files
    for item in files.values():
        download = await client.get('/public/legacy/api/open/v1/report/download?file=' + item['file'], headers=headers)
        assert download.status_code == 200
        assert hashlib.sha256(download.content).hexdigest() == item['sha256'] == download.headers['x-content-sha256']
