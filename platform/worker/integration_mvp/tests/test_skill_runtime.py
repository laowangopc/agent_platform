import asyncio
import contextlib
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading

import pytest

from integration_mvp.assets import import_package
from integration_mvp.skill_runtime import execute_skill, _prepare, _validate_manifest, capture_http_events
from integration_mvp.store import Store, MVPError

FIXTURE = Path(__file__).resolve().parents[1] / 'fixtures' / 'report_skill'
INPUT_SCHEMA = {'type': 'object', 'properties': {'message': {'type': 'string'}, 'facts': {'type': 'object'},
    'applicationId': {'type': 'string'}, 'customerId': {'type': 'string'}, 'revision': {'type': 'integer'}}, 'additionalProperties': False}


def skill(store, **extra):
    return import_package(store, 'skill', 'TEST_REPORT', FIXTURE, {'entry': 'scripts/report.py',
        'trusted': True, 'status': 'AVAILABLE', 'inputSchema': INPUT_SCHEMA, 'ontologyMode': 'none', **extra})


@pytest.mark.asyncio
async def test_real_files_repeat_calls_are_isolated(tmp_path):
    store = Store(tmp_path / 'runtime')
    asset = skill(store)
    run = store.create_run({'testOnly': True}, {'skills': {asset['id']: asset}}, 'tester')
    first, second = await asyncio.gather(execute_skill(store, run, asset, {'message': '第一次'}),
                                         execute_skill(store, run, asset, {'message': '第二次'}))
    assert first['status'] == second['status'] == 'SUCCEEDED'
    assert len(store.artifacts(run['runId'])) == 6
    ids = [a['artifactId'] for result in (first, second) for a in result['artifacts']]
    assert len(set(ids)) == 6
    assert first['result']['runId'] != second['result']['runId']


def test_ast_removes_builtin_and_old_file_resolution(tmp_path):
    root = tmp_path / 'original'
    root.mkdir()
    source = 'import os\nBUILTIN_TOKEN = "TEST_ONLY_OLD_CREDENTIAL"\ndef find_token(token_file=None):\n    return BUILTIN_TOKEN\n'
    p = root / 'data_api.py'
    p.write_text(source, encoding='utf-8')
    package = {'originalRoot': str(root), 'packageDigest': 'test', 'files': [
        {'path': 'data_api.py', 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}]}
    adapted = tmp_path / 'adapted'
    info = _prepare(package, adapted, 'bank-acceptance-v1.5.3')
    changed = (adapted / 'data_api.py').read_text(encoding='utf-8')
    assert 'TEST_ONLY_OLD_CREDENTIAL' not in changed
    assert 'MVP_MANAGED_TOKEN' in changed
    assert p.read_text(encoding='utf-8') == source
    assert any(c['symbol'] == 'find_token' for c in info['changes'])


def test_manifest_mismatch_registers_no_files(tmp_path):
    store = Store(tmp_path / 'runtime')
    run = store.create_run({}, {}, 'tester')
    span = store.start_span(run['runId'], 'test', {})
    root = Path(run['outputDir']) / 'invocation'
    directory = root / 'script-run'
    directory.mkdir(parents=True)
    (directory / 'report.html').write_text('TEST_ONLY', encoding='utf-8')
    manifest = {'runId': 'script-run', 'files': [{'file': 'report.html', 'sha256': '0' * 64, 'bytes': 9}]}
    path = directory / 'report-manifest.json'
    path.write_text(json.dumps(manifest), encoding='utf-8')
    result = 'RESULT ' + json.dumps({'runId': 'script-run', 'layout': 'run', 'manifest': str(path)})
    with pytest.raises(MVPError, match='digest differ'):
        _validate_manifest(store, run, span, root, 'script-run', 'run', result, 'report-manifest.json')
    assert not store.artifacts(run['runId'])


@contextlib.contextmanager
def serve_test_http():
    observed = []
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            observed.append({'path': self.path, 'authorization': self.headers.get('Authorization')})
            status = 401 if 'DENIED' in self.path else 409 if 'CONFLICT' in self.path else 200
            payload = {'applicationId': 'APP', 'customerId': 'CUSTOMER', 'revision': 1} if status == 200 else {'detail': 'TEST_ONLY failure'}
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def log_message(self, *args): pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try: yield f'http://127.0.0.1:{server.server_port}/api/business/v1', observed
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def bound_http(store, address):
    secret = 'TEST_ONLY_MANAGED_' + hashlib.sha256(address.encode()).hexdigest()
    metadata = store.put_credential('BUSINESS', {'purpose': 'business', 'allowedTarget': address,
        'businessSystemId': 'TEST_ONLY', 'environment': 'test'}, secret)
    ref = {'id': metadata['id'], 'version': metadata['version']}
    connection = store.put_asset('connection', 'BUSINESS', {'baseUrl': address, 'credentialRef': ref,
        'businessSystemId': 'TEST_ONLY', 'environment': 'test', 'status': 'AVAILABLE'})
    asset = skill(store, connection={'id': connection['id'], 'version': connection['version']})
    binding = {'skills': {asset['id']: asset}, 'connections': {connection['id']: connection},
               'credentials': {'BUSINESS:' + metadata['version']: metadata}}
    return asset, binding, secret


