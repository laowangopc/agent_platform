"""TEST_ONLY several Worker replicas on one PostgreSQL: cancel across processes, admission checks across processes,
call-node durations across processes.

Two apps (or two Stores) on the same tenant root stand in for two Worker replicas sharing the volume and the database.
These cases need UAP_WORKER_STATE_DSN (see conftest.py); on SQLite a tenant has a single process and they skip.
"""
import asyncio
import os
import threading
import time

import httpx
import pytest

from integration_mvp.app import create_app
from integration_mvp.store import Store

POSTGRES = pytest.mark.skipif(not os.getenv('UAP_WORKER_STATE_DSN'), reason='needs UAP_WORKER_STATE_DSN (PostgreSQL)')
ADMIN = 'TEST_ONLY-replica-admin-' + 'a' * 40
CALLER = 'TEST_ONLY-replica-caller-' + 'b' * 40


def open_caller(store):
    key = store.put_credential('caller-key', {'purpose': 'platform', 'allowedTarget': 'http://testserver'}, CALLER)
    store.put_asset('caller', 'owner', {'status': 'AVAILABLE', 'agents': ['agent'], 'capabilities': ['agent:chat'],
                                        'waitSeconds': 0, 'credentialRef': {'id': key['id'], 'version': key['version']}})
    store.put_asset('agent', 'agent', {'status': 'AVAILABLE'})


def bind(app, monkeypatch):
    store = app.state.store
    monkeypatch.setattr(app.state.engine, 'resolve_binding', lambda *_: {'agent': store.get_asset('agent', 'agent')})


def client(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver')


@POSTGRES
@pytest.mark.asyncio
async def test_cancel_that_reaches_another_replica_stops_the_run_on_its_owner(tmp_path, monkeypatch):
    monkeypatch.setenv('UAP_WORKBENCH_RUN_LEASE_SECONDS', '30')
    owner, other = create_app(tmp_path / 'r', ADMIN), create_app(tmp_path / 'r', ADMIN)
    open_caller(owner.state.store)
    bind(owner, monkeypatch)
    entered, cleaned = asyncio.Event(), asyncio.Event()

    async def execute(rid):
        owner.state.store.update_run(rid, status='RUNNING')
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            cleaned.set()
    monkeypatch.setattr(owner.state.engine, 'execute', execute)
    try:
        async with client(owner) as first, client(other) as second:
            response = await first.post('/api/open/v1/agent/chat', headers={'Authorization': 'Bearer ' + CALLER},
                                        json={'agent': 'agent', 'question': 'TEST_ONLY'})
            assert response.status_code == 202
            await asyncio.wait_for(entered.wait(), 2)
            rid = response.json()['runId']
            started = time.monotonic()
            canceled = await second.post('/api/admin/runs/' + rid + '/cancel', headers={'Authorization': 'Bearer ' + ADMIN})
            assert canceled.status_code == 200
            body = canceled.json()
            assert body['status'] == 'CANCELED' and body['error']['code'] == 'RUN_CANCELED'
            assert body['cancellation']['cleanupCompleted'] is True and cleaned.is_set()
            assert time.monotonic() - started < 10  # the owner polls about once a second, well within the 15 s bound
            with other.state.store._lock:
                row = other.state.store._db.execute(
                    'SELECT owner_instance, cancel_requested_at FROM runs WHERE id=?', (rid,)).fetchone()
            assert tuple(row) == (None, None)  # settled: lease released and the request cleared
    finally:
        owner.state.store.close()
        other.state.store.close()


@POSTGRES
def test_cancel_request_is_recorded_only_for_a_live_owner_elsewhere(tmp_path, monkeypatch):
    monkeypatch.setenv('UAP_WORKBENCH_RUN_LEASE_SECONDS', '30')
    owner, other = Store(tmp_path / 'r'), Store(tmp_path / 'r')
    try:
        run = owner.create_run({'question': 'TEST_ONLY'}, {'agent': {'id': 'test'}}, 'TEST_ONLY-owner')
        rid = run['runId']
        owner.update_run(rid, status='RUNNING')
        owner.start_span(rid, 'model', {'question': 'TEST_ONLY'})  # the owner holds the lease
        assert owner.request_cancel(rid) is False  # its own run: cancelled locally, never through the database
        assert other.cancel_requests() == [] and owner.cancel_requests() == []
        assert other.request_cancel(rid) is True
        assert owner.cancel_requests() == [rid] and other.cancel_requests() == []
        with owner._lock:  # the owner's lease runs out (process gone): nothing to ask any more
            owner._db.execute('UPDATE runs SET lease_until=0, cancel_requested_at=NULL WHERE id=?', (rid,))
        assert other.request_cancel(rid) is False
    finally:
        owner.close()
        other.close()


@POSTGRES
def test_call_node_finished_by_another_replica_keeps_its_duration(tmp_path, monkeypatch):
    monkeypatch.setenv('UAP_WORKBENCH_RUN_LEASE_SECONDS', '30')
    first, second = Store(tmp_path / 'r'), Store(tmp_path / 'r')
    try:
        run = first.create_run({'question': 'TEST_ONLY'}, {'agent': {'id': 'test'}}, 'TEST_ONLY-owner')
        first.update_run(run['runId'], status='RUNNING')
        span = first.start_span(run['runId'], 'model', {'question': 'TEST_ONLY'})
        time.sleep(0.3)
        finished = second.finish_span(run['runId'], span, 'SUCCEEDED', output={'ok': True})
        assert finished['durationMs'] is not None and 250 <= finished['durationMs'] < 10_000
        local = first.start_span(run['runId'], 'model', {'question': 'TEST_ONLY'})
        assert first.finish_span(run['runId'], local, 'SUCCEEDED', output={'ok': True})['durationMs'] < 10_000
    finally:
        first.close()
        second.close()


@POSTGRES
def test_same_request_number_on_two_replicas_creates_one_run(tmp_path, monkeypatch):
    monkeypatch.setenv('UAP_WORKBENCH_RUN_LEASE_SECONDS', '30')
    apps = [create_app(tmp_path / 'r', ADMIN), create_app(tmp_path / 'r', ADMIN)]
    open_caller(apps[0].state.store)
    for app in apps:
        bind(app, monkeypatch)
        store = app.state.store

        async def finish(rid, store=store):
            store.update_run(rid, status='SUCCEEDED', result={'answer': 'TEST_ONLY'})
        monkeypatch.setattr(app.state.engine, 'execute', finish)
        original = store.list_runs

        def slow_list_runs(*args, original=original, **kwargs):
            runs = original(*args, **kwargs)
            time.sleep(0.4)  # widen the window between the duplicate check and creating the run
            return runs
        monkeypatch.setattr(store, 'list_runs', slow_list_runs)
    start, results = threading.Barrier(2), [None, None]

    def submit(index):
        async def post():
            async with client(apps[index]) as http:
                start.wait()
                response = await http.post('/api/open/v1/agent/chat', headers={'Authorization': 'Bearer ' + CALLER},
                                           json={'agent': 'agent', 'question': 'TEST_ONLY 本次请求编号：dup-1'})
                results[index] = (response.status_code, response.json().get('runId'))
        asyncio.run(post())
    threads = [threading.Thread(target=submit, args=(index,)) for index in range(2)]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        assert all(result is not None and result[0] in {200, 202} for result in results), results
        assert results[0][1] == results[1][1]
        assert len(Store.list_runs(apps[0].state.store)) == 1
    finally:
        for app in apps:
            app.state.store.close()
