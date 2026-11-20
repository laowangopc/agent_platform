"""With UAP_WORKER_STATE_DSN set, the Worker state tests run against PostgreSQL instead of SQLite files.

Each test starts from empty state tables, as it would from a fresh temporary directory on SQLite.
"""
import os

import pytest


@pytest.fixture(autouse=True)
def _fresh_postgres_state():
    if not os.getenv('UAP_WORKER_STATE_DSN'):
        yield
        return
    from uap_worker import state_db
    state_db.reset_for_tests()
    raw = state_db._postgres_connect()
    try:
        tables = [row[0] for row in raw.execute("SELECT tablename::text FROM pg_tables WHERE schemaname = current_schema()")]
        if tables:
            raw.execute('TRUNCATE ' + ', '.join('"' + name + '"' for name in tables) + ' RESTART IDENTITY')
    finally:
        raw.close()
    yield
    state_db.reset_for_tests()
