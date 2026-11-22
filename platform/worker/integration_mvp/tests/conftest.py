"""With UAP_WORKER_STATE_DSN set, the Worker state tests run against PostgreSQL instead of SQLite files.

Each test starts from empty state tables (and no workbench tenant schemas), as it would from a fresh temporary
directory on SQLite.
"""
import os

import pytest


@pytest.fixture(autouse=True)
def _fresh_postgres_state(monkeypatch):
    if not os.getenv('UAP_WORKER_STATE_DSN'):
        yield
        return
    if 'UAP_WORKBENCH_RUN_LEASE_SECONDS' not in os.environ:
        # Tests reopen a Store to stand for a restarted process; with no lease its runs are recovered at once,
        # as on SQLite. Lease behaviour itself is covered in integration_mvp/tests/test_postgres_state.py.
        monkeypatch.setenv('UAP_WORKBENCH_RUN_LEASE_SECONDS', '0')
    from uap_worker import state_db
    state_db.reset_for_tests()
    raw = state_db._postgres_connect()
    try:
        for (schema,) in raw.execute("SELECT nspname::text FROM pg_namespace WHERE nspname LIKE 'wb\\_%'").fetchall():
            raw.execute('DROP SCHEMA "' + schema + '" CASCADE')  # per-tenant workbench schemas
        tables = [row[0] for row in raw.execute("SELECT tablename::text FROM pg_tables WHERE schemaname = current_schema()")]
        if tables:
            raw.execute('TRUNCATE ' + ', '.join('"' + name + '"' for name in tables) + ' RESTART IDENTITY')
    finally:
        raw.close()
    yield
    state_db.reset_for_tests()
