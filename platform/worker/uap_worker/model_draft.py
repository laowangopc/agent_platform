"""Draft an object model from a registered data source (refactor phase 4, slice 4, item 4; ADR 0006).

The design follows the published practice of drafting an ontology from the data, then verifying it against the data and
having an expert certify it before release. Here:

* The Worker reads the source's catalog (tables, columns, types, primary and foreign keys, comments) over the
  administrator-registered read-only connection, with the same checks as every other connection call
  (``connections.specification``). PostgreSQL, SQLite and CSV are executed; MySQL shares the code path but is only
  unit-tested in this round (user decision 2026-12-09).
* "Data verification" returns aggregate numbers only: row counts, null counts, primary-key uniqueness and orphaned
  foreign-key rows. No value read from the source leaves this module (no samples, minimums or maximums).
* The draft is advisory. Nothing is stored; Studio previews it, the builder merges the parts they pick into a package
  draft, and the usual generate, validate and independent-review flow certifies it. No model is called: names come
  from catalog comments, or the raw name.
"""
from __future__ import annotations

import asyncio
import csv
import datetime as dt
import re
import sqlite3
import time
from pathlib import Path
from typing import Callable

from .common import WorkerError, digest

MAX_TABLES = 50
MAX_COLUMNS = 200
CSV_SAMPLE = 1000
CSV_MAX_ROWS = 100_000
CSV_MAX_BYTES = 20_000_000
STATEMENT_TIMEOUT_S = 10
PACKAGE_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,119}')
# Source identifiers are always quoted; this only keeps out characters that no catalog name needs.
SOURCE_NAME = re.compile(r'[^\x00-\x1f"`\\]{1,128}')
GOVERNED_IDENT = re.compile(r'[a-z_][a-z0-9_]{0,62}')
REQUEST_KEYS = {'schema', 'tables'}

MESSAGES = {
    'NO_PRIMARY_KEY': '没有主键，起草时无法确定记录编号；请在复核时指定编号字段',
    'PRIMARY_KEY_NOT_UNIQUE': '候选编号列存在重复值或空值',
    'FK_ORPHANS': '有记录的关联值在目标表中找不到',
    'FK_COMPOSITE_SKIPPED': '多列外键没有转换为关系，请人工补充',
    'FK_TARGET_NOT_DRAFTED': '外键指向的表不在本次起草范围内，未生成关系',
    'TYPE_UNMAPPED': '源类型没有对应的业务字段类型，暂按文本处理',
    'NAME_RENAMED': '源名称不符合平台编号规则，已改名；原名称保留在来源说明中',
    'EMPTY_TABLE': '表中没有数据，无法核实',
    'CSV_UNPARSABLE': '部分值无法按推断的类型解析',
    'TENANT_SCOPED': '核实只统计当前租户的数据',
}
SEVERITY = {'NO_PRIMARY_KEY': 'warning', 'PRIMARY_KEY_NOT_UNIQUE': 'warning', 'FK_ORPHANS': 'warning', 'CSV_UNPARSABLE': 'warning',
            'FK_COMPOSITE_SKIPPED': 'info', 'FK_TARGET_NOT_DRAFTED': 'info', 'TYPE_UNMAPPED': 'info', 'NAME_RENAMED': 'info',
            'EMPTY_TABLE': 'info', 'TENANT_SCOPED': 'info'}


def finding(code: str, table: str, column: str | None = None, **counts) -> dict:
    out = {'code': code, 'severity': SEVERITY[code], 'table': table, 'message': MESSAGES[code]}
    if column is not None:
        out['column'] = column
    out.update(counts)
    return out


# ---------------------------------------------------------------------------------------------------- draft rules (pure)

