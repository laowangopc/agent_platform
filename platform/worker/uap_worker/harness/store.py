"""Restricted runtime journal. Checkpoints are engine data, not trusted identities."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import sqlite3
import uuid

from ..common import WorkerError, canonical, digest, redact, state_path


def utc() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def database():
    with sqlite3.connect(state_path('harness-journal.sqlite3'), timeout=20) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('PRAGMA busy_timeout=20000')
        db.executescript('''
        CREATE TABLE IF NOT EXISTS harness_runs (
          thread_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, subject_id TEXT NOT NULL,
          binding TEXT NOT NULL, control TEXT NOT NULL DEFAULT 'RUN',
          lease TEXT, lease_until REAL NOT NULL DEFAULT 0, updated_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS harness_events (
          sequence INTEGER PRIMARY KEY AUTOINCREMENT, thread_id TEXT NOT NULL,
          kind TEXT NOT NULL, node TEXT NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS harness_event_thread ON harness_events(thread_id, sequence);
        CREATE TABLE IF NOT EXISTS harness_evidence (
          thread_id TEXT NOT NULL, evidence_id TEXT NOT NULL, payload TEXT NOT NULL,
          digest TEXT NOT NULL, PRIMARY KEY(thread_id,evidence_id));
        CREATE TABLE IF NOT EXISTS harness_usage (
          thread_id TEXT PRIMARY KEY, tool_attempts INTEGER NOT NULL DEFAULT 0,
          model_attempts INTEGER NOT NULL DEFAULT 0, charged_tokens INTEGER NOT NULL DEFAULT 0,
          active_seconds REAL NOT NULL DEFAULT 0);
        ''')
        yield db


def identity(context: dict) -> tuple[str, str, str]:
    fields = tuple(str(context.get(k) or '') for k in ('tenantId', 'subject', 'runId'))
    if not all(fields):
        raise WorkerError('HARNESS_CONTEXT_REQUIRED', 'Harness requires server-bound tenant, owner and run', 422)
    return fields


def thread(context: dict) -> str:
    tenant, subject, run = identity(context)
    if (not context.get('environmentId') or context.get('legacyRuntimeIdentity')) and not context.get('workflowInvocationId'):
        return digest({'tenant': tenant, 'subject': subject, 'run': run})
    return digest({'environment': context.get('environmentId', 'legacy'), 'tenant': tenant, 'subject': subject, 'run': run, 'workflowInvocationId': context.get('workflowInvocationId', '')})


def binding(body: dict) -> str:
    context = body['context']
    value = {'tenant': context['tenantId'], 'subject': context['subject'], 'run': context['runId'],
                   'environment': context.get('environmentId', 'legacy'), 'workflowInvocationId': context.get('workflowInvocationId', ''), 'deploymentRevision': context.get('deploymentRevision'), 'package': body['package'], 'snapshotId': context['snapshotId'],
                   'snapshotDigest': context.get('snapshotDigest'), 'objects': body.get('objects', []),
                   'decisions': body.get('decisions', []), 'prompt': body.get('prompt', ''),
                   'inputs': body.get('inputs', {}), 'harness': body.get('harness', {}),
                   'mode': body.get('mode', 'model')}
    if (not context.get('environmentId') or context.get('legacyRuntimeIdentity')) and not context.get('workflowInvocationId'):
        for key in ('environment', 'workflowInvocationId', 'deploymentRevision'):
            value.pop(key, None)
    return digest(value)


def register(body: dict) -> str:
    context = body['context']
    tenant, subject, _ = identity(context)
    key, bound = thread(context), binding(body)
    with database() as db:
        db.execute('INSERT OR IGNORE INTO harness_runs(thread_id,tenant_id,subject_id,binding,updated_at) VALUES (?,?,?,?,?)',
                   (key, tenant, subject, bound, utc()))
        row = db.execute('SELECT * FROM harness_runs WHERE thread_id=?', (key,)).fetchone()
        if row['binding'] != bound or row['tenant_id'] != tenant or row['subject_id'] != subject:
            raise WorkerError('HARNESS_BINDING_CHANGED', 'Resume must use the original package, snapshot, inputs and context', 409)
    return key


def require(context: dict):
    tenant, subject, _ = identity(context)
    with database() as db:
        row = db.execute('SELECT * FROM harness_runs WHERE thread_id=? AND tenant_id=? AND subject_id=?',
                         (thread(context), tenant, subject)).fetchone()
    if row is None:
        raise WorkerError('HARNESS_NOT_FOUND', 'Harness runtime not found in this authorization scope', 404)
    return dict(row)


def event(context: dict, kind: str, node: str, data: dict) -> None:
    require(context)
    with database() as db:
        db.execute('INSERT INTO harness_events(thread_id,kind,node,payload,created_at) VALUES (?,?,?,?,?)',
                   (thread(context), kind, node, canonical(redact(data)), utc()))


def events(context: dict, after: int = 0) -> dict:
    require(context)
    with database() as db:
        rows = db.execute('SELECT * FROM harness_events WHERE thread_id=? AND sequence>? ORDER BY sequence LIMIT 200',
                          (thread(context), max(0, after))).fetchall()
    items = [{'seq': r['sequence'], 'type': r['kind'], 'node': r['node'], 'runId': context['runId'],
              'createdAt': r['created_at'], 'data': json.loads(r['payload'])} for r in rows]
    return {'events': items, 'nextCursor': items[-1]['seq'] if items else max(0, after)}


def set_control(context: dict, action: str) -> dict:
    import time
    require(context)
    modes = {'pause': 'PAUSE', 'resume': 'RUN', 'cancel': 'CANCEL'}
    if action not in modes:
        raise WorkerError('HARNESS_CONTROL_INVALID', 'Unknown Harness control action', 422)
    with database() as db:
        row = db.execute('SELECT control,lease,lease_until FROM harness_runs WHERE thread_id=?', (thread(context),)).fetchone()
        if row['control'] == 'CANCEL' and action != 'cancel':
            raise WorkerError('HARNESS_CANCELLED', 'Cancelled runtime cannot be resumed', 409)
        if action == 'resume' and row['lease'] and row['lease_until'] > time.time():
            raise WorkerError('HARNESS_BUSY', 'Execution is still active; wait for its safe boundary or lease expiry before resuming', 409)
        db.execute('UPDATE harness_runs SET control=?,updated_at=? WHERE thread_id=?',
                   (modes[action], utc(), thread(context)))
    event(context, 'control', 'runtime', {'action': action, 'boundary': 'next-safe-node', 'reversesExternalEffects': False})
    return {'status': {'PAUSE': 'PAUSE_REQUESTED', 'RUN': 'RESUME_REQUESTED', 'CANCEL': 'CANCEL_REQUESTED'}[modes[action]]}


def lease_active(context: dict) -> bool:
    import time
    row = require(context)
    return bool(row['lease'] and row['lease_until'] > time.time())


def usage(context: dict) -> dict:
    require(context)
    with database() as db:
        db.execute('INSERT OR IGNORE INTO harness_usage(thread_id) VALUES (?)', (thread(context),))
        return dict(db.execute('SELECT * FROM harness_usage WHERE thread_id=?', (thread(context),)).fetchone())


def reserve(context: dict, kind: str, maximum: int, tokens: int = 0, token_limit: int = 0) -> None:
    """Charge attempts before invocation so failed/restarted nodes cannot reset budgets."""
    usage(context)
    column = {'tool': 'tool_attempts', 'model': 'model_attempts'}[kind]
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT * FROM harness_usage WHERE thread_id=?', (thread(context),)).fetchone()
        if row[column] >= maximum:
            raise WorkerError('AGENT_TOOL_BUDGET' if kind == 'tool' else 'AGENT_STEP_BUDGET', 'Persisted attempt budget exhausted, including failed attempts', 422)
        if tokens and row['charged_tokens'] + tokens > token_limit:
            raise WorkerError('AGENT_TOKEN_BUDGET', 'Persisted token budget exhausted, including failed model reservations', 422)
        db.execute(f'UPDATE harness_usage SET {column}={column}+1,charged_tokens=charged_tokens+? WHERE thread_id=?', (tokens, thread(context)))


def settle(context: dict, seconds: float, reserved: int = 0, actual: int | None = None) -> None:
    with database() as db:
        db.execute('UPDATE harness_usage SET active_seconds=active_seconds+?,charged_tokens=charged_tokens+? WHERE thread_id=?',
                   (seconds, 0 if actual is None else actual - reserved, thread(context)))


def acquire(context: dict, ttl: float = 240) -> str:
    import time
    require(context)
    token, now = uuid.uuid4().hex, time.time()
    with database() as db:
        if db.execute('UPDATE harness_runs SET lease=?,lease_until=? WHERE thread_id=? AND (lease IS NULL OR lease_until<=?)',
                      (token, now + ttl, thread(context), now)).rowcount != 1:
            raise WorkerError('HARNESS_BUSY', 'An execution already owns this runtime; wait or recover after its lease expires', 409)
    return token


def assert_owner(context: dict, token: str) -> None:
    import time
    row = require(context)
    if row['lease'] != token or row['lease_until'] <= time.time():
        raise WorkerError('HARNESS_LEASE_LOST', 'Runtime execution no longer owns an active lease', 409)


def renew(context: dict, token: str, ttl: float = 240) -> None:
    """Only the live owner can renew; an expired owner cannot revive its lease."""
    import time
    now = time.time()
    with database() as db:
        if db.execute('UPDATE harness_runs SET lease_until=? WHERE thread_id=? AND lease=? AND lease_until>?',
                      (now + ttl, thread(context), token, now)).rowcount != 1:
            raise WorkerError('HARNESS_LEASE_LOST', 'Runtime execution lease expired or belongs to another owner', 409)


def release(context: dict, token: str) -> None:
    with database() as db:
        db.execute('UPDATE harness_runs SET lease=NULL,lease_until=0 WHERE thread_id=? AND lease=?', (thread(context), token))


def save_evidence(context: dict, evidence_id: str, value: dict) -> dict:
    require(context)
    data = redact(value)
    checksum = digest(data)
    with database() as db:
        db.execute('INSERT OR REPLACE INTO harness_evidence(thread_id,evidence_id,payload,digest) VALUES (?,?,?,?)',
                   (thread(context), evidence_id, canonical(data), checksum))
    return {'id': evidence_id, 'digest': checksum, 'storage': 'restricted-runtime-journal'}
