"""Pooled PostgreSQL connections for knowledge requests and Harness checkpoints (phase 3, 2026-12-21).

The knowledge path needs pgvector, which the CI PostgreSQL image lacks, so it is checked with a fake pool; the Harness
checkpoint pool runs against a real PostgreSQL when UAP_HARNESS_POSTGRES_DSN is set (the python-postgres CI job).
"""
import asyncio
import os
from contextlib import asynccontextmanager

import psycopg
import psycopg_pool
import pytest

from uap_worker import knowledge, state_db, telemetry
from uap_worker.common import WorkerError


class FakePool:
    created: list = []

    def __init__(self, conninfo, kwargs=None, min_size=1, max_size=1, open=True, name=None, timeout=30.0):
        self.conninfo, self.kwargs, self.max_size, self.name, self.timeout = conninfo, kwargs, max_size, name, timeout
        self.opened = 0
        self.statements: list[str] = []
        self.fail_acquire = False
        self.committed = 0
        self.rolled_back = 0
        FakePool.created.append(self)

    async def open(self, wait=False):
        self.opened += 1

    def get_stats(self):
        return {'pool_size': self.max_size, 'pool_available': 1, 'requests_waiting': 2}

    @asynccontextmanager
    async def connection(self):
        if self.fail_acquire:
            raise psycopg_pool.PoolTimeout('couldn\'t get a connection after 10.00 sec')
        pool = self

        class Connection:
            async def execute(self, sql, params=None):
                pool.statements.append(sql)
                if 'boom' in sql:
                    raise psycopg.errors.UndefinedTable('missing')

                class Cursor:
                    async def fetchall(self):
                        return []

                    async def fetchone(self):
                        return None
                return Cursor()
        try:
            yield Connection()
        except BaseException:
            self.rolled_back += 1
            raise
        else:
            self.committed += 1


@pytest.fixture
def fake_pools(monkeypatch):
    FakePool.created = []
    monkeypatch.setattr(psycopg_pool, 'AsyncConnectionPool', FakePool)
    return FakePool.created


@pytest.fixture
def knowledge_env(monkeypatch):
    for key, value in {'UAP_KNOWLEDGE_DSN': 'postgresql://knowledge_app@db.invalid:5432/uap_knowledge', 'UAP_EMBEDDING_BASE_URL': 'http://embed.invalid',
                       'UAP_EMBEDDING_MODEL': 'm', 'UAP_S3_BUCKET': 'b', 'UAP_S3_ACCESS_KEY': 'a', 'UAP_S3_SECRET_KEY': 's'}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv('UAP_KNOWLEDGE_DB_POOL_SIZE', raising=False)


async def test_one_pool_per_loop_name_and_conninfo(fake_pools):
    first = await state_db.async_pool('uap-test', 'dbname=a', 3, autocommit=True)
    assert await state_db.async_pool('uap-test', 'dbname=a', 3) is first and first.opened == 1
    assert first.max_size == 3 and first.timeout == state_db.POOL_TIMEOUT_SECONDS and first.kwargs == {'autocommit': True}
    assert await state_db.async_pool('uap-test', 'dbname=b', 3) is not first
    assert await state_db.async_pool('uap-other', 'dbname=a', 3) is not first

    other_loop = asyncio.new_event_loop()
    try:
        elsewhere = await asyncio.to_thread(other_loop.run_until_complete, state_db.async_pool('uap-test', 'dbname=a', 3))
    finally:
        other_loop.close()
    assert elsewhere is not first  # asyncio pools are bound to the loop that opened them
    assert first in state_db.async_pools()


def test_pool_size_is_validated(monkeypatch):
    monkeypatch.delenv('UAP_X_POOL', raising=False)
    assert state_db.pool_size('UAP_X_POOL', 4) == 4
    monkeypatch.setenv('UAP_X_POOL', '12')
    assert state_db.pool_size('UAP_X_POOL', 4) == 12
    for bad in ('0', '-1', 'four', '1001'):
        monkeypatch.setenv('UAP_X_POOL', bad)
        with pytest.raises(ValueError, match='UAP_X_POOL'):
            state_db.pool_size('UAP_X_POOL', 4)


