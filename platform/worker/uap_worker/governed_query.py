"""Governed query: an agent's read-only SQL over the business model, executed by WrenAI (refactor phase 4, slice 4, item 5).

The agent supplies only SQL. The platform supplies everything that decides what the SQL may see:
- the tenant, from the run context, as a validated SQL literal (WrenAI row-level rule on every model);
- the MDL, built from the package's object model and the administrator's `governedQuery` declaration on a read-only
  PostgreSQL connection (Core/Worker connection governance: tenant grant, host allowlist, server-side DSN);
- the row limit and the timeout.
WrenAI runs in its own virtual environment (UAP_WREN_PYTHON) through the versioned adapter; the standard Worker image has
no WrenAI, and the capability then answers CAPABILITY_UNAVAILABLE. Errors reach the agent as codes and a short Chinese
sentence only; the rewritten SQL is never returned (its digest is kept for audit).
"""
from __future__ import annotations

import ast
import asyncio
import hashlib
import json
import os
from pathlib import Path

from .common import WorkerError
from . import governed_mdl

ADAPTER = Path(__file__).resolve().parent / 'wren_adapter' / 'v0_18' / 'run.py'
MAX_SQL = 20000
MAX_ROWS = 10000
MESSAGES = {
    'GOVERNED_QUERY_OUTSIDE_MODEL': '查询用到了业务定义之外的表或字段',
    'GOVERNED_QUERY_WRITE_DENIED': '受控问数只允许只读查询',
    'GOVERNED_QUERY_TENANT_REQUIRED': '缺少租户范围，查询被拒绝',
    'GOVERNED_QUERY_TIMEOUT': '查询超时',
    'GOVERNED_QUERY_REJECTED': '查询未通过受控检查',
}


def python() -> str:
    value = os.getenv('UAP_WREN_PYTHON', '').strip()
    if not value or not Path(value).is_file():
        raise WorkerError('CAPABILITY_UNAVAILABLE', '受控问数需要启用 --governed-query 部署叠加层', 503)
    return value


def connection_parts(dsn: str) -> dict:
    from psycopg.conninfo import conninfo_to_dict
    parts = conninfo_to_dict(dsn)
    return {'host': parts.get('host', ''), 'port': str(parts.get('port', '5432')), 'database': parts.get('dbname', ''),
            'user': parts.get('user', ''), 'password': parts.get('password', '')}


def text_value(value):
    """wren-core 0.8.2's PostgreSQL connector returns text columns as "b'...'"; decode them (tracked upstream)."""
    if isinstance(value, str) and len(value) >= 3 and value.startswith(("b'", 'b"')) and value[-1] == value[1]:
        try:
            raw = ast.literal_eval(value)
            if isinstance(raw, bytes):
                return raw.decode('utf-8')
        except (ValueError, SyntaxError, UnicodeDecodeError):
            pass
    return value


async def adapter(request: dict, timeout: float) -> dict:
    process = await asyncio.create_subprocess_exec(python(), '-I', str(ADAPTER), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                                                   stderr=asyncio.subprocess.DEVNULL)
    try:
        stdout, _ = await asyncio.wait_for(process.communicate(json.dumps(request).encode()), timeout)
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        raise WorkerError('GOVERNED_QUERY_TIMEOUT', MESSAGES['GOVERNED_QUERY_TIMEOUT'], 504) from None
    try:
        return json.loads(stdout.decode().strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise WorkerError('GOVERNED_QUERY_ENGINE_UNAVAILABLE', '受控问数引擎没有返回结果', 503) from None


async def run(config: dict, args: dict, context: dict) -> dict:
    if config.get('effect') != 'read' or config.get('adapter') != 'postgresql':
        raise WorkerError('GOVERNED_QUERY_CONFIG_INVALID', 'Governed queries run only on a read-only PostgreSQL connection', 403)
    sql = args.get('sql')
    if not isinstance(sql, str) or not sql.strip() or len(sql) > MAX_SQL:
        raise WorkerError('GOVERNED_QUERY_SQL_INVALID', '需要一条查询语句', 422)
    object_model = context.get('objectModel')
    if not isinstance(object_model, dict):
        raise WorkerError('GOVERNED_QUERY_MODEL_MISSING', '当前应用没有声明受控问数（metadata.governedQuery）', 422)
    manifest = governed_mdl.build(object_model, config.get('governedQuery'))
    tenant = governed_mdl.tenant_literal(context.get('tenantId'))
    limit_cap = min(int(config.get('maxRows', 1000)), MAX_ROWS)
    requested = args.get('limit', limit_cap)
    if isinstance(requested, bool) or not isinstance(requested, int) or requested < 1:
        raise WorkerError('GOVERNED_QUERY_SQL_INVALID', 'limit 必须是正整数', 422)
    limit = min(requested, limit_cap)
    dsn = config.get('_secrets', {}).get('dsn') or os.getenv(config.get('dsnEnv', ''), '')
    if not dsn:
        raise WorkerError('CONNECTOR_CREDENTIAL_MISSING', 'Database DSN must be configured on the server', 503)
    request = {'operation': 'query', 'mdl': governed_mdl.encode(manifest), 'connection': connection_parts(dsn), 'sql': sql, 'limit': limit + 1, 'tenant': tenant}
    result = await adapter(request, float(config.get('timeoutSeconds', 20)))
    receipt = {'mdlDigest': governed_mdl.manifest_digest(manifest), 'engine': result.get('engine'), 'sqlDigest': hashlib.sha256(sql.encode()).hexdigest()}
    if not result.get('ok'):
        code = result.get('error', {}).get('code', 'GOVERNED_QUERY_REJECTED')
        code = code if code in MESSAGES else 'GOVERNED_QUERY_REJECTED'
        raise WorkerError(code, MESSAGES[code], 504 if code == 'GOVERNED_QUERY_TIMEOUT' else 422)
    rows = [{k: text_value(v) for k, v in row.items()} for row in result.get('rows', [])]
    truncated = len(rows) > limit
    return {'columns': result.get('columns', []), 'rows': rows[:limit], 'rowCount': min(len(rows), limit), 'truncated': truncated,
            **receipt, 'plannedSqlDigest': hashlib.sha256(str(result.get('planned', '')).encode()).hexdigest(), 'classification': 'GOVERNED_QUERY'}