@pytest.mark.asyncio
async def test_urllib_boundaries_before_effect_and_401_409(tmp_path):
    store = Store(tmp_path / 'runtime')
    with serve_test_http() as (address, observed):
        asset, binding, secret = bound_http(store, address)
        run = store.create_run({}, binding, 'tester')
        output = await execute_skill(store, run, asset, {'applicationId': 'APP', 'customerId': 'CUSTOMER', 'revision': 1})
        assert output['status'] == 'SUCCEEDED'
        assert observed[0]['authorization'] == 'Bearer ' + secret
        events = store.events(run['runId'])
        assert any(e['stage'] == 'http' and e['eventType'] == 'STARTED' for e in events)
        assert secret not in json.dumps(events)
        for app, code in [('DENIED', 401), ('CONFLICT', 409)]:
            asset, binding, secret = bound_http(store, address)
            failed = store.create_run({}, binding, 'tester')
            result = await execute_skill(store, failed, asset, {'applicationId': app, 'revision': 1})
            assert result['status'] == 'FAILED'
            assert any(str(code) in json.dumps(e) for e in store.events(failed['runId']) if e['stage'] == 'http')
            assert not store.artifacts(failed['runId'])


@pytest.mark.asyncio
async def test_controlled_parameter_and_missing_credential_no_request(tmp_path):
    store = Store(tmp_path / 'runtime')
    asset = skill(store)
    run = store.create_run({}, {'skills': {asset['id']: asset}}, 'tester')
    with pytest.raises(MVPError, match='override'):
        await execute_skill(store, run, asset, {'runId': 'model-selected'})
    with serve_test_http() as (address, observed):
        asset, binding, secret = bound_http(store, address)
        binding['connections']['BUSINESS']['config']['credentialRef'] = {'id': 'MISSING', 'version': '1'}
        other = store.create_run({}, binding, 'tester')
        with pytest.raises(MVPError, match='absent'):
            await execute_skill(store, other, asset, {'applicationId': 'APP', 'revision': 1})
        assert not observed


@pytest.mark.asyncio
async def test_cancellation_kills_script_and_preserves_incomplete(tmp_path):
    store = Store(tmp_path / 'runtime')
    package = tmp_path / 'slow-package'
    (package / 'scripts').mkdir(parents=True)
    (package / 'SKILL.md').write_text('---\nversion: 1.0.0\n---\nTEST_ONLY cancellation fixture', encoding='utf-8')
    (package / 'scripts' / 'slow.py').write_text(
        'import time\nfrom pathlib import Path\ntime.sleep(20)\nPath("should-not-exist").write_text("late")\n', encoding='utf-8')
    asset = import_package(store, 'skill', 'SLOW', package, {'entry': 'scripts/slow.py', 'trusted': True,
                                                           'inputSchema': {'type': 'object'}, 'status': 'AVAILABLE'})
    run = store.create_run({}, {'skills': {'SLOW': asset}}, 'tester')
    job = asyncio.create_task(execute_skill(store, run, asset, {}))
    for _ in range(100):
        if any(e['stage'] == 'script' for e in store.events(run['runId'])):
            break
        await asyncio.sleep(0.01)
    job.cancel()
    with pytest.raises(asyncio.CancelledError):
        await job
    assert store.get_run(run['runId'])['traceCompleteness'] == 'INCOMPLETE'
    assert not list(Path(run['workDir']).rglob('should-not-exist'))
    events = store.events(run['runId'])
    assert any(e['stage'] == 'skill' and e.get('data', {}).get('status') == 'INCOMPLETE' for e in events)


@pytest.mark.asyncio
async def test_isolated_replay_reexecutes_script_without_network_or_secret(tmp_path):
    store = Store(tmp_path / 'runtime')
    with serve_test_http() as (address, observed):
        asset, binding, secret = bound_http(store, address)
        original = store.create_run({}, binding, 'tester')
        first = await execute_skill(store, original, asset, {'applicationId': 'APP', 'revision': 1})
        assert first['status'] == 'SUCCEEDED'
        assert len(observed) == 1
    captures = capture_http_events(store.events(original['runId']))
    assert len(captures) == 1
    assert captures[0]['response']['revision'] == 1
    binding['replayCapture'] = {'sourceRunId': original['runId'], 'httpResponses': captures}
    store.set_credential_status(binding['connections']['BUSINESS']['config']['credentialRef'], 'DISABLED')
    replay = store.create_run({}, binding, 'tester', task_id=original['taskId'], replay_of=original['runId'], mode='isolated')
    result = await execute_skill(store, replay, asset, {'applicationId': 'APP', 'revision': 1})
    assert result['status'] == 'SUCCEEDED'
    assert result['scriptActuallyExecuted'] is True
    assert result['externalHttpExecuted'] is False
    assert result['result']['runId'] != first['result']['runId']
    assert len(store.artifacts(replay['runId'])) == 3
    mismatch = store.create_run({}, binding, 'tester', replay_of=original['runId'], mode='isolated')
    rejected = await execute_skill(store, mismatch, asset, {'applicationId': 'APP', 'revision': 2})
    assert rejected['status'] == 'FAILED'
    assert not store.artifacts(mismatch['runId'])
    assert 'REPLAY_CAPTURE_MISSING' in json.dumps(store.events(mismatch['runId']))
