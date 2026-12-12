"""Local-only tests of the configured-service runner; no commercial model is contacted."""
import json
from pathlib import Path
import sys

import pytest

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'tools'))
sys.path.insert(0, str(PROJECT / 'platform' / 'worker'))

from agent_smoke import fixture_services
from live_agent import load_config, run_configured


def model_config(tmp_path, **changes):
    key = tmp_path / 'model-api-key.txt'
    key.write_text('TEST_ONLY-designated-key', encoding='utf-8')
    path = tmp_path / 'model-config.json'
    path.write_text(json.dumps({'protocol': 'chat-completions', 'baseUrl': 'http://127.0.0.1:19999/v1',
        'model': 'TEST_ONLY-local-fixture', 'apiKeyFile': str(key), 'parameters': {}, **changes}), encoding='utf-8')
    return path


def test_only_the_designated_key_file_is_read(tmp_path):
    config = load_config(model_config(tmp_path))
    assert config['_secret'] == 'TEST_ONLY-designated-key'
    assert config['model'] == 'TEST_ONLY-local-fixture'


@pytest.mark.parametrize('changes', [
    {'apiKey': 'TEST_ONLY-inline-secret'},
    {'baseUrl': 'http://remote.example.com/v1'},
    {'baseUrl': 'https://user:password@service.invalid/v1'},
    {'baseUrl': 'http://127.0.0.1:19999/v1?apiKey=TEST_ONLY'},
    {'baseUrl': 'https://YOUR_API_HOST/v1'},
    {'model': 'YOUR_MODEL_NAME'},
    {'protocol': 'unsupported-protocol'},
    {'parameters': {'inventedParameter': True}},
    {'apiKeyFile': 'relative-key.txt'},
])
def test_invalid_configuration_is_rejected_before_network(tmp_path, changes):
    with pytest.raises(ValueError):
        load_config(model_config(tmp_path, **changes))


@pytest.mark.asyncio
async def test_configured_service_runner_executes_real_http_and_reopens_store(tmp_path):
    fixture = json.loads((PROJECT / 'examples/generic-test-agent/input.json').read_text(encoding='utf-8'))
    with fixture_services(fixture, 'success') as service:
        path = model_config(tmp_path, baseUrl=service['modelUrl'] + '/v1')
        key_path = tmp_path / 'model-api-key.txt'
        key_path.write_text(service['modelToken'], encoding='utf-8')
        report = await run_configured(tmp_path, load_config(path), provider_nature='synthetic-fixture')
        assert report['status'] == 'PASS', report
        assert report['runStatus'] == 'SUCCEEDED'
        assert report['providerResponsesReceived'] == 2
        assert report['providerRequestsDispatched'] == 2
        assert report['toolHttpCallCount'] == 1
        assert report['providerNature'] == 'synthetic-fixture'
        assert report['realModelQualityEvaluated'] is False
        assert len(service['state']['modelRequests']) == 2
        persisted = json.loads((Path(report['evidenceRoot']) / 'run.json').read_text(encoding='utf-8'))
        assert persisted['mode'] == 'test'
        assert service['modelToken'] not in json.dumps(persisted)


@pytest.mark.asyncio
async def test_model_authorization_failure_preserves_original_401(tmp_path):
    fixture = json.loads((PROJECT / 'examples/generic-test-agent/input.json').read_text(encoding='utf-8'))
    with fixture_services(fixture, 'success') as service:
        config = load_config(model_config(tmp_path, baseUrl=service['modelUrl'] + '/v1'))
        report = await run_configured(tmp_path, config, provider_nature='synthetic-fixture')
        assert report['status'] == 'FAIL'
        assert report['runStatus'] == 'FAILED'
        assert report['toolHttpCallCount'] == 0
        events = json.loads((Path(report['evidenceRoot']) / 'events.json').read_text(encoding='utf-8'))
        assert any(item['eventType'] == 'PROVIDER_RESPONSE' and item['data']['httpStatus'] == 401 for item in events)
        assert 'MODEL_UNAUTHORIZED' in json.dumps(events)


def test_source_snapshot_is_stable_and_not_the_import_baseline():
    from live_agent import source_snapshot
    first, second = source_snapshot(), source_snapshot()
    assert first['sourceSha256'] == second['sourceSha256'] and len(first['sourceSha256']) == 64
    assert first['fileCount'] > 0 and 'status' not in first
