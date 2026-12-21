"""Worker platform state: PostgreSQL in the Compose delivery, SQLite files for local development and unit tests.

Every store declares its tables once (`Store`) and runs its SQL through `transaction()`. SQL is written in the subset
both databases accept (`?` placeholders, `ON CONFLICT ... DO NOTHING/DO UPDATE`, `RETURNING`); only table DDL differs.

  UAP_WORKER_STATE_DSN       postgresql://worker_app@postgres:5432/uap_worker  (unset: SQLite under UAP_WORKER_DATA)
  UAP_WORKER_DB_PASSWORD     password for that role, normally from the Docker secret file

`transaction(store, lock=key)` keeps the single-writer semantics the SQLite code relied on: SQLite takes the database
write lock (BEGIN IMMEDIATE); PostgreSQL takes a transaction-scoped advisory lock on `key`, so writers of the same key
serialize across processes and hosts while unrelated keys proceed in parallel.

When a store first opens on PostgreSQL and its tables are empty, rows from the store's existing SQLite file (if the
Worker volume still has one) are imported once; the SQLite file is left in place. See `state_import`.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
import sqlite3
import threading
import weakref
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator

from .common import state_path

SCHEMA_LOCK = 'uap-worker-state-schema'


class Row:
    """A result row usable as row[0], row['column'], tuple(row) and dict(row) on both backends (like sqlite3.Row)."""
    __slots__ = ('_values', '_index')

    def __init__(self, index: dict, values):
        self._values, self._index = tuple(values), index

    def __getitem__(self, key):
        return self._values[self._index[key]] if isinstance(key, str) else self._values[key]

    def keys(self):
        return list(self._index)

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)

    def __eq__(self, other):
        return tuple(self) == tuple(other)

    def __repr__(self):
        return 'Row(' + repr(dict(zip(self._index, self._values))) + ')'


class Cursor:
    def __init__(self, cursor):
        self._cursor = cursor
        self._index = {item[0]: position for position, item in enumerate(cursor.description or ())}

    @property
    def rowcount(self):
        return self._cursor.rowcount

    def fetchone(self):
        value = self._cursor.fetchone()
        return None if value is None else Row(self._index, value)

    def fetchall(self):
        return [Row(self._index, value) for value in self._cursor.fetchall()]

    def __iter__(self):
        return iter(self.fetchall())


class Connection:
    """One transaction on one backend."""

    def __init__(self, raw, kind: str):
        self.raw, self.kind = raw, kind

    def execute(self, sql: str, parameters=()) -> Cursor:
        if self.kind == 'postgres':
            sql = sql.replace('%', '%%').replace('?', '%s')
            cursor = self.raw.cursor()
            cursor.execute(sql, tuple(parameters))
            return Cursor(cursor)
        return Cursor(self.raw.execute(sql, tuple(parameters)))

    def now(self) -> float:
        """Epoch seconds from the database clock (PostgreSQL), so leases do not depend on each host's clock."""
        if self.kind == 'postgres':
            return float(self.raw.execute('SELECT EXTRACT(EPOCH FROM clock_timestamp())').fetchone()[0])
        import time
        return time.time()

    def lock(self, key: str) -> None:
        """Serialize writers of `key` until the transaction ends (SQLite: already serialized by BEGIN IMMEDIATE)."""
        if self.kind == 'postgres':
            self.raw.execute('SELECT pg_advisory_xact_lock(%s)', (advisory_key(key),))


def advisory_key(key: str) -> int:
    return int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], 'big', signed=True)


@dataclass
class Store:
    """A named set of tables. `sqlite_file` is relative to UAP_WORKER_DATA unless `sqlite_path` resolves it."""
    name: str
    sqlite_file: str
    sqlite_schema: list[str]
    postgres_schema: list[str]
    tables: list[str]
    identity_columns: dict[str, str] = field(default_factory=dict)  # table -> column with a generated sequence
    rowid_columns: dict[str, str] = field(default_factory=dict)  # table -> column that receives the SQLite rowid on import
    schema: str | None = None  # PostgreSQL schema of this store (one per workbench tenant); None: the public schema
    sqlite_path: Callable[..., Path] | None = None
    import_sources: Callable[[], list[Path]] | None = None  # existing SQLite files to import (default: the one file)
    after_import: Callable[[object], None] | None = None  # runs on the raw connection after rows were imported

    def path(self, *args) -> Path:
        return self.sqlite_path(*args) if self.sqlite_path else Path(state_path(self.sqlite_file))

    def sources(self) -> list[Path]:
        if self.import_sources is not None:
            return [path for path in self.import_sources() if path.is_file()]
        if not os.getenv('UAP_WORKER_DATA'):
            return []
        try:
            path = self.path()
        except Exception:
            return []
        return [path] if path.is_file() else []


def backend() -> str:
    return 'postgres' if os.getenv('UAP_WORKER_STATE_DSN') else 'sqlite'


_ready: set[tuple] = set()
_ready_lock = threading.Lock()


def _conninfo() -> str:
    from psycopg.conninfo import make_conninfo
    return make_conninfo(os.environ['UAP_WORKER_STATE_DSN'], password=os.getenv('UAP_WORKER_DB_PASSWORD') or None, connect_timeout=10)


def _postgres_connect():
    """A dedicated connection (maintenance, import, tests). Autocommit: transactions are explicit blocks."""
    import psycopg
    return psycopg.connect(_conninfo(), autocommit=True)