def field_type(source_type: str) -> tuple[str, bool]:
    """Map a catalog type name to a package field type; the flag is False when the mapping is only a text fallback."""
    t = (source_type or '').strip().lower()
    if not t:
        return 'string', False
    if 'bool' in t or t in {'bit', 'bit(1)', 'tinyint(1)'}:
        return 'boolean', True
    if 'interval' in t or t.endswith('[]') or t.startswith(('array', '_')):
        return 'string', False
    if 'timestamp' in t or 'datetime' in t or t.startswith('date'):
        return 'date', True
    if 'int' in t or t in {'serial', 'bigserial', 'smallserial'}:
        return 'integer', True
    if any(k in t for k in ('numeric', 'decimal', 'real', 'float', 'double', 'money', 'number')):
        return 'number', True
    if any(k in t for k in ('char', 'text', 'clob', 'string', 'uuid', 'citext', 'enum')) or t == 'name':
        return 'string', True
    return 'string', False


def type_id(name: str) -> str:
    parts = [p for p in re.split(r'[^A-Za-z0-9]+', name) if p]
    out = ''.join(p[:1].upper() + p[1:] for p in parts)[:120]
    if not out:
        return 'Object'
    return out if out[0].isalpha() else 'T' + out[:119]


def field_name(name: str) -> str:
    if PACKAGE_ID.fullmatch(name):
        return name
    out = re.sub(r'[^A-Za-z0-9_.-]+', '_', name).strip('_.-')[:120]
    return out if out and out[0].isalnum() else ('f_' + out)[:120] if out else 'field'


def _unique(value: str, used: set[str]) -> str:
    candidate, n = value, 2
    while candidate in used:
        suffix = f'_{n}'
        candidate, n = value[:120 - len(suffix)] + suffix, n + 1
    used.add(candidate)
    return candidate


def build_draft(catalog: list[dict], profile: dict, tenant_column: str | None = None) -> dict:
    """Catalog + profile → objectTypes, relationships (the item-1 contract), findings and a governedQuery suggestion.

    ``catalog`` items: {name, comment, columns: [{name, type, nullable, comment}], primaryKey: [..],
    foreignKeys: [{columns: [..], refTable, refColumns: [..]}]}. Each drafted element carries ``draftSource`` for the
    preview; Studio removes it when merging, so it never reaches a package.
    """
    findings: list[dict] = []
    used_types: set[str] = set()
    ids: dict[str, str] = {}
    for table in catalog:
        tid = _unique(type_id(table['name']), used_types)
        ids[table['name']] = tid
        # PascalCase ids are the convention, not a rename; flag only names the platform cannot keep, or a collision.
        if not PACKAGE_ID.fullmatch(table['name']) or tid != type_id(table['name']):
            findings.append(finding('NAME_RENAMED', table['name'], original=table['name'], renamed=tid))
    object_types, relationships, suggestion = [], [], {}
    relationship_ids: set[str] = set()
    for table in catalog:
        tid, used_fields, columns = ids[table['name']], set(), {}
        foreign = {fk['columns'][0]: fk for fk in table.get('foreignKeys', []) if len(fk['columns']) == 1}
        for fk in table.get('foreignKeys', []):
            if len(fk['columns']) != 1:
                findings.append(finding('FK_COMPOSITE_SKIPPED', table['name'], ','.join(fk['columns'])))
        fields = []
        for column in table['columns']:
            name = _unique(field_name(column['name']), used_fields)
            columns[column['name']] = name
            if name != column['name']:
                findings.append(finding('NAME_RENAMED', table['name'], column['name'], original=column['name'], renamed=name))
            kind, mapped = field_type(column.get('type', ''))
            field = {'name': name, 'label': column.get('comment') or column['name'], 'type': kind, 'required': not column.get('nullable', True),
                     'draftSource': {'table': table['name'], 'column': column['name'], 'sourceType': column.get('type', '')}}
            fk = foreign.get(column['name'])
            if fk is not None:
                if fk['refTable'] in ids:
                    field['refType'] = ids[fk['refTable']]
                    field['type'] = 'string'
                else:
                    findings.append(finding('FK_TARGET_NOT_DRAFTED', table['name'], column['name'], refTable=fk['refTable']))
            elif not mapped:
                findings.append(finding('TYPE_UNMAPPED', table['name'], column['name'], sourceType=column.get('type', '')))
            fields.append(field)
        draft_type = {'id': tid, 'name': table.get('comment') or table['name'], 'fields': fields,
                      'draftSource': {'table': table['name'], 'primaryKey': list(table.get('primaryKey', []))}}
        if table.get('comment'):
            draft_type['description'] = table['comment']
        object_types.append(draft_type)
        if not table.get('primaryKey'):
            findings.append(finding('NO_PRIMARY_KEY', table['name']))
        for field in fields:
            if 'refType' not in field:
                continue
            source_column = field['draftSource']['column']
            base = field['name'] if field['name'][0].isalpha() else 'r_' + field['name']
            rid = base[:120] if base[:120] not in relationship_ids else _unique(f"{tid}_{base}"[:120], relationship_ids)
            relationship_ids.add(rid)
            fk = foreign[source_column]
            # The item-1 contract: "many" is many-to-one (an ordinary foreign key); "one" only when the key column is the table's own key.
            cardinality = 'one' if table.get('primaryKey') == [source_column] else 'many'
            relationships.append({'id': rid, 'label': field['label'], 'source': tid, 'target': field['refType'], 'sourceField': field['name'], 'cardinality': cardinality,
                                  'draftSource': {'table': table['name'], 'column': source_column, 'refTable': fk['refTable'], 'refColumn': fk['refColumns'][0] if fk['refColumns'] else None}})
        # Governed-query tables need lower-case identifiers (governed_mdl); columns that do not qualify are left out.
        pk = table.get('primaryKey', [])
        if len(pk) == 1 and GOVERNED_IDENT.fullmatch(table['name']) and GOVERNED_IDENT.fullmatch(pk[0]):
            suggestion[tid] = {'table': table['name'], 'primaryKey': pk[0], 'columns': {v: k for k, v in columns.items() if GOVERNED_IDENT.fullmatch(k)}}
    for table in catalog:
        stats = profile.get(table['name'], {})
        if stats.get('tenantScoped'):
            findings.append(finding('TENANT_SCOPED', table['name']))
        if stats.get('rowCount') == 0:
            findings.append(finding('EMPTY_TABLE', table['name']))
        if stats.get('primaryKeyUnique') is False:
            findings.append(finding('PRIMARY_KEY_NOT_UNIQUE', table['name'], ','.join(stats.get('primaryKey', []))))
        for fk in stats.get('foreignKeys', []):
            if fk.get('orphans'):
                findings.append(finding('FK_ORPHANS', table['name'], fk['column'], orphans=fk['orphans'], orphanRate=fk['orphanRate']))
        for column, count in stats.get('unparsable', {}).items():
            if count:
                findings.append(finding('CSV_UNPARSABLE', table['name'], column, unparsable=count))
    return {'objectTypes': object_types, 'relationships': relationships, 'findings': findings,
            'governedQuerySuggestion': {'tenantColumn': tenant_column if tenant_column and GOVERNED_IDENT.fullmatch(tenant_column) else None, 'tables': suggestion} if suggestion else None}


