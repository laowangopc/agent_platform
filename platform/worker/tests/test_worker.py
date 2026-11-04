import io
import json
import os

import pytest
from fastapi.testclient import TestClient
from docx import Document
from openpyxl import Workbook

from uap_worker.app import app
from uap_worker.common import WorkerError
from uap_worker.documents import extract
from uap_worker.rendering import render
from uap_worker.mcp import validate_endpoint, _store_schema


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv('UAP_LOCAL_MODE', 'true')
    monkeypatch.delenv('UAP_CORE_BASE_URL', raising=False)
    monkeypatch.setenv('UAP_SERVICE_TOKEN', 'test-service-token-only')
    monkeypatch.setenv('UAP_WORKER_DATA', str(tmp_path))
    return TestClient(app)


def request():
    return {'context': {'tenantId': 't1', 'subject': 'operator', 'runId': 'r1', 'snapshotId': 's1'}, 'package': {'id': 'sample', 'version': '1.0.0', 'name': '测试业务'}, 'objects': [{'id': 'one', 'type': 'Thing', 'values': {'name': '<script>bad</script>', 'password': 'hidden'}, 'revision': 1}], 'decisions': [{'id': 'r1', 'status': 'unknown', 'reason': 'Evidence absent', 'engine': 'test-double'}], 'prompt': '生成报告', 'inputs': {}, 'mode': 'deterministic'}


def test_auth_fail_closed(client, monkeypatch):
    assert client.post('/execute', json=request()).status_code == 401
    monkeypatch.delenv('UAP_SERVICE_TOKEN')
    assert client.post('/execute', json=request()).status_code == 503


def test_deterministic_unknown_evidence(client):
    r = client.post('/execute', json=request(), headers={'X-UAP-Service-Token': 'test-service-token-only'})
    assert r.status_code == 200, r.text
    value = r.json()
    assert value['status'] == 'COMPLETED' and value['result']['modelUsed'] is False
    assert value['result']['decisions'][0]['status'] == 'unknown'
    assert value['evidence']['sources'][0]['revision'] == 1
    assert value['result']['facts'][0]['values']['password'] == '[REDACTED]'
    assert len(value['artifactDigest']) == 64


def test_no_fake_model_fallback(client, monkeypatch):
    for name in ['UAP_MODEL_BASE_URL', 'UAP_MODEL_NAME', 'UAP_MODEL_API_KEY']:
        monkeypatch.delenv(name, raising=False)
    data = request(); data['mode'] = 'model'
    r = client.post('/execute', json=data, headers={'X-UAP-Service-Token': 'test-service-token-only'})
    assert r.status_code == 503 and r.json()['code'] == 'MODEL_NOT_CONFIGURED'


def test_html_sandbox_and_escape():
    assert '&lt;script&gt;' in render('<p>{{ name }}</p>', {'name': '<script>'})['html']
    for template in ['{{ x.__class__.__mro__ }}', '<script>alert(1)</script>', '<img src="https://example.com/a.png">', '<div onclick="x()">x</div>', '<style>@import "https://example.com"</style>', '<meta http-equiv="refresh" content="0;url=https://example.com">', '{% for x in xs %}{% for y in xs %}x{% endfor %}{% endfor %}']:
        with pytest.raises(WorkerError):
            render(template, {'x': 'a', 'xs': [1, 2]})


def test_document_real_extraction():
    assert '中文' in extract('test.md', '中文内容'.encode())['text']
    assert '测试' in extract('test.csv', '名称,数量\n测试,2'.encode())['text']
    assert '恶意' not in extract('test.html', '<h1>标题</h1><script>恶意</script>'.encode())['text']
    doc = Document(); doc.add_paragraph('合同正文'); b = io.BytesIO(); doc.save(b)
    assert '合同正文' in extract('test.docx', b.getvalue())['text']
    wb = Workbook(); wb.active.append(['设备', 3]); b = io.BytesIO(); wb.save(b)
    assert '设备' in extract('test.xlsx', b.getvalue())['text']
    with pytest.raises(WorkerError): extract('bad.exe', b'bad')


def test_mcp_allowlist_and_schema_drift(monkeypatch, tmp_path):
    monkeypatch.setenv('UAP_WORKER_DATA', str(tmp_path))
    monkeypatch.setenv('UAP_MCP_ALLOWED_HOSTS', '127.0.0.1')
    monkeypatch.delenv('UAP_MCP_ALLOW_PRIVATE', raising=False)
    with pytest.raises(WorkerError): validate_endpoint('http://127.0.0.1/mcp', [])
    monkeypatch.setenv('UAP_MCP_ALLOW_PRIVATE', 'true')
    assert validate_endpoint('http://127.0.0.1/mcp', []) == 'http://127.0.0.1/mcp'
    with pytest.raises(WorkerError): validate_endpoint('http://127.0.0.1/mcp?token=bad', [])
    _store_schema('u', [{'name': 'one'}])
    with pytest.raises(WorkerError): _store_schema('u', [{'name': 'two'}])
    assert _store_schema('u', [{'name': 'two'}], True)
