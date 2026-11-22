"""Shared model ownership, immutable binding and concurrent tenant tests; no network."""
import asyncio
import json
from unittest.mock import AsyncMock
import pytest
from integration_mvp.store import Store, MVPError
from integration_mvp.model_policy import model_policy
from uap_worker import workbench_models as bridge, model_gateway
from uap_worker.common import WorkerError


@pytest.fixture
def stores(tmp_path, monkeypatch):
    values = {name: Store(tmp_path / name) for name in ('tenant-a', 'tenant-b')}
    monkeypatch.setenv('UAP_WORKBENCH_ENABLED', 'true')
    monkeypatch.setattr(bridge, '_store_resolver', values.__getitem__)
    from uap_worker import authorization
    monkeypatch.setattr(authorization, 'reauthorize', AsyncMock(return_value={}))
    for name, store in values.items():
        secret = store.put_credential('model-key', {'purpose': 'model', 'allowedTarget': 'https://synthetic.invalid',
            'businessSystemId': 'TEST_ONLY', 'environment': 'TEST_ONLY', 'scope': ['model:invoke'], 'expiryKnown': False}, name + '-synthetic-secret')
        cfg = {'baseUrl': 'https://synthetic.invalid/v1', 'model': name, 'credentialRef': {'id': secret['id'], 'version': secret['version']}}
        model = store.put_asset('model', 'model', cfg)
        store.set_asset_status('model', 'model', model['version'], 'AVAILABLE')
    yield values
    for store in values.values():
        store.close()


def select(store, version=1):
    return store.put_workspace_policy('model', model_policy(store, {'modelRef': {'id': 'model', 'version': version}}))


@pytest.mark.asyncio
async def test_concurrent_tenant_binding_isolation_and_no_secret_in_receipt(stores):
    for store in stores.values():
        select(store)

    @bridge.with_workspace_model
    async def run(body):
        await asyncio.sleep(0)
        return model_gateway.configuration(), bridge.secret()

    result = await asyncio.gather(*(run({'context': {'tenantId': tenant, 'runId': 'same-run'}}) for tenant in stores))
    assert [r[0]['model'] for r in result] == ['tenant-a', 'tenant-b']
    assert [r[1] for r in result] == ['tenant-a-synthetic-secret', 'tenant-b-synthetic-secret']
    assert bridge._binding.get() is None
    for tenant, store in stores.items():
        receipt = binding_receipt(store.root)
        assert (tenant + '-synthetic-secret').encode() not in receipt
        assert b'credentialRef' in receipt


@pytest.mark.asyncio
async def test_unconfigured_run_stays_unconfigured_after_policy_change(stores, monkeypatch):
    monkeypatch.setenv('UAP_MODEL_API_KEY', 'must-not-fallback')

    @bridge.with_workspace_model
    async def run(body):
        return model_gateway.model_configured()

    body = {'context': {'tenantId': 'tenant-a', 'runId': 'before-selection'}}
    assert not await run(body)
    select(stores['tenant-a'])
    assert not await run(body)
    assert await run({'context': {'tenantId': 'tenant-a', 'runId': 'after-selection'}})


@pytest.mark.asyncio
async def test_retry_pins_version_and_disable_is_not_bypassed(stores):
    store = stores['tenant-a']
    select(store)

    @bridge.with_workspace_model
    async def run(body):
        return model_gateway.configuration()

    body = {'context': {'tenantId': 'tenant-a', 'runId': 'fixed'}}
    first = await run(body)
    cfg = store.get_asset('model', 'model', 1)['config']
    store.put_asset('model', 'model', {**cfg, 'model': 'changed-model'})
    store.set_asset_status('model', 'model', 2, 'AVAILABLE')
    select(store, 2)
    assert await run(body) == first
    assert (await run({'context': {'tenantId': 'tenant-a', 'runId': 'new'}}))['model'] == 'changed-model'
    store.set_asset_status('model', 'model', 1, 'DISABLED')
    with pytest.raises(WorkerError, match='unavailable or has changed'):
        await run(body)


def test_policy_rejects_unpinned_or_unknown_settings(stores):
    store = stores['tenant-a']
    for value in ({'modelRef': {'id': 'model'}}, {'modelRef': {'id': 'model', 'version': True}},
                  {'modelRef': None, 'key': 'never-accepted'}, {'maxOutputTokens': True}, {'responseFormat': 'unsupported'}):
        with pytest.raises(MVPError):
            model_policy(store, value)
    assert model_policy(store)['modelRef'] is None