# ------------------------------------------------------------------------------------------------------- catalog readers

def _request(body: dict) -> tuple[str | None, list[str] | None]:
    request = body.get('request') or {}
    if not isinstance(request, dict) or set(request) - REQUEST_KEYS:
        raise WorkerError('DRAFT_REQUEST_INVALID', '起草请求只支持 schema 和 tables', 422)
    schema, tables = request.get('schema'), request.get('tables')
    if schema is not None and (not isinstance(schema, str) or not SOURCE_NAME.fullmatch(schema)):
        raise WorkerError('DRAFT_REQUEST_INVALID', 'schema 名称不合法', 422)
    if tables is not None:
        if not isinstance(tables, list) or not tables or len(tables) > MAX_TABLES or len(set(tables)) != len(tables) or any(not isinstance(t, str) or not SOURCE_NAME.fullmatch(t) for t in tables):
            raise WorkerError('DRAFT_REQUEST_INVALID', f'tables 须为 1～{MAX_TABLES} 个不重复的表名', 422)
    return schema, tables


def _select_tables(found: list[tuple[str, str | None]], requested: list[str] | None) -> list[tuple[str, str | None]]:
    if requested is not None:
        names = {name for name, _ in found}
        missing = [t for t in requested if t not in names]
        if missing:
            raise WorkerError('DRAFT_TABLE_NOT_FOUND', '有表不存在，或连接账号无权读取：' + '、'.join(missing), 404)
        found = [x for x in found if x[0] in set(requested)]
    if not found:
        raise WorkerError('DRAFT_SOURCE_EMPTY', '数据源中没有可读取的表', 404)
    if len(found) > MAX_TABLES:
        raise WorkerError('DRAFT_LIMIT_EXCEEDED', f'可读取的表超过 {MAX_TABLES} 张，请指定要起草的表', 422)
    return found


