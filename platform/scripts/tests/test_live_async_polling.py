"""The live driver must observe async tasks without resubmitting intent."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

spec = importlib.util.spec_from_file_location('generic_live_async', Path(__file__).resolve().parents[2] / 'local/verify.py')
live = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live)

spec = importlib.util.spec_from_file_location('harness_live_async', Path(__file__).resolve().parents[2] / 'local/verify_harness.py')
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)


def test_polls_original_identifier_and_retains_failed_terminal_state(monkeypatch):
    driver = object.__new__(live.LiveAcceptance)
    requests = []
    replies = iter([{'id': 'original', 'status': 'RUNNING'}, {'id': 'original', 'status': 'FAILED', 'error': {'code': 'AUTHORIZATION_REVOKED'}}])
    def request(method, path):
        requests.append((method, path))
        return next(replies)
    driver.req = request
    monkeypatch.setattr(live.time, 'sleep', lambda _: None)
    result = driver.wait_run({'id': 'original', 'status': 'CREATED'})
    assert result['error']['code'] == 'AUTHORIZATION_REVOKED'
    assert requests == [('GET', '/runs/original'), ('GET', '/runs/original')]


def test_timeout_keeps_identifier_and_last_observed_receipt(monkeypatch):
    driver = object.__new__(live.LiveAcceptance)
    receipt = {'id': 'unfinished', 'status': 'RUNNING'}
    saves = []
    driver.save = lambda name, data: saves.append((name, data))
    driver.req = lambda *args: pytest.fail('No mutation or poll is issued after deadline')
    clock = iter([0, 2])
    monkeypatch.setattr(live.time, 'monotonic', lambda: next(clock))
    with pytest.raises(TimeoutError, match='unfinished'):
        driver.wait_run(receipt, timeout=1)
    assert saves == [('unfinished-poll-timeout.json', receipt)]


@pytest.mark.parametrize('status', ['COMPLETED', 'FAILED'])
def test_harness_terminal_facade_loads_authorized_run_detail_without_new_turn(status):
    driver = object.__new__(harness.HarnessAcceptance)
    driver.args = SimpleNamespace(timeout=120)
    calls = []
    raw = {'id': 'original', 'status': status, 'snapshotId': 'pinned-snapshot',
           'result': {'facts': [{'id': 'item-1', 'values': {'amount': 10}}]}}
    def request(method, path):
        calls.append((method, path))
        return raw
    driver.req = request
    result = driver.wait_run({'id': 'original', 'status': status, 'summary': 'Public task summary'})
    assert result['snapshotId'] == 'pinned-snapshot'
    assert result['result']['facts'][0]['values']['amount'] == 10
    assert result['status'] == status
    assert calls == [('GET', '/runs/original')]


def test_harness_pending_task_polls_original_run_until_terminal(monkeypatch):
    driver = object.__new__(harness.HarnessAcceptance)
    driver.args = SimpleNamespace(timeout=120)
    calls = []
    raw = {'id': 'original', 'status': 'COMPLETED', 'snapshotId': 'pinned-snapshot', 'result': {'facts': []}}
    replies = iter([{'id': 'original', 'status': 'RUNNING'}, raw])
    def request(method, path):
        calls.append((method, path))
        return next(replies)
    driver.req = request
    monkeypatch.setattr(harness.time, 'sleep', lambda _: None)
    assert driver.wait_run({'id': 'original', 'status': 'CREATED'}) == raw
    assert calls == [('GET', '/runs/original'), ('GET', '/runs/original')]