async def test_knowledge_reuses_one_pool_and_creates_tables_once(fake_pools, knowledge_env, monkeypatch):
    monkeypatch.setenv('UAP_KNOWLEDGE_DB_PASSWORD', 'knowledge-test-only')
    for _ in range(3):
        async with knowledge.database() as db:
            await db.execute('SELECT 1')
    [pool] = fake_pools
    assert pool.name == 'uap-knowledge' and pool.max_size == 4 and pool.committed == 3
    assert 'password=knowledge-test-only' in pool.conninfo and 'connect_timeout=5' in pool.conninfo
    assert sum('CREATE TABLE IF NOT EXISTS uap_knowledge_documents' in s for s in pool.statements) == 1
    assert pool.statements.count('SELECT 1') == 3


async def test_knowledge_tables_are_retried_until_a_transaction_commits(fake_pools, knowledge_env):
    with pytest.raises(psycopg.Error):  # an error in the body is the caller's to map (index/search failed)
        async with knowledge.database() as db:
            await db.execute('boom')
    [pool] = fake_pools
    assert pool.rolled_back == 1
    async with knowledge.database() as db:
        await db.execute('SELECT 1')
    assert sum('CREATE TABLE IF NOT EXISTS uap_knowledge_documents' in s for s in pool.statements) == 2


async def test_knowledge_pool_timeout_is_database_unavailable(fake_pools, knowledge_env, monkeypatch):
    monkeypatch.setenv('UAP_KNOWLEDGE_DB_POOL_SIZE', '2')
    async with knowledge.database():
        pass
    [pool] = fake_pools
    assert pool.max_size == 2
    pool.fail_acquire = True
    with pytest.raises(WorkerError) as caught:
        async with knowledge.database():
            pass
    assert caught.value.code == 'KNOWLEDGE_DATABASE_UNAVAILABLE' and caught.value.status == 503


async def test_pool_metrics_are_labelled_by_pool(fake_pools):
    await state_db.async_pool('uap-knowledge', 'dbname=metrics', 5)
    assert telemetry._pool_stat('knowledge', 'size') == 5
    assert telemetry._pool_stat('knowledge', 'waiting') == 2
    if not any(getattr(p, 'name', '') == 'uap-harness' for p in state_db.async_pools()):
        assert telemetry._pool_stat('harness', 'size') != telemetry._pool_stat('harness', 'size')  # NaN: no pool yet


@pytest.mark.skipif(not os.getenv('UAP_HARNESS_POSTGRES_DSN'), reason='needs UAP_HARNESS_POSTGRES_DSN (python-postgres CI job)')
async def test_harness_checkpoints_share_a_small_pool(monkeypatch):
    import base64
    from uap_worker.harness import graph
    monkeypatch.setenv('UAP_HARNESS_DB_POOL_SIZE', '2')
    monkeypatch.setenv('UAP_SECRET_KEY', base64.b64encode(bytes(range(32))).decode('ascii'))  # checkpoint serializer

    async def turn(index):
        async with graph.checkpointer() as saver:
            config = {'configurable': {'thread_id': f'pool-check-{os.getpid()}-{index}', 'checkpoint_ns': ''}}
            assert await saver.aget_tuple(config) is None
            await asyncio.sleep(0.2)  # a turn doing model or tool work holds no checkpoint connection meanwhile
            assert await saver.aget_tuple(config) is None
            return saver.conn

    pools = await asyncio.wait_for(asyncio.gather(*(turn(i) for i in range(6))), timeout=30)
    assert len({id(p) for p in pools}) == 1  # one pool for all six concurrent turns
    assert pools[0].name == 'uap-harness' and pools[0].get_stats()['pool_size'] <= 2