def _check_columns(catalog: list[dict]) -> None:
    for table in catalog:
        if len(table['columns']) > MAX_COLUMNS:
            raise WorkerError('DRAFT_LIMIT_EXCEEDED', f"表 {table['name']} 超过 {MAX_COLUMNS} 列，不起草", 422)
        for column in table['columns']:
            if not SOURCE_NAME.fullmatch(column['name']):
                raise WorkerError('DRAFT_SOURCE_NAME_INVALID', f"表 {table['name']} 有列名含控制字符或引号，不起草", 422)


class SqlSource:
    """One read-only database session; the dialect only differs in quoting, placeholders and catalog queries."""

    def __init__(self, run: Callable[[str, tuple], list[tuple]], quote: str, placeholder: str, schema: str | None):
        self.run, self.quote_char, self.placeholder, self.schema = run, quote, placeholder, schema

    def q(self, name: str) -> str:
        if not SOURCE_NAME.fullmatch(name):
            raise WorkerError('DRAFT_SOURCE_NAME_INVALID', '源名称含控制字符或引号', 422)
        return self.quote_char + name + self.quote_char

    def table(self, name: str) -> str:
        return (self.q(self.schema) + '.' if self.schema else '') + self.q(name)

    def profile(self, catalog: list[dict], tenant_column: str | None, tenant: str | None) -> dict:
        out, has_tenant = {}, {t['name']: any(c['name'] == tenant_column for c in t['columns']) for t in catalog}
        for table in catalog:
            names = [c['name'] for c in table['columns']]
            scoped = bool(tenant_column and tenant_column in names and tenant)
            where, params = (f' WHERE {self.q(tenant_column)} = {self.placeholder}', (tenant,)) if scoped else ('', ())
            counts = ', '.join(f'count({self.q(n)})' for n in names)
            row = self.run(f'SELECT count(*){", " + counts if counts else ""} FROM {self.table(table["name"])}{where}', params)[0]
            total = int(row[0])
            stats = {'rowCount': total, 'tenantScoped': scoped,
                     'columns': {n: {'nulls': total - int(v), 'nullRate': _rate(total - int(v), total)} for n, v in zip(names, row[1:])},
                     'primaryKey': list(table.get('primaryKey', [])), 'foreignKeys': []}
            pk = table.get('primaryKey', [])
            if pk and total:
                key = ', '.join(self.q(c) for c in pk)
                not_null = ' AND '.join(f'{self.q(c)} IS NOT NULL' for c in pk)
                cond = f'{where} AND {not_null}' if where else f' WHERE {not_null}'
                distinct = self.run(f'SELECT count(*) FROM (SELECT DISTINCT {key} FROM {self.table(table["name"])}{cond}) d', params)[0][0]
                stats['primaryKeyUnique'] = int(distinct) == total
            for fk in table.get('foreignKeys', []):
                # Composite keys are not drafted; a target outside this draft (another schema) may not be readable.
                if len(fk['columns']) != 1 or not fk.get('refColumns') or fk['refTable'] not in has_tenant:
                    continue
                column, ref_column = fk['columns'][0], fk['refColumns'][0]
                child_scope = f' AND c.{self.q(tenant_column)} = {self.placeholder}' if scoped else ''
                # A parent row of another tenant does not satisfy the reference.
                parent_scope = f' AND p.{self.q(tenant_column)} = c.{self.q(tenant_column)}' if scoped and has_tenant.get(fk['refTable']) else ''
                orphans = int(self.run(
                    f'SELECT count(*) FROM {self.table(table["name"])} c WHERE c.{self.q(column)} IS NOT NULL{child_scope} '
                    f'AND NOT EXISTS (SELECT 1 FROM {self.table(fk["refTable"])} p WHERE p.{self.q(ref_column)} = c.{self.q(column)}{parent_scope})', params)[0][0])
                stats['foreignKeys'].append({'column': column, 'refTable': fk['refTable'], 'orphans': orphans, 'orphanRate': _rate(orphans, total)})
            out[table['name']] = stats
        return out


