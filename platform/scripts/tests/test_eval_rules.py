"""Evaluation layer 1 (rule golden cases): pass/fail rules, engine errors, token handling, the fixed package list."""
import http.server
import importlib.util
import json
import threading
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / 'eval_rules.py'
spec = importlib.util.spec_from_file_location('eval_rules', SCRIPT)
er = importlib.util.module_from_spec(spec)
spec.loader.exec_module(er)
TOKEN = 'TEST_ONLY-fake-engine-token'


class FakeEngine(http.server.BaseHTTPRequestHandler):
    """Decides `limit` as pass when inputs.amount <= 10, fail otherwise; inputs.boom gives a 500."""
    seen = []

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        FakeEngine.seen.append((self.path, self.headers.get('X-UAP-Service-Token'), body))
        if body.get('inputs', {}).get('boom'):
            payload, status = {'error': 'engine failure'}, 500
        else:
            status = 200
            payload = {'decisions': [{'id': 'limit', 'status': 'pass' if body['inputs'].get('amount', 0) <= 10 else 'fail'},
                                     {'id': 'other', 'status': 'unknown'}]}
        raw = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass


@pytest.fixture
def engine():
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), FakeEngine)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    FakeEngine.seen.clear()
    yield er.Engine('http://127.0.0.1:%d' % server.server_address[1], TOKEN)
    server.shutdown()


def package(root: Path, name: str, tests, dmn=None) -> str:
    body = {'id': name, 'version': '1.0.0', 'rules': [{'id': 'limit'}], 'tests': tests}
    if dmn is not None:
        body['dmn'] = dmn
    (root / (name + '.json')).write_text(json.dumps(body))
    return name + '.json'


def test_cases_pass_and_fail_like_core(tmp_path, engine):
    ok = package(tmp_path, 'ok', [{'id': 'small', 'inputs': {'amount': 5}, 'expectedDecisions': {'limit': 'pass'}}], dmn={'x': 1})
    bad = package(tmp_path, 'bad', [
        {'id': 'small', 'inputs': {'amount': 5}, 'expectedDecisions': {'limit': 'pass'}},
        {'id': 'wrong', 'inputs': {'amount': 50}, 'expectedDecisions': {'limit': 'pass'}},
        {'id': 'empty', 'inputs': {'amount': 5}, 'expectedDecisions': {}},          # Core never passes an empty expectation
        {'id': 'missing', 'inputs': {'amount': 5}, 'expectedDecisions': {'absent': 'pass'}},
    ])
    report = er.run(engine, [ok, bad], tmp_path)
    assert report['passed'] is False and (report['casesPassed'], report['casesTotal']) == (2, 5)
    first, second = report['results']
    assert first['passed'] and len(first['sha256']) == 64
    assert [c['id'] for c in second['cases'] if not c['passed']] == ['wrong', 'empty', 'missing']
    assert second['cases'][1]['actual'] == {'limit': 'fail', 'other': 'unknown'}
    path, token, body = FakeEngine.seen[0]
    assert path == '/decide' and token == TOKEN and body == {'rules': [{'id': 'limit'}], 'inputs': {'amount': 5}, 'dmn': {'x': 1}}
    assert 'dmn' not in FakeEngine.seen[1][2]
    assert TOKEN not in json.dumps(report)


def test_engine_errors_and_packages_without_cases_fail(tmp_path, engine):
    broken = package(tmp_path, 'broken', [{'id': 'b', 'inputs': {'boom': True}, 'expectedDecisions': {'limit': 'pass'}}])
    empty = package(tmp_path, 'empty', [])
    report = er.run(engine, [broken, empty], tmp_path)
    assert report['passed'] is False
    assert report['results'][0]['cases'][0]['engineError']['httpStatus'] == 500
    assert report['results'][1]['passed'] is False


def test_main_needs_the_token_and_writes_the_report(tmp_path, engine, monkeypatch, capsys):
    monkeypatch.delenv('UAP_SERVICE_TOKEN', raising=False)
    with pytest.raises(SystemExit, match='UAP_SERVICE_TOKEN'):
        er.main(['--base-url', engine.base_url, '--output', str(tmp_path / 'r.json')])
    name = package(tmp_path, 'ok', [{'id': 'small', 'inputs': {'amount': 1}, 'expectedDecisions': {'limit': 'pass'}}])
    monkeypatch.setenv('UAP_SERVICE_TOKEN', TOKEN)
    report_path = tmp_path / 'out' / 'r.json'
    original = er.run
    monkeypatch.setattr(er, 'run', lambda e: original(e, [name], tmp_path))
    assert er.main(['--base-url', engine.base_url, '--output', str(report_path)]) == 0
    assert json.loads(report_path.read_text())['kind'] == 'RULE_GOLDEN_REGRESSION'
    assert 'RULE_GOLDEN_REGRESSION_PASSED: 1 packages, 1/1 cases' in capsys.readouterr().out


def test_every_checked_in_package_with_golden_cases_is_listed():
    platform = er.PLATFORM
    current = json.loads((platform / 'domains/manifest.json').read_text(encoding='utf-8'))['version']
    found = set()
    for directory in er.SEARCHED:
        for path in (platform / directory).rglob('*.json'):
            parts = path.relative_to(platform).parts
            if parts[0] == 'domains' and (len(parts) < 3 or parts[2] != current):
                continue  # earlier domain versions are kept for reference and rollback, not regressed
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
            except ValueError:
                continue
            if isinstance(data, dict) and isinstance(data.get('tests'), list) and data['tests'] and 'rules' in data:
                found.add(path.relative_to(platform).as_posix())
    assert found == set(er.PACKAGES), 'register new packages with golden cases in eval_rules.PACKAGES'
    counts = [len(json.loads((platform / p).read_text(encoding='utf-8'))['tests']) for p in er.PACKAGES]
    assert (len(counts), sum(counts)) == (17, 352)
