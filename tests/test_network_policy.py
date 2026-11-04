import asyncio
import contextlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'platform/worker'))
from integration_mvp.network import ACTIVE_ROUTE, freeze_profile, resolve_route, validate_profile, check_proxy_response
from integration_mvp.runtime import Engine
from integration_mvp.store import Store, MVPError


@contextlib.contextmanager
def endpoint(status=200):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_): pass
        def do_GET(self):
            requests.append({'path': self.path, 'headers': dict(self.headers)})
            raw = json.dumps({'testOnly': True, 'value': 7}).encode()
            self.send_response(status)
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        def do_HEAD(self):
            self.send_response(status)
            self.send_header('Content-Length', '0')
            self.end_headers()

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield 'http://127.0.0.1:' + str(server.server_port), requests
    finally:
        server.shutdown(); server.server_close(); worker.join(timeout=3)


def plan(store, internal, external, proxy=None, credential=None):
    config = {'internalOrigins': internal, 'externalOrigins': external, 'routePolicy': 'proxy-required-external'}
    if proxy: config['proxyUrl'] = proxy
    if credential: config['proxyCredentialRef'] = credential
    asset = store.put_asset('network', 'test-network', config)
    store.set_asset_status('network', asset['id'], asset['version'], 'AVAILABLE')
    config = {'networkProfileRef': {'id': asset['id'], 'version': asset['version']}}
    binding = {}
    freeze_profile(store, binding, config)
    return binding, config


@pytest.mark.asyncio
async def test_internal_route_ignores_broken_ambient_proxy_and_keeps_authorization(tmp_path, monkeypatch):
    store = Store(tmp_path / 'data')
    monkeypatch.setenv('HTTP_PROXY', 'http://127.0.0.1:1')
    with endpoint() as (url, requests):
        binding, config = plan(store, [url], ['https://external.test'], 'http://127.0.0.1:1')
        route = resolve_route(store, binding, config, url + '/input')
        token = ACTIVE_ROUTE.set(route)
        try:
            response, raw = await Engine(store)._request('GET', url + '/input', {'Authorization': 'Bearer TEST_ONLY-target'})
        finally:
            ACTIVE_ROUTE.reset(token)
        assert response.status_code == 200 and json.loads(raw)['value'] == 7
        assert route.public['routeMode'] == 'DIRECT_INTERNAL'
        assert requests[0]['headers']['Authorization'] == 'Bearer TEST_ONLY-target'
        assert 'Proxy-Authorization' not in requests[0]['headers']


@pytest.mark.asyncio
async def test_external_http_actually_uses_explicit_proxy_and_keeps_credential_purposes_separate(tmp_path, monkeypatch):
    store = Store(tmp_path / 'data')
    monkeypatch.setenv('NO_PROXY', '*')
    with endpoint() as (proxy, requests):
        credential = store.put_credential('proxy-auth', {'purpose': 'proxy', 'allowedTarget': proxy}, 'TEST_ONLY-user:TEST_ONLY-pass')
        binding, config = plan(store, [], ['http://external.test'], proxy, {'id': credential['id'], 'version': credential['version']})
        route = resolve_route(store, binding, config, 'http://external.test/input')
        token = ACTIVE_ROUTE.set(route)
        try:
            response, raw = await Engine(store)._request('GET', 'http://external.test/input', {'Authorization': 'Bearer TEST_ONLY-target'})
        finally: ACTIVE_ROUTE.reset(token)
        assert response.status_code == 200 and requests[0]['path'] == 'http://external.test/input'
        assert requests[0]['headers']['Proxy-Authorization'].startswith('Basic ')
        assert requests[0]['headers']['Authorization'] == 'Bearer TEST_ONLY-target'
        assert 'TEST_ONLY-pass' not in json.dumps(route.public)
        assert route.public['routeMode'] == 'PROXY' and route.public['directFallback'] is False


