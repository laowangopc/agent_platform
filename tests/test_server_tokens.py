import json
from pathlib import Path
import socket
import sys

from fastapi.testclient import TestClient
import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from legacy.app import application
from issue_token import issue

ADMIN = 'TEST_ONLY-server-admin-' + 'a' * 40


@pytest.fixture
def server_settings(tmp_path):
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
    secret_files = {}
    for name, value in [('adminTokenFile', ADMIN), ('toolTokenFile', 'TEST_ONLY-tool-' + 'b' * 40),
                        ('fixtureModelTokenFile', 'TEST_ONLY-model-' + 'c' * 40),
                        ('modelApiKeyFile', 'TEST_ONLY-no-cloud-call-' + 'd' * 40)]:
        path = tmp_path / (name + '.txt')
        path.write_text(value, encoding='utf-8')
        secret_files[name] = str(path)
    return {**secret_files, 'allowedHosts': ['192.168.0.76'], 'dataRoot': str(tmp_path / 'data'),
        'fixturePort': port, 'modelBaseUrl': 'http://127.0.0.1:1', 'model': 'TEST_ONLY-unreachable',
        'release': 'TEST_ONLY-release'}


def test_issued_token_enforces_agent_scope_admin_isolation_and_revocation(server_settings):
    app = application(server_settings)
    with TestClient(app, base_url='https://192.168.0.76:8443') as client:
        issued = issue(client, ADMIN, 'integration-client', ['generic-self-test'])
        auth = {'Authorization': 'Bearer ' + issued['token']}
        me = client.get('/api/open/v1/me', headers=auth)
        assert me.status_code == 200 and me.json()['agents'] == ['generic-self-test']
        assert client.get('/api/admin/overview', headers=auth).status_code == 401
        assert client.post('/api/open/v1/agent/chat', headers=auth, json={'agent': 'generic-agent', 'question': 'TEST_ONLY'}).status_code == 403
        response = client.post('/api/open/v1/agent/chat', headers=auth,
                               json={'agent': 'generic-self-test', 'question': '读取合成输入 GENERIC-001'})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body['status'] == 'SUCCEEDED' and 'value=7' in body['answer']
        assert 'TEST_ONLY' in body['answer']
        another = issue(client, ADMIN, 'another-client', ['generic-self-test'])
        assert client.get('/api/open/v1/agent/runs/' + body['runId'], headers={
            'Authorization': 'Bearer ' + another['token']}).status_code == 404
        admin = {'Authorization': 'Bearer ' + ADMIN}
        assert issued['token'] not in client.get('/api/admin/overview', headers=admin).text
        assert client.post('/api/admin/callers/integration-client/disable', headers=admin).status_code == 200
        assert client.get('/api/open/v1/me', headers=auth).status_code == 401


def test_issue_rejects_unknown_agents_and_existing_caller_without_changing_credentials(server_settings):
    app = application(server_settings)
    with TestClient(app, base_url='https://192.168.0.76:8443') as client:
        before = len(app.state.store.list_credentials())
        with pytest.raises(ValueError):
            issue(client, ADMIN, 'new-client', ['unknown-agent'])
        assert len(app.state.store.list_credentials()) == before
        first = issue(client, ADMIN, 'existing-client', ['generic-self-test'])
        before = len(app.state.store.list_credentials())
        with pytest.raises(ValueError):
            issue(client, ADMIN, 'existing-client', ['generic-self-test'])
        assert len(app.state.store.list_credentials()) == before
        assert client.get('/api/open/v1/me', headers={'Authorization': 'Bearer ' + first['token']}).status_code == 200


def test_failed_caller_registration_disables_the_new_credential(server_settings, monkeypatch):
    app = application(server_settings)
    with TestClient(app, base_url='https://192.168.0.76:8443') as client:
        post = client.post

        def fail_caller(url, **kwargs):
            if url == '/api/admin/callers':
                return httpx.Response(500, json={'code': 'TEST_ONLY_FAILURE'}, request=httpx.Request('POST', str(client.base_url) + url))
            return post(url, **kwargs)

        monkeypatch.setattr(client, 'post', fail_caller)
        with pytest.raises(httpx.HTTPStatusError):
            issue(client, ADMIN, 'failed-client', ['generic-self-test'])
        orphan = [item for item in app.state.store.list_credentials() if item['id'].startswith('caller-')]
        assert len(orphan) == 1 and orphan[0]['status'] == 'DISABLED'


def test_restart_retains_credentials_versions_and_agents(server_settings):
    first = application(server_settings)
    with TestClient(first, base_url='https://192.168.0.76:8443') as client:
        token = issue(client, ADMIN, 'retained-client', ['generic-self-test'])['token']
        credential_ids = {item['id']: item['version'] for item in first.state.store.list_credentials()}
    second = application(server_settings)
    with TestClient(second, base_url='https://192.168.0.76:8443') as client:
        assert client.get('/api/open/v1/me', headers={'Authorization': 'Bearer ' + token}).status_code == 200
        assert {item['id']: item['version'] for item in second.state.store.list_credentials()} == credential_ids
        assert client.get('/readyz').status_code == 200