def _rate(part: int, total: int) -> float:
    return round(part / total, 4) if total else 0.0


def _postgres_catalog(src: SqlSource, requested: list[str] | None) -> list[dict]:
    found = [(r[0], r[1]) for r in src.run(
        "SELECT c.relname, obj_description(c.oid, 'pg_class') FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = %s AND c.relkind IN ('r', 'p', 'v', 'm') AND has_any_column_privilege(c.oid, 'SELECT') ORDER BY c.relname", (src.schema,))]
    found = _select_tables(found, requested)
    names = [n for n, _ in found]
    columns: dict[str, list[dict]] = {n: [] for n in names}
    for table, column, kind, nullable, comment in src.run(
            "SELECT c.relname, a.attname, format_type(a.atttypid, a.atttypmod), NOT a.attnotnull, col_description(c.oid, a.attnum) "
            "FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = %s AND c.relname = ANY(%s) AND a.attnum > 0 AND NOT a.attisdropped "
            "AND has_column_privilege(c.oid, a.attnum, 'SELECT') ORDER BY c.relname, a.attnum", (src.schema, names)):
        columns[table].append({'name': column, 'type': kind, 'nullable': bool(nullable), 'comment': comment})
    keys: dict[str, dict] = {n: {'primaryKey': [], 'foreignKeys': []} for n in names}
    for table, kind, cols, ref_schema, ref_table, ref_cols in src.run(
            "SELECT c.relname, con.contype, "
            "(SELECT array_agg(a.attname ORDER BY k.ord) FROM unnest(con.conkey) WITH ORDINALITY k(num, ord) JOIN pg_attribute a ON a.attrelid = con.conrelid AND a.attnum = k.num), "
            "rn.nspname, rc.relname, "
            "(SELECT array_agg(a.attname ORDER BY k.ord) FROM unnest(con.confkey) WITH ORDINALITY k(num, ord) JOIN pg_attribute a ON a.attrelid = con.confrelid AND a.attnum = k.num) "
            "FROM pg_constraint con JOIN pg_class c ON c.oid = con.conrelid JOIN pg_namespace n ON n.oid = c.relnamespace "
            "LEFT JOIN pg_class rc ON rc.oid = con.confrelid LEFT JOIN pg_namespace rn ON rn.oid = rc.relnamespace "
            "WHERE n.nspname = %s AND c.relname = ANY(%s) AND con.contype IN ('p', 'f') ORDER BY c.relname, con.conname", (src.schema, names)):
        if kind == 'p':
            keys[table]['primaryKey'] = list(cols or [])
        else:
            target = ref_table if ref_schema == src.schema else f'{ref_schema}.{ref_table}'
            keys[table]['foreignKeys'].append({'columns': list(cols or []), 'refTable': target, 'refColumns': list(ref_cols or [])})
    return [{'name': n, 'comment': comment, 'columns': columns[n], **keys[n]} for n, comment in found]