@pytest.mark.asyncio
async def test_provider_parameters_and_output_cap_are_shared(stores):
    store = stores['tenant-a']
    cfg = store.get_asset('model', 'model', 1)['config']
    store.put_asset('model', 'model', {**cfg, 'parameters': {'max_completion_tokens': 7000, 'reasoning_effort': 'low'}})
    store.set_asset_status('model', 'model', 2, 'AVAILABLE')
    select(store, 2)

    @bridge.with_workspace_model
    async def run(body):
        config = model_gateway.configuration()
        return model_gateway.request_payload(config, 'TEST_ONLY', {'type': 'object'}, 'TEST_ONLY', {})

    payload = await run({'context': {'tenantId': 'tenant-a', 'runId': 'parameters'}})
    assert payload['max_completion_tokens'] == 2048
    assert payload['reasoning_effort'] == 'low'
    assert 'temperature' not in payload and 'max_tokens' not in payload


@pytest.mark.asyncio
async def test_nested_different_run_gets_its_own_fixed_binding(stores):
    store = stores['tenant-a']
    select(store)

    @bridge.with_workspace_model
    async def inner(body):
        return bridge._binding.get()['runId'], model_gateway.configuration()['modelVersion']

    @bridge.with_workspace_model
    async def outer(body):
        cfg = store.get_asset('model', 'model', 1)['config']
        store.put_asset('model', 'model', {**cfg, 'model': 'nested-synthetic-model'})
        store.set_asset_status('model', 'model', 2, 'AVAILABLE')
        select(store, 2)
        result = await inner({'context': {'tenantId': 'tenant-a', 'runId': 'child'}})
        return result, bridge._binding.get()['runId'], model_gateway.configuration()['modelVersion']

    assert await outer({'context': {'tenantId': 'tenant-a', 'runId': 'parent'}}) == (('child', '2'), 'parent', '1')


@pytest.mark.asyncio
async def test_absent_catalog_records_null_without_creating_an_engine(stores, tmp_path, monkeypatch):
    from uap_worker import workbench
    root = tmp_path / 'new-tenant'
    monkeypatch.setattr(workbench, 'get_model_store_root', lambda tenant: root)
    monkeypatch.setattr(bridge, '_store_resolver', lambda tenant: None)

    @bridge.with_workspace_model
    async def run(body):
        return model_gateway.model_configured()

    body = {'context': {'tenantId': 'new-tenant', 'runId': 'first-run'}}
    assert not await run(body)
    assert not (root / 'state.sqlite3').exists()
    assert binding_receipt(root)  # the binding was recorded (SQLite file per tenant, or the PostgreSQL table)
    with Store(root) as configured:
        credential = configured.put_credential('model-key', {'purpose': 'model', 'allowedTarget': 'https://synthetic.invalid',
            'businessSystemId': 'TEST_ONLY', 'environment': 'TEST_ONLY', 'scope': ['model:invoke'], 'expiryKnown': False}, 'TEST_ONLY-new-tenant-key')
        model = configured.put_asset('model', 'model', {'baseUrl': 'https://synthetic.invalid/v1', 'model': 'TEST_ONLY',
            'credentialRef': {'id': credential['id'], 'version': credential['version']}})
        configured.set_asset_status('model', 'model', model['version'], 'AVAILABLE')
        select(configured)
        monkeypatch.setattr(bridge, '_store_resolver', lambda tenant: configured)
        assert not await run(body)
        assert await run({'context': {'tenantId': 'new-tenant', 'runId': 'after-configuring'}})


@pytest.mark.asyncio
async def test_provider_reflected_vault_key_is_redacted_from_result_and_route(stores, monkeypatch):
    import httpx
    select(stores['tenant-a'])
    key = 'tenant-a-synthetic-secret'
    client_class = httpx.AsyncClient

    def response(request):
        assert request.headers['authorization'] == 'Bearer ' + key
        return httpx.Response(200, json={'id': 'reflected-' + key, 'system_fingerprint': key,
            'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps({'answer': key})}}],
            'usage': {'total_tokens': 1}})

    def client(*args, **kwargs):
        return client_class(*args, **kwargs, transport=httpx.MockTransport(response))

    monkeypatch.setattr(httpx, 'AsyncClient', client)

    @bridge.with_workspace_model
    async def run(body):
        return await model_gateway.model_json('TEST_ONLY', {'type': 'object', 'properties': {'answer': {'type': 'string'}},
            'required': ['answer'], 'additionalProperties': False}, 'TEST_ONLY', {})

    result = await run({'context': {'tenantId': 'tenant-a', 'runId': 'redaction'}})
    serialized = json.dumps(result)
    assert key not in serialized and '[REDACTED]' in serialized


def binding_receipt(tenant_root):
    """Stored model bindings as bytes: the tenant's SQLite file, or the PostgreSQL table when that backend is in use."""
    from uap_worker import state_db
    if state_db.backend() == 'postgres':
        with state_db.transaction(bridge.STORE) as db:
            return ''.join(row[0] for row in db.execute('SELECT policy FROM bindings').fetchall()).encode()
    path = tenant_root / 'private/core-model-bindings.sqlite3'
    return path.read_bytes() if path.exists() else b''
