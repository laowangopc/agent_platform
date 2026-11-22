"""TEST_ONLY workbench state on PostgreSQL: tenant isolation, run leases across Worker processes, one-time import.

Two Store objects on one root stand in for two Worker processes sharing the volume and the database. The PostgreSQL
cases run when UAP_WORKER_STATE_DSN points at a test database (see conftest.py); otherwise they skip.
"""
import os
import threading
import time

import pytest

from integration_mvp import postgres_state
from integration_mvp.store import Store

POSTGRES = pytest.mark.skipif(not os.getenv('UAP_WORKER_STATE_DSN'), reason='needs UAP_WORKER_STATE_DSN (PostgreSQL)')
SECRET = 'TEST_ONLY-import-not-a-real-token'


def metadata():
    return {'purpose': 'business', 'allowedTarget': 'https://example.invalid', 'expiryKnown': False}


def running(store, question='TEST_ONLY'):
    run = store.create_run({'question': question}, {'agent': {'id': 'test'}}, 'TEST_ONLY-owner')
    store.update_run(run['runId'], status='RUNNING')
    return run['runId']


def test_tenant_roots_are_isolated_and_keys_do_not_collide(tmp_path):
    first, second = Store(tmp_path / 'a'), Store(tmp_path / 'b')
    try:
        first.put_asset('model', 'shared-id', {'status': 'DRAFT', 'owner': 'a'})
        second.put_asset('model', 'shared-id', {'status': 'DRAFT', 'owner': 'b'})
        first.put_credential('shared-credential', metadata(), 'TEST_ONLY-a')
        second.put_credential('shared-credential', metadata(), 'TEST_ONLY-b')
        assert first.get_asset('model', 'shared-id')['version'] == second.get_asset('model', 'shared-id')['version'] == '1'
        assert [a['config']['owner'] for a in first.list_assets('model')] == ['a']
        assert [a['config']['owner'] for a in second.list_assets('model')] == ['b']
        ref = {'id': 'shared-credential', 'version': '1'}
        assert first.resolve_credential(ref, 'https://example.invalid', 'business') == 'TEST_ONLY-a'
        assert second.resolve_credential(ref, 'https://example.invalid', 'business') == 'TEST_ONLY-b'
        run_id = running(first)
        assert [r['runId'] for r in first.list_runs()] == [run_id] and second.list_runs() == []
    finally:
        first.close()
        second.close()


def test_version_text_that_is_not_a_number_is_simply_not_found(tmp_path):
    with Store(tmp_path / 'a') as store:
        store.put_asset('model', 'm', {'status': 'DRAFT'})
        for version in ('x', '1;', '٣', '-1'):
            with pytest.raises(Exception) as error:
                store.get_asset('model', 'm', version)
            assert getattr(error.value, 'code', None) == 'ASSET_NOT_FOUND'


