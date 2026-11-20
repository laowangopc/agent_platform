"""One-time import of a store's existing SQLite rows into PostgreSQL.

Runs automatically (under the schema advisory lock) the first time a store opens on PostgreSQL; the manual form
`python -m uap_worker.state_import` opens every registered store and prints what was imported. A store is imported
only while all its PostgreSQL tables are empty, rows are inserted with ON CONFLICT DO NOTHING, and the outcome is
recorded in worker_state_imports, so repeating is harmless. SQLite files are read-only here and stay in place.
"""
from __future__ import annotations

import json
import sqlite3
import sys


def import_store(store, raw) -> dict:
    done = raw.execute('SELECT source, rows FROM public.worker_state_imports WHERE store=%s', (store.name,)).fetchone()
    if done is not None:
        return {'store': store.name, 'status': 'ALREADY_RECORDED', 'source': done[0], 'rows': done[1]}
    sources = store.sources()
    if not sources:
        raw.execute('INSERT INTO public.worker_state_imports (store, source, rows) VALUES (%s, %s, 0)', (store.name, 'none'))
        return {'store': store.name, 'status': 'NO_SQLITE_SOURCE', 'rows': 0}
    if any(raw.execute('SELECT EXISTS (SELECT 1 FROM ' + table + ')').fetchone()[0] for table in store.tables):
        raw.execute('INSERT INTO public.worker_state_imports (store, source, rows) VALUES (%s, %s, 0)', (store.name, 'skipped: PostgreSQL already has rows'))
        return {'store': store.name, 'status': 'SKIPPED_NOT_EMPTY', 'rows': 0}
    total = 0
    for path in sources:
        source = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
        try:
            present = {row[0] for row in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for table in store.tables:
                if table not in present:
                    continue
                target = [row[0] for row in raw.execute(
                    'SELECT column_name::text FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = %s', (table,))]
                columns = [row[1] for row in source.execute('PRAGMA table_info(' + table + ')') if row[1] in target]
                if not columns:
                    continue
                selected = ', '.join('"' + column + '"' for column in columns)
                inserted = list(columns)
                order = store.rowid_columns.get(table)
                if order and order in target and order not in columns:
                    selected += ', rowid'  # keep insertion order (and paging cursors) across the move
                    inserted.append(order)
                insert = ('INSERT INTO ' + table + ' (' + ', '.join('"' + column + '"' for column in inserted) + ') VALUES ('
                          + ', '.join(['%s'] * len(inserted)) + ') ON CONFLICT DO NOTHING')
                for row in source.execute('SELECT ' + selected + ' FROM ' + table + ' ORDER BY rowid'):
                    total += raw.execute(insert, tuple(row)).rowcount
        finally:
            source.close()
    for table, column in store.identity_columns.items():
        qualified = (store.schema + '.' + table) if store.schema else table
        raw.execute("SELECT setval(pg_get_serial_sequence(%s, %s), GREATEST((SELECT COALESCE(MAX(" + column + "), 0) FROM " + table + "), 1))",
                    (qualified, column))
    if total and store.after_import is not None:
        store.after_import(raw)
    raw.execute('INSERT INTO public.worker_state_imports (store, source, rows) VALUES (%s, %s, %s)',
                (store.name, ', '.join(str(path) for path in sources), total))
    return {'store': store.name, 'status': 'IMPORTED', 'rows': total, 'sources': [str(path) for path in sources]}


def registered_stores():
    # tool_gates stays on SQLite: its file is part of the executor digest pinned by the published bank recommendation
    # package (resources/product-recommendation-20261112), so it changes only with a new package version.
    from . import capabilities, collaboration_gateway, mcp, skill_plan, workbench_models
    from .harness import store as harness_store
    return [collaboration_gateway.STORE, mcp.STORE, capabilities.ACTIONS, workbench_models.STORE, harness_store.STORE, skill_plan.STORE]


def prepare() -> list:
    """At Worker start: create every store's tables and run the one-time import (PostgreSQL only; SQLite is lazy)."""
    from . import state_db
    if state_db.backend() != 'postgres':
        return []
    recorded = []
    for store in registered_stores():
        raw = state_db._postgres_connect()
        try:
            state_db._ensure_postgres(store, raw)
            recorded.append(raw.execute('SELECT store, source, rows FROM public.worker_state_imports WHERE store=%s', (store.name,)).fetchone())
        finally:
            raw.close()
    return [{'store': r[0], 'source': r[1], 'rows': r[2]} for r in recorded if r]


def main() -> int:
    from . import state_db
    if state_db.backend() != 'postgres':
        print('UAP_WORKER_STATE_DSN is not set; nothing to import (SQLite is in use).', file=sys.stderr)
        return 2
    print(json.dumps(prepare(), ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
