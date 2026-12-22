"""Recommendation tool gates live in the shared Worker state store: one claim per run and stage across processes and hosts.

The PostgreSQL cases run when UAP_WORKER_STATE_DSN points at a test database (see conftest.py); otherwise they skip.
"""
import asyncio
import os
import threading

import pytest

from uap_worker import state_db, tool_gates
from uap_worker.common import WorkerError

POSTGRES = pytest.mark.skipif(not os.getenv('UAP_WORKER_STATE_DSN'), reason='needs UAP_WORKER_STATE_DSN (PostgreSQL)')


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv('UAP_WORKER_DATA', str(tmp_path))
    monkeypatch.setenv('UAP_RELEASE_MODE', 'local')  # receipts stored as local plaintext, as in the recommendation tests
    monkeypatch.delenv('UAP_SECRET_KEY', raising=False)
    state_db.reset_for_tests()
    return tmp_path


def context(run='run-1'):
    return {'tenantId': 'tenant', 'subject': 'subject', 'runId': run, 'packageId': 'pkg', 'version': '1.1.7',
            'packageDigest': 'a' * 64, 'snapshotId': 's1', 'snapshotDigest': 'b' * 64}


ARGS = {'customer': 'TEST_ONLY'}


def test_same_stage_runs_once_across_concurrent_workers(data):
    # Eight callers (standing in for Worker processes on different hosts) race for the same run and stage.
    calls, outcomes, release = [], [], threading.Event()
    started = threading.Barrier(8)

    async def operation():
        calls.append(1)
        await asyncio.to_thread(release.wait, 10)
        return {'prepared': True}

    def caller():
        started.wait()
        try:
            outcomes.append(asyncio.run(tool_gates.execute(context(), ARGS, 'prepare', operation)))
        except WorkerError as error:
            outcomes.append(error.code)
            if len(outcomes) == 7:
                release.set()

    threads = [threading.Thread(target=caller) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert len(calls) == 1
    assert sorted(map(str, outcomes)) == sorted(["{'prepared': True}"] + ['TOOL_GATE_UNCONFIRMED'] * 7)
    # Afterwards every caller gets the recorded receipt without running the tool again.
    assert asyncio.run(tool_gates.execute(context(), ARGS, 'prepare', operation)) == {'prepared': True} and len(calls) == 1
    assert tool_gates.load(context(), ARGS, 'prepare') == {'prepared': True}


def test_failed_stage_is_not_rerun_blindly(data):
    async def broken():
        raise RuntimeError('tool down')

    with pytest.raises(RuntimeError):
        asyncio.run(tool_gates.execute(context(), ARGS, 'prepare', broken))
    with pytest.raises(WorkerError) as error:
        asyncio.run(tool_gates.execute(context(), ARGS, 'prepare', broken))
    assert error.value.code == 'TOOL_GATE_UNCONFIRMED'


@POSTGRES
def test_existing_sqlite_gates_are_imported_once(data, monkeypatch):
    dsn = os.environ['UAP_WORKER_STATE_DSN']

    async def prepare():
        return {'prepared': 'legacy'}

    # 1. An earlier release kept the gates in tool-gates.sqlite3.
    monkeypatch.delenv('UAP_WORKER_STATE_DSN')
    assert asyncio.run(tool_gates.execute(context('legacy'), ARGS, 'prepare', prepare)) == {'prepared': 'legacy'}
    # 2. The upgraded Worker on PostgreSQL finds the receipt: the stage is not run again and the next stage may start.
    monkeypatch.setenv('UAP_WORKER_STATE_DSN', dsn)
    state_db.reset_for_tests()

    async def must_not_run():
        raise AssertionError('imported receipt was ignored')

    assert asyncio.run(tool_gates.execute(context('legacy'), ARGS, 'prepare', must_not_run)) == {'prepared': 'legacy'}

    async def validate():
        return {'validated': True}

    assert asyncio.run(tool_gates.execute(context('legacy'), ARGS, 'validate', validate)) == {'validated': True}
    with state_db.transaction(tool_gates.STORE) as db:
        record = db.execute('SELECT source, rows FROM worker_state_imports WHERE store=?', (tool_gates.STORE.name,)).fetchone()
    assert record['rows'] == 1 and record['source'].endswith('tool-gates.sqlite3')
    # 3. A restart (or another host) imports nothing more; the SQLite file is left in place.
    state_db.reset_for_tests()
    with state_db.transaction(tool_gates.STORE) as db:
        assert db.execute('SELECT COUNT(*) FROM gates').fetchone()[0] == 2
    assert (data / 'tool-gates.sqlite3').is_file()