def _mysql_catalog(src: SqlSource, requested: list[str] | None) -> list[dict]:
    found = [(r[0], r[1] or None) for r in src.run(
        'SELECT TABLE_NAME, TABLE_COMMENT FROM information_schema.TABLES WHERE TABLE_SCHEMA = %s ORDER BY TABLE_NAME', (src.schema,))]
    found = _select_tables(found, requested)
    names = {n for n, _ in found}
    columns: dict[str, list[dict]] = {n: [] for n in names}
    for table, column, kind, nullable, comment, _ in src.run(
            'SELECT TABLE_NAME, COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE, COLUMN_COMMENT, ORDINAL_POSITION FROM information_schema.COLUMNS '
            'WHERE TABLE_SCHEMA = %s ORDER BY TABLE_NAME, ORDINAL_POSITION', (src.schema,)):
        if table in names:
            columns[table].append({'name': column, 'type': kind, 'nullable': nullable == 'YES', 'comment': comment or None})
    keys: dict[str, dict] = {n: {'primaryKey': [], 'foreignKeys': {}} for n in names}
    for table, constraint, kind, column, _, ref_schema, ref_table, ref_column in src.run(
            'SELECT k.TABLE_NAME, k.CONSTRAINT_NAME, t.CONSTRAINT_TYPE, k.COLUMN_NAME, k.ORDINAL_POSITION, k.REFERENCED_TABLE_SCHEMA, '
            'k.REFERENCED_TABLE_NAME, k.REFERENCED_COLUMN_NAME FROM information_schema.KEY_COLUMN_USAGE k '
            'JOIN information_schema.TABLE_CONSTRAINTS t ON t.CONSTRAINT_SCHEMA = k.CONSTRAINT_SCHEMA AND t.CONSTRAINT_NAME = k.CONSTRAINT_NAME AND t.TABLE_NAME = k.TABLE_NAME '
            "WHERE k.TABLE_SCHEMA = %s AND t.CONSTRAINT_TYPE IN ('PRIMARY KEY', 'FOREIGN KEY') ORDER BY k.TABLE_NAME, k.CONSTRAINT_NAME, k.ORDINAL_POSITION", (src.schema,)):
        if table not in names:
            continue
        if kind == 'PRIMARY KEY':
            keys[table]['primaryKey'].append(column)
        else:
            fk = keys[table]['foreignKeys'].setdefault(constraint, {'columns': [], 'refTable': ref_table if ref_schema == src.schema else f'{ref_schema}.{ref_table}', 'refColumns': []})
            fk['columns'].append(column)
            fk['refColumns'].append(ref_column)
    return [{'name': n, 'comment': comment, 'columns': columns[n], 'primaryKey': keys[n]['primaryKey'], 'foreignKeys': list(keys[n]['foreignKeys'].values())} for n, comment in found]


def _sqlite_catalog(src: SqlSource, requested: list[str] | None) -> list[dict]:
    found = _select_tables([(r[0], None) for r in src.run("SELECT name FROM sqlite_master WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' ORDER BY name", ())], requested)
    out = []
    for name, _ in found:
        info = src.run('SELECT name, type, "notnull", pk FROM pragma_table_info(?) ORDER BY cid', (name,))
        pk = [r[0] for r in sorted((r for r in info if r[3]), key=lambda r: r[3])]
        rowid_alias = len(pk) == 1 and any(r[0] == pk[0] and (r[1] or '').upper() == 'INTEGER' for r in info)
        columns = [{'name': r[0], 'type': r[1] or '', 'nullable': not (r[2] or (rowid_alias and r[0] == pk[0])), 'comment': None} for r in info]
        fks: dict[int, dict] = {}
        for fid, _, ref_table, column, ref_column in src.run('SELECT id, seq, "table", "from", "to" FROM pragma_foreign_key_list(?) ORDER BY id, seq', (name,)):
            fk = fks.setdefault(fid, {'columns': [], 'refTable': ref_table, 'refColumns': []})
            fk['columns'].append(column)
            fk['refColumns'].append(ref_column)
        out.append({'name': name, 'comment': None, 'columns': columns, 'primaryKey': pk, 'foreignKeys': list(fks.values())})
    # A foreign key without explicit parent columns refers to the parent's primary key.
    pks = {t['name']: t['primaryKey'] for t in out}
    for table in out:
        for fk in table['foreignKeys']:
            if any(c is None for c in fk['refColumns']):
                fk['refColumns'] = list(pks.get(fk['refTable'], [])) if len(pks.get(fk['refTable'], [])) == len(fk['columns']) else []
    return out


