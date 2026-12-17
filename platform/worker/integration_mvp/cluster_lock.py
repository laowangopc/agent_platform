"""Admission locks that hold across Worker processes.

Admission checks (duplicate request numbers, one pending turn per conversation, protocol task identifiers) read the
tenant's runs and then create one, in separate transactions. Inside one process an `asyncio.Lock` made that safe; with
several Worker replicas on the same PostgreSQL the check of one replica could miss the run another is creating. On
PostgreSQL this lock therefore also holds a session advisory lock on the tenant schema and the lock name, on a
connection of its own (never one of the pool's: a pool exhausted by lock holders would block their own writes).
SQLite (one process per tenant file) keeps the in-process lock alone.
"""
from __future__ import annotations

import asyncio
import threading


class AdmissionLock:
    """`async with lock:` - one holder per tenant and name, across every Worker process of the deployment."""

    def __init__(self, store, name: str):
        self._store, self._name = store, name
        self._local = asyncio.Lock()
        self._connection = None
        self._connection_lock = threading.Lock()

    def _key(self) -> int | None:
        if not getattr(self._store, '_pg', False):
            return None
        from uap_worker.state_db import advisory_key
        return advisory_key('workbench-admission:' + self._store._db.schema + ':' + self._name)

    def _acquire(self, key: int) -> None:
        with self._connection_lock:
            connection = self._connection
            if connection is None or connection.closed or connection.broken:
                from uap_worker.state_db import _postgres_connect
                connection = self._connection = _postgres_connect()
            try:
                connection.execute('SELECT pg_advisory_lock(%s)', (key,))
            except Exception:
                self._discard()
                raise

    def _release(self, key: int) -> None:
        with self._connection_lock:
            connection = self._connection
            if connection is None:
                return
            try:
                connection.execute('SELECT pg_advisory_unlock(%s)', (key,))
            except Exception:  # noqa: BLE001 - a lost session has already released its advisory locks
                self._discard()

    def _discard(self) -> None:
        connection, self._connection = self._connection, None
        if connection is not None:
            try:
                connection.close()
            except Exception:  # noqa: BLE001
                pass

    async def __aenter__(self):
        await self._local.acquire()
        key = self._key()
        if key is None:
            return self
        attempt = asyncio.ensure_future(asyncio.to_thread(self._acquire, key))
        try:
            await asyncio.shield(attempt)
        except asyncio.CancelledError:
            # The thread may still obtain the lock after this task was cancelled: give it back when it does.
            def settle(done):
                try:
                    if not done.cancelled() and done.exception() is None:
                        self._release(key)
                finally:
                    self._local.release()
            attempt.add_done_callback(settle)
            raise
        except BaseException:
            self._local.release()
            raise
        return self

    async def __aexit__(self, *exc_info):
        key = self._key()
        try:
            if key is not None:
                await asyncio.shield(asyncio.to_thread(self._release, key))
        finally:
            self._local.release()
        return False

    def close(self) -> None:
        with self._connection_lock:
            self._discard()
