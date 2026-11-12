import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import AsyncMock

import pytest

from uap_worker import capabilities
from uap_worker.common import WorkerError


@pytest.fixture
def reasoning_server(monkeypatch, tmp_path):
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            seen.append({'path': self.path, 'body': body, 'serviceTokenPresent': bool(self.headers.get('X-UAP-Service-Token'))})
            result = {'runId': 'child-query', 'status': 'COMPLETED', 'snapshotId': 'server-pinned-snapshot', 'result': {'truth': 'UNKNOWN', 'computeStatus': 'COMPLETE', 'explanation': {'status': 'NOT_ENTAILED'}}, 'artifact': {'sha256': 'a' * 64, 'bytes': 123, 'id': 'evidence'}}
            raw = json.dumps(result).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv('UAP_CORE_BASE_URL', f'http://127.0.0.1:{server.server_port}')
    monkeypatch.setenv('UAP_SERVICE_TOKEN', 'test-only-reasoning-internal-service-token')
    monkeypatch.setenv('UAP_WORKER_DATA', str(tmp_path))
    monkeypatch.delenv('UAP_CAPABILITY_REGISTRY_FILE', raising=False)
    authorization = AsyncMock(return_value={'allowed': True, 'roles': ['OPERATOR']})
    monkeypatch.setattr(capabilities, 'reauthorize', authorization)
    yield seen, authorization
    server.shutdown()
    server.server_close()
    thread.join(5)


def context():
    return {'tenantId': 'test-tenant', 'subject': 'test-user', 'runId': 'parent-run', 'snapshotId': 'server-pinned-snapshot'}


def query():
    return {'questionType': 'entails', 'kind': 'type', 'subject': 'urn:test:alice', 'object': 'urn:test:Person'}


def test_new_tool_can_be_published_with_its_actual_contract(monkeypatch):
    from uap_worker.definitions import validate_definitions
    monkeypatch.delenv('UAP_CAPABILITY_REGISTRY_FILE', raising=False)
    package = {'skills': [{'id': 'check', 'toolIds': ['semantic.reason']}], 'agents': [{'id': 'reviewer', 'skillIds': ['check']}]}
    result = validate_definitions({'package': package, 'trustedBindings': [], 'context': context()})
    assert result['valid'] is True
    tool = next(item for item in result['capabilities'] if item['id'] == 'semantic.reason')
    assert tool['effect'] == 'read' and tool['adapter'] == 'reasoning'
    assert tool['inputSchema']['properties']['maxExplanations']['maximum'] == 3


@pytest.mark.asyncio
async def test_read_only_tool_invokes_authorized_core_and_preserves_unknown_and_evidence(reasoning_server):
    seen, authorization = reasoning_server
    result = await capabilities.call('semantic.reason', query(), context())
    assert result['result']['result']['truth'] == 'UNKNOWN'
    assert result['result']['artifact']['sha256'] == 'a' * 64
    assert seen[0]['path'] == '/api/internal/executions/parent-run/reasoning'
    assert seen[0]['body'] == {'tenantId': 'test-tenant', 'subject': 'test-user', 'query': query()}
    assert seen[0]['serviceTokenPresent']
    assert authorization.await_count >= 1


@pytest.mark.asyncio
@pytest.mark.parametrize('override', [{'snapshotId': 'other'}, {'clientRequestId': 'other'}, {'turtle': 'bad'}, {'maxExplanations': 4}, {'explanationTimeoutMs': 20000}])
async def test_model_cannot_change_bound_identity_or_exceed_budgets(reasoning_server, override):
    seen, _ = reasoning_server
    with pytest.raises(WorkerError):
        await capabilities.call('semantic.reason', {**query(), **override}, context())
    assert seen == []


@pytest.mark.asyncio
async def test_knowledge_authorization_is_rechecked(reasoning_server):
    seen, authorization = reasoning_server
    authorization.side_effect = WorkerError('EXECUTION_AUTHORIZATION_DENIED', 'Revoked', 403)
    with pytest.raises(WorkerError):
        await capabilities.call('semantic.reason', query(), context())
    assert seen == []