def test_missing_proxy_or_unregistered_target_is_refused_before_io(tmp_path):
    store = Store(tmp_path / 'data')
    binding, config = plan(store, [], ['https://external.test'])
    with pytest.raises(MVPError) as error:
        resolve_route(store, binding, config, 'https://external.test/input')
    assert error.value.code == 'NETWORK_PROXY_REQUIRED'
    with pytest.raises(MVPError) as error:
        resolve_route(store, binding, config, 'https://unlisted.test/input')
    assert error.value.code == 'NETWORK_TARGET_UNREGISTERED'


@pytest.mark.asyncio
async def test_dead_proxy_has_no_direct_fallback(tmp_path):
    store = Store(tmp_path / 'data')
    binding, config = plan(store, [], ['http://external.test'], 'http://127.0.0.1:1')
    token = ACTIVE_ROUTE.set(resolve_route(store, binding, config, 'http://external.test'))
    try:
        with pytest.raises(MVPError) as error:
            await Engine(store)._request('GET', 'http://external.test', {}, timeout=1)
        assert error.value.code in {'NETWORK_PROXY_UNREACHABLE', 'NETWORK_PROXY_TIMEOUT'}
        assert error.value.details['directFallback'] is False
    finally: ACTIVE_ROUTE.reset(token)


@pytest.mark.asyncio
@pytest.mark.parametrize('status', [407, 401, 429])
async def test_proxy_407_is_distinct_from_target_http_errors(tmp_path, status):
    store = Store(tmp_path / 'data')
    with endpoint(status) as (proxy, _):
        binding, config = plan(store, [], ['http://external.test'], proxy)
        route = resolve_route(store, binding, config, 'http://external.test')
        token = ACTIVE_ROUTE.set(route)
        try: response, _ = await Engine(store)._request('GET', 'http://external.test', {})
        finally: ACTIVE_ROUTE.reset(token)
        if status == 407:
            with pytest.raises(MVPError) as error: check_proxy_response(response, route)
            assert error.value.code == 'NETWORK_PROXY_AUTH_REQUIRED'
            assert error.value.details['errorSource'] == 'proxy'
        else:
            check_proxy_response(response, route)
            assert response.status_code == status


def test_profile_versions_do_not_change_an_existing_binding(tmp_path):
    store = Store(tmp_path / 'data')
    old_binding, old_config = plan(store, ['http://127.0.0.1:19999'], ['https://external.test'])
    plan(store, [], ['https://external.test'], 'http://127.0.0.1:19998')
    old = resolve_route(store, old_binding, old_config, 'http://127.0.0.1:19999')
    assert old.public['networkProfileRef']['version'] == '1' and old.public['routeMode'] == 'DIRECT_INTERNAL'


def test_changed_ca_input_is_not_silently_reused(tmp_path):
    store = Store(tmp_path / 'data')
    ca = tmp_path / 'enterprise-ca.pem'
    ca.write_text('TEST_ONLY-original-CA', encoding='utf-8')
    asset = store.put_asset('network', 'ca-test', {'internalOrigins': ['https://internal.test'],
        'caFile': str(ca), 'caRef': 'TEST_ONLY-enterprise-ca-v1'})
    store.set_asset_status('network', asset['id'], asset['version'], 'AVAILABLE')
    config = {'networkProfileRef': {'id': asset['id'], 'version': asset['version']}}
    binding = {}
    freeze_profile(store, binding, config)
    ca.write_text('TEST_ONLY-replaced-CA', encoding='utf-8')
    with pytest.raises(MVPError) as exc:
        resolve_route(store, binding, config, 'https://internal.test')
    assert exc.value.code == 'NETWORK_CA_CHANGED'


@pytest.mark.parametrize('profile', [
    {'internalOrigins': ['http://a.test'], 'externalOrigins': ['http://a.test']},
    {'internalOrigins': ['*']},
    {'externalOrigins': ['https://a.test/path']},
    {'proxyUrl': 'http://name:secret@proxy.test'},
    {'proxyCredentialRef': {'id': 'not-fixed'}},
    {'routePolicy': 'direct-fallback'},
])
def test_unsafe_network_profiles_are_rejected(profile):
    with pytest.raises(MVPError): validate_profile(profile)
