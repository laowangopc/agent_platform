"""Worker state layer: one behaviour on SQLite and PostgreSQL, safe under concurrent writers, one-time import.

The PostgreSQL cases run when UAP_WORKER_STATE_DSN points at a test database (see conftest.py); otherwise they skip.
"""
import os
import threading

import pytest

from uap_worker import collaboration_gateway, state_db
from uap_worker.common import WorkerError
from uap_worker.harness import store as journal

POSTGRES = pytest.mark.skipif(not os.getenv('UAP_WORKER_STATE_DSN'), reason='needs UAP_WORKER_STATE_DSN (PostgreSQL)')


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv('UAP_WORKER_DATA', str(tmp_path))
    state_db.reset_for_tests()
    return tmp_path


def context(run='run-1'):
    return {'tenantId': 'tenant', 'subject': 'subject', 'runId': run, 'snapshotId': 's1', 'snapshotDigest': 'b' * 64}


def body(run='run-1'):
    return {'context': context(run), 'package': {'id': 'p', 'version': '1'}, 'objects': []}


def test_rows_read_by_position_and_by_name(data):
    with state_db.transaction(collaboration_gateway.STORE, lock='x') as db:
        db.execute('INSERT INTO calls (run_id,calls) VALUES (?,?)', ('r', 3))
        row = db.execute('SELECT run_id, calls FROM calls').fetchone()
    assert row[0] == 'r' and row['calls'] == 3 and dict(row) == {'run_id': 'r', 'calls': 3} and tuple(row) == ('r', 3)


def test_budget_holds_under_concurrent_callers(data):
    # 70 concurrent reservations against the fixed 60-call limit: exactly 60 succeed on either backend.
    outcomes, barrier = [], threading.Barrier(10)

    def worker():
        barrier.wait()
        for _ in range(7):
            try:
                collaboration_gateway.reserve({'runId': 'budget-run'})
                outcomes.append(True)
            except WorkerError:
                outcomes.append(False)
    threads = [threading.Thread(target=worker) for _ in range(10)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert outcomes.count(True) == 60 and outcomes.count(False) == 10


def test_only_one_concurrent_owner_takes_a_lease(data):
    journal.register(body())
    won, barrier = [], threading.Barrier(8)

    def contender():
        barrier.wait()
        try:
            won.append(journal.acquire(context()))
        except WorkerError as error:
            assert error.code == 'HARNESS_BUSY'
    threads = [threading.Thread(target=contender) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(won) == 1


def test_event_cursor_misses_nothing_under_concurrent_writers(data):
    journal.register(body())
    seen, done = [], threading.Event()

    def writer(index):
        for n in range(20):
            journal.event(context(), 'step', 'node', {'writer': index, 'n': n})

    def poller():
        cursor = 0
        while True:
            page = journal.events(context(), cursor)
            seen.extend((e['data']['writer'], e['data']['n']) for e in page['events'])
            cursor = page['nextCursor']
            if done.is_set() and not page['events']:
                break
    reader = threading.Thread(target=poller)
    reader.start()
    writers = [threading.Thread(target=writer, args=(i,)) for i in range(4)]
    [t.start() for t in writers]
    [t.join() for t in writers]
    done.set()
    reader.join()
    assert sorted(seen) == sorted((i, n) for i in range(4) for n in range(20))


@POSTGRES
def test_existing_sqlite_state_is_imported_once(data, monkeypatch):
    dsn = os.environ['UAP_WORKER_STATE_DSN']
    # 1. An earlier release wrote the journal to SQLite.
    monkeypatch.delenv('UAP_WORKER_STATE_DSN')
    journal.register(body('legacy-run'))
    for n in range(3):
        journal.event(context('legacy-run'), 'step', 'node', {'n': n})
    # 2. The upgraded Worker opens the same store on PostgreSQL: rows arrive once, sequences continue after them.
    monkeypatch.setenv('UAP_WORKER_STATE_DSN', dsn)
    state_db.reset_for_tests()
    assert [e['data']['n'] for e in journal.events(context('legacy-run'))['events']] == [0, 1, 2]
    journal.event(context('legacy-run'), 'step', 'node', {'n': 3})
    sequences = [e['seq'] for e in journal.events(context('legacy-run'))['events']]
    assert sequences == sorted(sequences) and len(set(sequences)) == 4
    with state_db.transaction(journal.STORE) as db:
        record = db.execute('SELECT source, rows FROM worker_state_imports WHERE store=?', (journal.STORE.name,)).fetchone()
    assert record['rows'] == 4 and record['source'].endswith('harness-journal.sqlite3')  # 1 run + 3 events
    # 3. Opening again (another process, a restart) imports nothing more.
    state_db.reset_for_tests()
    assert len(journal.events(context('legacy-run'))['events']) == 4
    assert (data / 'harness-journal.sqlite3').is_file()  # the SQLite file is left in place