def _sqlite_session(path: Path, schema: str | None, work: Callable[[SqlSource], dict]) -> dict:
    db = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=5)
    try:
        deadline = time.monotonic() + STATEMENT_TIMEOUT_S * 3
        db.set_progress_handler(lambda: int(time.monotonic() > deadline), 10000)
        db.execute('PRAGMA query_only=ON')

        def authorizer(action, arg1, arg2, database, source):
            if action == sqlite3.SQLITE_PRAGMA:
                return sqlite3.SQLITE_OK if str(arg1).lower() in {'table_info', 'foreign_key_list'} else sqlite3.SQLITE_DENY
            if action in {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ}:
                return sqlite3.SQLITE_OK
            if action == sqlite3.SQLITE_FUNCTION:
                return sqlite3.SQLITE_OK if str(arg2).lower() in {'count', 'like'} else sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_DENY
        db.set_authorizer(authorizer)
        return work(SqlSource(lambda sql, params: db.execute(sql, params).fetchall(), '"', '?', None))
    finally:
        db.close()


def _csv_draft(config: dict, tenant: str | None) -> dict:
    from .capabilities import _file
    path = _file(config, 'path')
    if path.stat().st_size > CSV_MAX_BYTES:
        raise WorkerError('DRAFT_LIMIT_EXCEEDED', 'CSV 文件超过 20 MB，不起草', 413)
    tenant_column = config.get('tenantColumn')
    with path.open(encoding='utf-8-sig', newline='') as f:
        reader = csv.reader(f)
        header = next(reader, None)
        if not header:
            raise WorkerError('DRAFT_SOURCE_EMPTY', 'CSV 文件没有表头', 404)
        if len(header) > MAX_COLUMNS or len(set(header)) != len(header):
            raise WorkerError('DRAFT_LIMIT_EXCEEDED' if len(header) > MAX_COLUMNS else 'DRAFT_SOURCE_NAME_INVALID', 'CSV 表头超过列数上限或有重复列名', 422)
        rows = []
        for index, row in enumerate(reader):
            if index >= CSV_MAX_ROWS:
                raise WorkerError('DRAFT_LIMIT_EXCEEDED', f'CSV 超过 {CSV_MAX_ROWS} 行，不起草', 413)
            record = dict(zip(header, row + [''] * (len(header) - len(row))))
            if tenant_column and tenant_column in record and record[tenant_column] != tenant:
                continue
            rows.append(record)
    scoped = bool(tenant_column and tenant_column in header)
    kinds = {c: _infer([r[c] for r in rows[:CSV_SAMPLE] if r[c] != '']) for c in header}
    nulls = {c: sum(1 for r in rows if r[c] == '') for c in header}
    unparsable = {c: sum(1 for r in rows if r[c] != '' and not _parses(kinds[c], r[c])) for c in header}
    pk = [c for c in header if c.lower() == 'id'][:1]
    total = len(rows)
    stats = {'rowCount': total, 'tenantScoped': scoped, 'columns': {c: {'nulls': nulls[c], 'nullRate': _rate(nulls[c], total)} for c in header},
             'primaryKey': pk, 'foreignKeys': [], 'unparsable': {c: n for c, n in unparsable.items() if n}}
    if pk and total:
        values = [r[pk[0]] for r in rows]
        stats['primaryKeyUnique'] = '' not in values and len(set(values)) == total
    name = path.stem
    catalog = [{'name': name, 'comment': None, 'primaryKey': pk, 'foreignKeys': [],
                'columns': [{'name': c, 'type': kinds[c], 'nullable': nulls[c] > 0 or total == 0, 'comment': None} for c in header]}]
    _check_columns(catalog)
    return {'catalog': catalog, 'profile': {name: stats}, 'schema': None}


CSV_TYPES = {'boolean': 'bool', 'integer': 'integer', 'number': 'numeric', 'date': 'date', 'string': 'text'}


def _infer(values: list[str]) -> str:
    if not values:
        return CSV_TYPES['string']
    for kind in ('boolean', 'integer', 'number', 'date'):
        if all(_parses(CSV_TYPES[kind], v) for v in values):
            return CSV_TYPES[kind]
    return CSV_TYPES['string']


def _parses(kind: str, value: str) -> bool:
    v = value.strip()
    if kind == 'bool':
        return v.lower() in {'true', 'false', 'yes', 'no'}
    if kind == 'integer':
        return re.fullmatch(r'[+-]?\d{1,18}', v) is not None
    if kind == 'numeric':
        return re.fullmatch(r'[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?', v) is not None
    if kind == 'date':
        try:
            (dt.date if len(v) == 10 else dt.datetime).fromisoformat(v)
            return True
        except ValueError:
            return False
    return True