@POSTGRES
def test_event_sequences_stay_contiguous_across_worker_processes(tmp_path):
    first = Store(tmp_path / 'tenant')
    second = Store(tmp_path / 'tenant')  # a second Worker on the same volume and database
    try:
        run_id = running(first)
        barrier = threading.Barrier(8)

        def writer(store, index):
            barrier.wait()
            for n in range(5):
                store.event(run_id, 'tool', 'OBSERVED', {'writer': index, 'n': n})
        threads = [threading.Thread(target=writer, args=(first if i % 2 else second, i)) for i in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        sequences = [event['seq'] for event in first.events(run_id)]
        assert sequences == list(range(1, len(sequences) + 1)) and len(sequences) == 2 + 40
    finally:
        first.close()
        second.close()


@POSTGRES
def test_live_runs_survive_another_worker_starting_and_expired_ones_are_recovered(tmp_path, monkeypatch):
    monkeypatch.setenv('UAP_WORKBENCH_RUN_LEASE_SECONDS', '2')
    owner = Store(tmp_path / 'tenant')
    run_id = running(owner)
    span = owner.start_span(run_id, 'model', {'question': 'TEST_ONLY'})
    time.sleep(2.5)  # longer than the lease: only the owner's heartbeat keeps it
    other = Store(tmp_path / 'tenant')  # starts up and runs recovery
    try:
        other._recover()
        assert other.get_run(run_id)['status'] == 'RUNNING'
        owner.close()  # the owner's process ends without finishing the run: its lease is no longer renewed
        time.sleep(2.5)
        other._recover()
        recovered = other.get_run(run_id)
        assert recovered['status'] == 'UNKNOWN' and recovered['error']['code'] == 'PROCESS_INTERRUPTED'
        assert [s['status'] for s in other.spans(run_id) if s['spanId'] == span] == ['INCOMPLETE']
        assert [e['eventType'] for e in other.events(run_id)][-1] == 'RECOVERED_UNKNOWN'
        with other._lock:
            lease = other._db.execute('SELECT owner_instance, lease_until FROM runs WHERE id=?', (run_id,)).fetchone()
        assert tuple(lease) == (None, None)  # settled: nothing left to recover
        other._recover()
        assert [e['eventType'] for e in other.events(run_id)].count('RECOVERED_UNKNOWN') == 1
    finally:
        owner.close()
        other.close()


@POSTGRES
def test_finished_runs_release_their_lease(tmp_path, monkeypatch):
    monkeypatch.setenv('UAP_WORKBENCH_RUN_LEASE_SECONDS', '30')
    with Store(tmp_path / 'tenant') as store:
        run_id = running(store)
        span = store.start_span(run_id, 'model', {'question': 'TEST_ONLY'})
        store.update_run(run_id, status='SUCCEEDED')
        with store._lock:
            assert store._db.execute('SELECT owner_instance FROM runs WHERE id=?', (run_id,)).fetchone()[0] == store._owner
        store.finish_span(run_id, span, 'SUCCEEDED', output={'ok': True})  # the last open node closes
        with store._lock:
            assert tuple(store._db.execute('SELECT owner_instance, lease_until FROM runs WHERE id=?', (run_id,)).fetchone()) == (None, None)


@POSTGRES
def test_existing_sqlite_workbench_is_imported_once(tmp_path, monkeypatch):
    dsn = os.environ['UAP_WORKER_STATE_DSN']
    root = tmp_path / 'tenant'
    # 1. An earlier release kept this tenant in state.sqlite3.
    monkeypatch.delenv('UAP_WORKER_STATE_DSN')
    with Store(root) as legacy:
        for index in range(5):
            legacy.put_asset('model', 'm%d' % index, {'status': 'DRAFT'})
        legacy.put_asset('model', 'm0', {'status': 'DRAFT', 'revision': 2})
        legacy.put_credential('vault', metadata(), SECRET)
        finished = legacy.create_run({'question': 'TEST_ONLY done'}, {'agent': {'id': 'test'}}, 'TEST_ONLY-owner')
        legacy.update_run(finished['runId'], status='SUCCEEDED')
        interrupted = running(legacy, 'TEST_ONLY interrupted')
        legacy.add_open_audit({'auditId': 'before-upgrade'})
        first_page = legacy.asset_page_candidates(['model'], limit=2)
        cursor = first_page[-1][0]
        second_page = [asset['id'] for _, asset in legacy.asset_page_candidates(['model'], before=cursor, limit=10)]
        with legacy._lock:
            audit_max = legacy._db.execute('SELECT MAX(id) FROM audit').fetchone()[0]
    assert not postgres_state.existing_schema(root)
    # 2. The upgraded Worker opens it on PostgreSQL. The interrupted run's process is gone: recovered as UNKNOWN.
    monkeypatch.setenv('UAP_WORKER_STATE_DSN', dsn)
    from uap_worker import state_db
    state_db.reset_for_tests()
    with Store(root) as store:
        schema = postgres_state.existing_schema(root)
        assert schema and store._db.schema == schema
        # A paging cursor handed out before the upgrade still continues at the same place.
        assert [asset['id'] for _, asset in store.asset_page_candidates(['model'], before=cursor, limit=10)] == second_page
        assert store.get_asset('model', 'm0')['version'] == '2'
        assert store.put_asset('model', 'm0', {'status': 'DRAFT'})['version'] == '3'
        # Ciphertext, nonce, tag and the version bound into the AES-GCM data moved unchanged.
        assert store.resolve_credential({'id': 'vault', 'version': '1'}, 'https://example.invalid', 'business') == SECRET
        assert SECRET not in str(store.safe({'text': 'echo ' + SECRET}))
        assert store.get_run(finished['runId'])['status'] == 'SUCCEEDED'
        assert store.get_run(interrupted)['status'] == 'UNKNOWN'
        assert [e['eventType'] for e in store.events(interrupted)][-1] == 'RECOVERED_UNKNOWN'
        store.add_open_audit({'auditId': 'after-upgrade'})
        with store._lock:
            assert store._db.execute('SELECT MAX(id) FROM audit').fetchone()[0] > audit_max
            record = store._db.execute('SELECT source, rows FROM worker_state_imports WHERE store=?',
                                       ('workbench:' + schema,)).fetchone()
        assert record['source'].endswith('state.sqlite3') and record['rows'] > 0
        assert {item['auditId'] for item in store.list_open_audit()} == {'before-upgrade', 'after-upgrade'}
    # 3. Opening again imports nothing more; the SQLite file stays in place.
    state_db.reset_for_tests()
    with Store(root) as again:
        assert len(again.list_assets('model')) == 7
        assert [e['eventType'] for e in again.events(interrupted)].count('RECOVERED_UNKNOWN') == 1
    assert (root / 'state.sqlite3').is_file()
