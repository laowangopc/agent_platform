from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'platform/worker'))
from integration_mvp.tests.test_skill_runtime import bound_http, serve_test_http
from integration_mvp.network import freeze_profile
from integration_mvp.skill_runtime import execute_skill
from integration_mvp.store import Store


def network(store, binding, destination, proxy=None):
    from urllib.parse import urlsplit
    parsed = urlsplit(destination)
    source = parsed.scheme + '://' + parsed.netloc
    profile = store.put_asset('network', 'script-route', {
        'internalOrigins': [] if proxy else [source], 'externalOrigins': [source] if proxy else [],
        'proxyUrl': proxy or '', 'routePolicy': 'proxy-required-external'})
    store.set_asset_status('network', profile['id'], profile['version'], 'AVAILABLE')
    connection = next(iter(binding['connections'].values()))
    connection['config']['networkProfileRef'] = {'id': profile['id'], 'version': profile['version']}
    freeze_profile(store, binding, connection['config'])


@pytest.mark.asyncio
async def test_skill_urllib_records_frozen_internal_route(tmp_path):
    store = Store(tmp_path / 'data')
    with serve_test_http() as (url, observed):
        asset, binding, _ = bound_http(store, url)
        network(store, binding, url)
        run = store.create_run({}, binding, 'TEST_ONLY')
        result = await execute_skill(store, run, asset, {'customerId': 'CUSTOMER', 'applicationId': 'APP', 'revision': 1})
        assert result['status'] == 'SUCCEEDED'
        starts = [e for e in store.events(run['runId']) if e['stage'] == 'http' and e['eventType'] == 'STARTED']
        assert starts[0]['data']['input']['networkRoute']['routeMode'] == 'DIRECT_INTERNAL'
        assert len(observed) == 1


@pytest.mark.asyncio
async def test_skill_urllib_uses_explicit_proxy_despite_no_proxy_star(tmp_path, monkeypatch):
    monkeypatch.setenv('NO_PROXY', '*')
    store = Store(tmp_path / 'data')
    with serve_test_http() as (proxy, observed):
        address = 'http://unresolvable.example/api/business/v1'
        asset, binding, secret = bound_http(store, address)
        network(store, binding, address, proxy.split('/api/business/v1')[0])
        run = store.create_run({}, binding, 'TEST_ONLY')
        result = await execute_skill(store, run, asset, {'customerId': 'CUSTOMER', 'applicationId': 'APP', 'revision': 1})
        assert result['status'] == 'SUCCEEDED', result
        assert observed[0]['path'].startswith('http://unresolvable.example/api/business/v1/')
        assert observed[0]['authorization'] == 'Bearer ' + secret
        assert any(e['stage'] == 'network' and e['data'].get('routeMode') == 'PROXY' for e in store.events(run['runId']))
