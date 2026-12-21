"""TEST_ONLY: the product channel comparison against a loopback stand-in for both APIs (no platform, no model)."""
import hashlib
import importlib.util
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading
from urllib.parse import urlsplit, parse_qs

import pytest

spec = importlib.util.spec_from_file_location('product_channel_compare', Path(__file__).resolve().parents[1] / 'product_channel_compare.py')
compare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compare)

FILE = b'{"requirement":"TEST_ONLY"}'
SHA = hashlib.sha256(FILE).hexdigest()


@pytest.fixture
def server():
    state = {'seen': [], 'tamper': False, 'newStatus': 'SUCCEEDED'}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, status, body, headers=None):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            for key, value in (headers or {'Content-Type': 'application/json'}).items():
                self.send_header(key, value)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def file(self):
            body = FILE + (b' ' if state['tamper'] else b'')
            self.send(200, body, {'Content-Type': 'application/json', 'X-Content-SHA256': SHA})

        def do_GET(self):
            state['seen'].append(('GET', self.path, self.headers.get('Authorization'), self.headers.get('X-UAP-Channel')))
            path = urlsplit(self.path)
            if path.path == '/open/report/download' and parse_qs(path.query)['file'] == ['f1']:
                return self.file()
            if path.path == '/open/agent/runs/run-old':
                return self.send(200, {'runId': 'run-old', 'status': 'SUCCEEDED', 'answer': 'A',
                                       'reportFiles': [{'file': 'f1', 'fileName': 'requirements.json', 'kind': 'json', 'sha256': SHA, 'bytes': len(FILE)}]})
            if path.path == '/v1/sessions/ses-1':
                return self.send(200, self.session(False))
            if path.path == '/v1/runs/run-new/files/f2':
                return self.file()
            self.send(404, {'code': 'NOT_FOUND'})

        def session(self, busy):
            message = {'role': 'assistant', 'runId': 'run-new', 'status': 'RUNNING' if busy else state['newStatus'],
                       'decision': {'answer': 'B', 'reportFiles': [{'file': 'f2', 'fileName': 'requirements.json', 'kind': 'json',
                                                                    'sha256': SHA, 'bytes': len(FILE), 'downloadPath': '/api/v1/runs/run-new/files/f2'}]}}
            return {'id': 'ses-1', 'revision': 2, 'busy': busy, 'messages': [{'role': 'user'}, message]}

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            state['seen'].append(('POST', self.path, self.headers.get('Authorization'), self.headers.get('X-UAP-Channel'), body))
            if self.path == '/open/agent/chat':
                return self.send(202, {'runId': 'run-old', 'status': 'RUNNING'})
            if self.path == '/v1/sessions':
                return self.send(200, {'id': 'ses-1', 'revision': 1})
            if self.path == '/v1/sessions/ses-1/turns':
                return self.send(200, self.session(True))
            self.send(404, {'code': 'NOT_FOUND'})

    httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f'http://127.0.0.1:{httpd.server_address[1]}'
    yield base, state
    httpd.shutdown()


def clients(base):
    return (compare.Http(base + '/open', 'TEST_ONLY_business'),
            compare.Http(base + '/v1', 'TEST_ONLY_channel', {'X-UAP-Channel': 'product-studio'}))


def test_matching_contract_with_different_generations(server, monkeypatch):
    base, state = server
    monkeypatch.setattr(compare.time, 'sleep', lambda _: None)
    report = compare.compare(*clients(base), 'product-requirements-agent', '需求', wait=5)
    assert report['contractMatches'] is True and report['answerIdentical'] is False and report['differences'] == []
    assert all(f['matchesDeclared'] for side in ('old', 'new') for f in report[side]['files'])
    sessions = [entry for entry in state['seen'] if entry[1] == '/v1/sessions']
    assert sessions[0][4]['agentKey'] == 'product:product-requirements-agent' and sessions[0][3] == 'product-studio'
    turn = next(entry for entry in state['seen'] if entry[1] == '/v1/sessions/ses-1/turns')
    assert turn[4]['expectedRevision'] == 1 and turn[4]['prompt'] == '需求'
    assert {entry[2] for entry in state['seen'] if entry[1].startswith('/open')} == {'Bearer TEST_ONLY_business'}
    assert {entry[2] for entry in state['seen'] if entry[1].startswith('/v1')} == {'Bearer TEST_ONLY_channel'}
    assert 'TEST_ONLY_' not in json.dumps(report)


def test_status_and_digest_differences_are_reported(server, monkeypatch):
    base, state = server
    monkeypatch.setattr(compare.time, 'sleep', lambda _: None)
    state['tamper'], state['newStatus'] = True, 'FAILED'
    report = compare.compare(*clients(base), 'product-requirements-agent', '需求', wait=5)
    fields = {d['field'] for d in report['differences']}
    assert report['contractMatches'] is False and {'status', 'old.downloadDigest', 'new.downloadDigest'} <= fields


def test_cli_refuses_to_overwrite_and_never_prints_tokens(server, tmp_path, monkeypatch, capsys):
    base, _ = server
    monkeypatch.setattr(compare.time, 'sleep', lambda _: None)
    for name, value in (('business', 'TEST_ONLY_business'), ('channel', 'TEST_ONLY_channel'), ('question', '需求')):
        (tmp_path / name).write_text(value, encoding='utf-8')
    args = ['--open-base', base + '/open', '--v1-base', base + '/v1', '--business-token-file', str(tmp_path / 'business'),
            '--channel-token-file', str(tmp_path / 'channel'), '--agent', 'product-requirements-agent',
            '--question-file', str(tmp_path / 'question'), '--wait-seconds', '5', '--output', str(tmp_path / 'report.json')]
    assert compare.main(args) == 0
    assert 'TEST_ONLY_' not in capsys.readouterr().out + (tmp_path / 'report.json').read_text('utf-8')
    with pytest.raises(SystemExit):
        compare.main(args)