_pools: dict[str, object] = {}
_pool_lock = threading.Lock()


def pool():
    """The process's PostgreSQL connection pool (autocommit connections; size UAP_WORKER_DB_POOL_SIZE, default 10)."""
    info = _conninfo()
    with _pool_lock:
        current = _pools.get(info)
        if current is None:
            from psycopg_pool import ConnectionPool
            current = ConnectionPool(info, kwargs={'autocommit': True}, min_size=1,
                                     max_size=int(os.getenv('UAP_WORKER_DB_POOL_SIZE', '10')), open=True, name='uap-worker-state')
            _pools[info] = current
        return current


_async_pools: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[tuple, object]] = weakref.WeakKeyDictionary()
POOL_TIMEOUT_SECONDS = 10.0


async def async_pool(name: str, conninfo: str, size: int, **kwargs):
    """An opened psycopg AsyncConnectionPool for this event loop (asyncio pools are bound to one loop).

    One per (loop, name, conninfo): the Worker and temporal-worker processes each run one loop, so this is one pool per
    process; tests that start a new loop per case get a fresh pool. Waiting longer than POOL_TIMEOUT_SECONDS for a
    connection raises psycopg_pool.PoolTimeout, which callers map to their own "database unavailable" error.
    """
    from psycopg_pool import AsyncConnectionPool
    loop = asyncio.get_running_loop()
    key = (name, conninfo)
    with _pool_lock:
        pools = _async_pools.setdefault(loop, {})
        current = pools.get(key)
        if current is None:
            current = AsyncConnectionPool(conninfo, kwargs=kwargs, min_size=1, max_size=max(1, size), open=False,
                                          name=name, timeout=POOL_TIMEOUT_SECONDS)
            pools[key] = current
            opening = True
        else:
            opening = False
    if opening:
        await current.open(wait=False)
    return current


def async_pools() -> list:
    """Every async pool of every open loop in this process (for metrics); pools of closed loops are dropped."""
    with _pool_lock:
        for loop in [loop for loop in list(_async_pools.keys()) if loop.is_closed()]:
            del _async_pools[loop]
        return [pool for pools in list(_async_pools.values()) for pool in pools.values()]


def pool_size(variable: str, default: int) -> int:
    text = os.getenv(variable, '') or str(default)
    if not text.isdigit() or not 1 <= int(text) <= 1000:
        raise ValueError(variable + ' must be an integer 1..1000')
    return int(text)


def quoted_schema(name: str) -> str:
    if not name.replace('_', '').isalnum() or not name[0].isalpha() or len(name) > 60:
        raise ValueError('invalid state schema name')
    return '"' + name + '"'


def use_schema(raw, store: Store) -> None:
    """Inside a transaction: resolve the store's tables in its own schema (then public, for shared bookkeeping)."""
    if store.schema:
        raw.execute('SET LOCAL search_path TO ' + quoted_schema(store.schema) + ', public')


@contextmanager
def transaction(store: Store, lock: str | None = None, path_args: tuple = (), readonly: bool = False) -> Iterator[Connection]:
    """Run one transaction. With `lock`, writers of that key are serialized (see module docstring).

    `readonly` (PostgreSQL): a READ ONLY transaction that also skips table creation and import, for readers that must
    never write (the workbench model catalog); the store's tables have to exist already.
    """
    if backend() == 'postgres':
        with pool().connection() as raw:
            if not readonly:
                _ensure_postgres(store, raw)
            with raw.transaction():
                if readonly:
                    raw.execute('SET TRANSACTION READ ONLY')
                use_schema(raw, store)
                connection = Connection(raw, 'postgres')
                if lock is not None:
                    connection.lock(store.name + ':' + lock)
                yield connection
        return
    path = store.path(*path_args)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = sqlite3.connect(path, timeout=30, isolation_level=None)
    try:
        raw.execute('PRAGMA busy_timeout=30000')
        key = ('sqlite', str(path))
        if key not in _ready:
            for statement in store.sqlite_schema:
                raw.execute(statement)
            _ready.add(key)
        raw.execute('BEGIN IMMEDIATE' if lock is not None else 'BEGIN')
        try:
            yield Connection(raw, 'sqlite')
            raw.execute('COMMIT')
        except BaseException:
            raw.execute('ROLLBACK')
            raise
    finally:
        raw.close()


def _ensure_postgres(store: Store, raw) -> None:
    key = ('postgres', store.name)
    if key in _ready:
        return
    with _ready_lock:
        if key in _ready:
            return
        with raw.transaction():
            raw.execute('SELECT pg_advisory_xact_lock(%s)', (advisory_key(SCHEMA_LOCK),))
            raw.execute('CREATE TABLE IF NOT EXISTS public.worker_state_imports (store TEXT PRIMARY KEY, source TEXT NOT NULL, rows BIGINT NOT NULL, imported_at TIMESTAMPTZ NOT NULL DEFAULT now())')
            if store.schema:
                raw.execute('CREATE SCHEMA IF NOT EXISTS ' + quoted_schema(store.schema))
                use_schema(raw, store)
            for statement in store.postgres_schema:
                raw.execute(statement)
            from . import state_import
            state_import.import_store(store, raw)
        _ready.add(key)


def reset_for_tests() -> None:
    """Forget which schemas were created (tests switch databases and data directories)."""
    _ready.clear()