# ----------------------------------------------------------------------------------------------------------- entry point

def _database_draft(config: dict, schema: str | None, tables: list[str] | None, tenant: str | None) -> dict:
    adapter = config['adapter']
    tenant_column = config.get('tenantColumn') or (config.get('governedQuery') or {}).get('tenantColumn')

    def work(src: SqlSource, reader) -> dict:
        catalog = reader(src, tables)
        _check_columns(catalog)
        return {'catalog': catalog, 'profile': src.profile(catalog, tenant_column, tenant), 'schema': src.schema}

    if adapter == 'sqlite':
        from .capabilities import _file
        return _sqlite_session(_file(config, 'database'), None, lambda src: work(src, _sqlite_catalog))
    dsn = config.get('_secrets', {}).get('dsn')
    if adapter == 'postgresql':
        import psycopg
        with psycopg.connect(dsn, connect_timeout=5) as db:
            db.execute('SET TRANSACTION READ ONLY')
            db.execute(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT_S}s'")
            try:
                return work(SqlSource(lambda sql, params: db.execute(sql, params).fetchall(), '"', '%s', schema or 'public'), _postgres_catalog)
            finally:
                db.rollback()
    import pymysql
    from urllib.parse import unquote, urlsplit
    parsed = urlsplit(dsn)
    db = pymysql.connect(host=parsed.hostname, port=parsed.port or 3306, user=unquote(parsed.username or ''), password=unquote(parsed.password or ''),
                         database=parsed.path.lstrip('/'), connect_timeout=5, read_timeout=STATEMENT_TIMEOUT_S, write_timeout=STATEMENT_TIMEOUT_S, autocommit=False)
    try:
        with db.cursor() as cursor:
            cursor.execute('START TRANSACTION READ ONLY')

            def run(sql, params):
                cursor.execute(sql, params)
                return list(cursor.fetchall())
            return work(SqlSource(run, '`', '%s', schema or parsed.path.lstrip('/')), _mysql_catalog)
    finally:
        db.rollback()
        db.close()


def draft_from_config(config: dict, request: dict, tenant: str | None) -> dict:
    schema, tables = _request({'request': request})
    if config.get('adapter') == 'csv':
        if schema is not None or tables is not None:
            raise WorkerError('DRAFT_REQUEST_INVALID', 'CSV 连接只有一个文件，不能指定 schema 或表', 422)
        read = _csv_draft(config, tenant)
    else:
        try:
            read = _database_draft(config, schema, tables, tenant)
        except WorkerError:
            raise
        except Exception as exc:
            # Driver messages can carry host names or SQL; the builder gets a code, operators the Worker log.
            raise WorkerError('DRAFT_SOURCE_UNAVAILABLE', '无法读取数据源结构，请确认连接账号可以读取系统目录和所选的表', 502) from exc
    tenant_column = config.get('tenantColumn') or (config.get('governedQuery') or {}).get('tenantColumn')
    draft = build_draft(read['catalog'], read['profile'], tenant_column)
    structure = [{k: t[k] for k in ('name', 'columns', 'primaryKey', 'foreignKeys')} for t in read['catalog']]
    return {'adapter': config['adapter'], 'schema': read['schema'], **draft, 'profile': read['profile'],
            'sourceDigest': digest(structure), 'profiledAt': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'),
            'classification': 'DRAFT_REQUIRES_DATA_VERIFICATION_AND_INDEPENDENT_REVIEW'}


async def draft(body: dict) -> dict:
    from .authorization import reauthorize
    from .connections import specification
    context, connection = body.get('context', {}), body.get('connection', {})
    await reauthorize(context)
    config = specification(connection, 'read', context)
    if config['adapter'] not in {'postgresql', 'mysql', 'sqlite', 'csv'}:
        raise WorkerError('DRAFT_ADAPTER_UNSUPPORTED', '只能从 PostgreSQL、MySQL、SQLite 或 CSV 连接起草对象模型', 422)
    result = await asyncio.to_thread(draft_from_config, config, body.get('request') or {}, context.get('tenantId'))
    return {'connectionId': connection['id'], **result}
