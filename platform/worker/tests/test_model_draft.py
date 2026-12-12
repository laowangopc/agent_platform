"""Drafting an object model from a data source (refactor phase 4, slice 4, item 4).

Unit tests cover the draft rules, the request checks, CSV and SQLite end to end, and MySQL through a fake driver.
The PostgreSQL contract tests need UAP_MODEL_DRAFT_TEST_DSN, a TEST_ONLY database loaded from
fixtures/model_draft_setup.sql and reached as its draft_reader role; the governed-query CI job provides it.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import types
from pathlib import Path

import pytest

from uap_worker import model_draft
from uap_worker.common import WorkerError

CONTRACT_KEYS = {
    'objectType': {'id', 'name', 'description', 'fields'},
    'field': {'name', 'label', 'type', 'required', 'refType'},
    'relationship': {'id', 'label', 'source', 'target', 'sourceField', 'cardinality'},
}
PG = pytest.mark.skipif(not os.getenv('UAP_MODEL_DRAFT_TEST_DSN'),
                        reason='needs UAP_MODEL_DRAFT_TEST_DSN (TEST_ONLY database from fixtures/model_draft_setup.sql); the governed-query CI job provides it')


def strip(draft: dict) -> dict:
    """What Studio merges: the draft without its preview-only draftSource annotations."""
    clean = json.loads(json.dumps({'objectTypes': draft['objectTypes'], 'relationships': draft['relationships']}))
    for t in clean['objectTypes']:
        t.pop('draftSource')
        for f in t['fields']:
            f.pop('draftSource')
    for r in clean['relationships']:
        r.pop('draftSource')
    return clean


def assert_contract_shape(draft: dict) -> None:
    clean = strip(draft)
    ids = [t['id'] for t in clean['objectTypes']]
    assert len(ids) == len(set(ids))
    for t in clean['objectTypes']:
        assert set(t) <= CONTRACT_KEYS['objectType'] and model_draft.PACKAGE_ID.fullmatch(t['id'])
        names = [f['name'] for f in t['fields']]
        assert len(names) == len(set(names))
        for f in t['fields']:
            assert set(f) <= CONTRACT_KEYS['field'] and model_draft.PACKAGE_ID.fullmatch(f['name'])
            assert f['type'] in {'string', 'number', 'integer', 'boolean', 'date'}
            if 'refType' in f:
                assert f['refType'] in ids and f['type'] == 'string'
    rel_ids = [r['id'] for r in clean['relationships']]
    assert len(rel_ids) == len(set(rel_ids))
    for r in clean['relationships']:
        assert set(r) <= CONTRACT_KEYS['relationship']
        source = next(t for t in clean['objectTypes'] if t['id'] == r['source'])
        assert next(f for f in source['fields'] if f['name'] == r['sourceField'])['refType'] == r['target']


# ------------------------------------------------------------------------------------------------------------ rules

@pytest.mark.parametrize('source,expected', [
    ('integer', ('integer', True)), ('bigint', ('integer', True)), ('smallint', ('integer', True)), ('INT(11)', ('integer', True)), ('serial', ('integer', True)),
    ('numeric(18,2)', ('number', True)), ('double precision', ('number', True)), ('REAL', ('number', True)), ('decimal(10,0)', ('number', True)), ('money', ('number', True)),
    ('boolean', ('boolean', True)), ('tinyint(1)', ('boolean', True)), ('bool', ('boolean', True)),
    ('date', ('date', True)), ('timestamp with time zone', ('date', True)), ('DATETIME', ('date', True)),
    ('text', ('string', True)), ('character varying(30)', ('string', True)), ('uuid', ('string', True)), ('VARCHAR(10)', ('string', True)),
    ('text[]', ('string', False)), ('interval', ('string', False)), ('bytea', ('string', False)), ('jsonb', ('string', False)), ('', ('string', False)), ('BLOB', ('string', False)),
])
def test_field_types(source, expected):
    assert model_draft.field_type(source) == expected


def test_names_follow_the_package_id_rules():
    assert model_draft.type_id('customer_accounts') == 'CustomerAccounts'
    assert model_draft.type_id('2024 sales') == 'T2024Sales'
    assert model_draft.type_id('客户') == 'Object'
    assert model_draft.field_name('home_branch') == 'home_branch'
    assert model_draft.field_name('Display Name') == 'Display_Name'
    assert model_draft.field_name('_hidden') == 'hidden'
    assert model_draft.field_name('客户名') == 'field'


def catalog():
    return [
        {'name': 'branches', 'comment': '网点', 'primaryKey': ['branch_id'], 'foreignKeys': [],
         'columns': [{'name': 'branch_id', 'type': 'text', 'nullable': False, 'comment': None}, {'name': 'name', 'type': 'text', 'nullable': False, 'comment': '网点名称'}]},
        {'name': 'customers', 'comment': None, 'primaryKey': ['customer_id'],
         'foreignKeys': [{'columns': ['home_branch'], 'refTable': 'branches', 'refColumns': ['branch_id']},
                         {'columns': ['a', 'b'], 'refTable': 'branches', 'refColumns': ['x', 'y']},
                         {'columns': ['region'], 'refTable': 'other.regions', 'refColumns': ['id']}],
         'columns': [{'name': 'customer_id', 'type': 'text', 'nullable': False, 'comment': None}, {'name': 'home_branch', 'type': 'integer', 'nullable': False, 'comment': '开户网点'},
                     {'name': 'region', 'type': 'text', 'nullable': True, 'comment': None}, {'name': 'a', 'type': 'text', 'nullable': True, 'comment': None},
                     {'name': 'b', 'type': 'text', 'nullable': True, 'comment': None}, {'name': 'Bad Name', 'type': 'jsonb', 'nullable': True, 'comment': None}]},
        {'name': 'orders', 'comment': None, 'primaryKey': [], 'foreignKeys': [{'columns': ['home_branch'], 'refTable': 'branches', 'refColumns': ['branch_id']}],
         'columns': [{'name': 'home_branch', 'type': 'text', 'nullable': True, 'comment': None}]},
    ]


def test_draft_rules():
    profile = {'customers': {'rowCount': 4, 'primaryKey': ['customer_id'], 'primaryKeyUnique': True,
                             'foreignKeys': [{'column': 'home_branch', 'refTable': 'branches', 'orphans': 1, 'orphanRate': 0.25}]},
               'branches': {'rowCount': 0}, 'orders': {'rowCount': 1, 'tenantScoped': True}}
    draft = model_draft.build_draft(catalog(), profile, 'tenant_id')
    assert_contract_shape(draft)
    types_ = {t['id']: t for t in draft['objectTypes']}
    assert list(types_) == ['Branches', 'Customers', 'Orders']
    assert types_['Branches']['name'] == '网点' and types_['Branches']['description'] == '网点' and types_['Customers']['name'] == 'customers'
    fields = {f['name']: f for f in types_['Customers']['fields']}
    assert fields['home_branch'] == {'name': 'home_branch', 'label': '开户网点', 'type': 'string', 'required': True, 'refType': 'Branches',
                                     'draftSource': {'table': 'customers', 'column': 'home_branch', 'sourceType': 'integer'}}
    assert 'refType' not in fields['region'] and 'refType' not in fields['a']
    assert fields['Bad_Name']['draftSource']['column'] == 'Bad Name'
    # Two tables with the same reference field name: the second relationship id is qualified.
    assert [(r['id'], r['source'], r['target'], r['cardinality']) for r in draft['relationships']] == [
        ('home_branch', 'Customers', 'Branches', 'many'), ('Orders_home_branch', 'Orders', 'Branches', 'many')]
    codes = {(f['code'], f['table'], f.get('column')) for f in draft['findings']}
    assert codes >= {('FK_COMPOSITE_SKIPPED', 'customers', 'a,b'), ('FK_TARGET_NOT_DRAFTED', 'customers', 'region'), ('NAME_RENAMED', 'customers', 'Bad Name'),
                     ('NO_PRIMARY_KEY', 'orders', None), ('EMPTY_TABLE', 'branches', None), ('FK_ORPHANS', 'customers', 'home_branch'), ('TENANT_SCOPED', 'orders', None)}
    assert ('TYPE_UNMAPPED', 'customers', 'Bad Name') in codes and not any(c[0] == 'NAME_RENAMED' and c[2] is None for c in codes)
    assert all(f['message'] and f['severity'] in {'warning', 'info'} for f in draft['findings'])
    suggestion = draft['governedQuerySuggestion']
    assert suggestion['tenantColumn'] == 'tenant_id' and set(suggestion['tables']) == {'Branches', 'Customers'}
    assert suggestion['tables']['Customers']['columns'] == {'customer_id': 'customer_id', 'home_branch': 'home_branch', 'region': 'region', 'a': 'a', 'b': 'b'}


def test_a_key_that_is_also_the_primary_key_is_one_to_one_and_ids_start_with_a_letter():
    tables = [{'name': 'people', 'comment': None, 'primaryKey': ['id'], 'foreignKeys': [], 'columns': [{'name': 'id', 'type': 'int', 'nullable': False, 'comment': None}]},
              {'name': 'profiles', 'comment': None, 'primaryKey': ['person'], 'columns': [{'name': 'person', 'type': 'int', 'nullable': False, 'comment': None},
                                                                                          {'name': '2nd', 'type': 'int', 'nullable': True, 'comment': None}],
               'foreignKeys': [{'columns': ['person'], 'refTable': 'people', 'refColumns': ['id']}, {'columns': ['2nd'], 'refTable': 'people', 'refColumns': ['id']}]}]
    draft = model_draft.build_draft(tables, {})
    assert [(r['id'], r['sourceField'], r['cardinality']) for r in draft['relationships']] == [('person', 'person', 'one'), ('r_2nd', '2nd', 'many')]


def test_colliding_type_names_are_made_unique_and_reported():
    tables = [{'name': n, 'comment': None, 'primaryKey': ['id'], 'foreignKeys': [], 'columns': [{'name': 'id', 'type': 'int', 'nullable': False, 'comment': None}]}
              for n in ('order_items', 'order-items')]
    draft = model_draft.build_draft(tables, {})
    assert [t['id'] for t in draft['objectTypes']] == ['OrderItems', 'OrderItems_2']
    assert [f['table'] for f in draft['findings'] if f['code'] == 'NAME_RENAMED'] == ['order-items']


@pytest.mark.parametrize('request_', [{'other': 1}, {'tables': []}, {'tables': ['a', 'a']}, {'tables': ['x"; drop']}, {'tables': ['t'] * 51},
                                      {'schema': 'bad"name'}, {'schema': 3}, {'tables': 'customers'}])
def test_request_is_checked(request_):
    with pytest.raises(WorkerError) as e:
        model_draft._request({'request': request_})
    assert e.value.code == 'DRAFT_REQUEST_INVALID'


def assert_no_values(result: dict, secrets) -> None:
    text = json.dumps(result, ensure_ascii=False)
    for value in secrets:
        assert value not in text, value


# ------------------------------------------------------------------------------------------------------------ SQLite

@pytest.fixture
def sqlite_source(tmp_path, monkeypatch):
    root = tmp_path / 'data'
    root.mkdir()
    db = sqlite3.connect(root / 'shop.db')
    db.executescript("""
        CREATE TABLE branches (branch_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, name TEXT NOT NULL);
        CREATE TABLE customers (id INTEGER PRIMARY KEY, tenant_id TEXT NOT NULL, full_name VARCHAR(40) NOT NULL, balance REAL, joined DATE,
                                home_branch TEXT REFERENCES branches(branch_id), payload BLOB);
        CREATE TABLE lines (order_id INTEGER, line_no INTEGER, sku TEXT, PRIMARY KEY (order_id, line_no));
        CREATE VIEW rich AS SELECT id FROM customers WHERE balance > 10;
        INSERT INTO branches VALUES ('b1', 'tenant-a', 'SECRETVALUE east'), ('b9', 'tenant-b', 'SECRETVALUE north');
        INSERT INTO customers VALUES (1, 'tenant-a', 'SECRETVALUE Ada', 12.5, '2020-01-01', 'b1', NULL), (2, 'tenant-a', 'SECRETVALUE Bo', NULL, NULL, 'b9', NULL),
                                     (3, 'tenant-a', 'SECRETVALUE Cy', 1, NULL, 'nowhere', NULL), (4, 'tenant-b', 'SECRETVALUE Di', 99, NULL, 'b9', NULL);
    """)
    db.commit()
    db.close()
    monkeypatch.setenv('UAP_CONNECTION_FILE_ROOTS', str(root))

    async def allowed(context):
        return {'allowed': True}
    monkeypatch.setattr('uap_worker.authorization.reauthorize', allowed)
    return root


def connection(root, **config):
    adapter = config.pop('adapter', 'sqlite')
    return {'id': 'conn-1', 'adapter': adapter, 'config': {'root': str(root), 'database': str(root / 'shop.db'), 'tenants': ['tenant-a'], 'effect': 'read', **config}}


CONTEXT = {'tenantId': 'tenant-a', 'subject': 'builder-1'}


@pytest.mark.asyncio
async def test_sqlite_draft_end_to_end(sqlite_source):
    result = await model_draft.draft({'connection': connection(sqlite_source, tenantColumn='tenant_id'), 'context': CONTEXT, 'request': {}})
    assert result['connectionId'] == 'conn-1' and result['adapter'] == 'sqlite' and result['classification'].startswith('DRAFT_REQUIRES')
    assert_contract_shape(result)
    types_ = {t['id']: t for t in result['objectTypes']}
    assert set(types_) == {'Branches', 'Customers', 'Lines', 'Rich'}
    fields = {f['name']: f for f in types_['Customers']['fields']}
    assert {n: (f['type'], f['required']) for n, f in fields.items()} == {
        'id': ('integer', True), 'tenant_id': ('string', True), 'full_name': ('string', True), 'balance': ('number', False), 'joined': ('date', False),
        'home_branch': ('string', False), 'payload': ('string', False)}
    assert fields['home_branch']['refType'] == 'Branches'
    assert types_['Lines']['draftSource']['primaryKey'] == ['order_id', 'line_no']
    profile = result['profile']
    # Tenant-scoped counts; b9 belongs to tenant-b, so customer 2 is an orphan for tenant-a, as is customer 3.
    assert profile['customers']['rowCount'] == 3 and profile['customers']['tenantScoped'] is True
    assert profile['customers']['columns']['balance'] == {'nulls': 1, 'nullRate': 0.3333}
    assert profile['customers']['foreignKeys'] == [{'column': 'home_branch', 'refTable': 'branches', 'orphans': 2, 'orphanRate': 0.6667}]
    assert profile['customers']['primaryKeyUnique'] is True and profile['lines']['rowCount'] == 0 and profile['lines']['tenantScoped'] is False
    codes = {(f['code'], f['table']) for f in result['findings']}
    assert {('FK_ORPHANS', 'customers'), ('EMPTY_TABLE', 'lines'), ('NO_PRIMARY_KEY', 'rich'), ('TENANT_SCOPED', 'customers')} <= codes
    assert result['sourceDigest'] and result['profiledAt']
    assert_no_values(result, ['SECRETVALUE', 'nowhere', '12.5', '2020-01-01'])


@pytest.mark.asyncio
async def test_sqlite_draft_selected_tables_and_missing_table(sqlite_source):
    result = await model_draft.draft({'connection': connection(sqlite_source), 'context': CONTEXT, 'request': {'tables': ['customers']}})
    assert [t['id'] for t in result['objectTypes']] == ['Customers']
    # The referenced table is outside the draft, so no relationship is produced and the builder is told why.
    assert result['relationships'] == [] and any(f['code'] == 'FK_TARGET_NOT_DRAFTED' for f in result['findings'])
    assert result['profile']['customers']['rowCount'] == 4 and result['profile']['customers']['tenantScoped'] is False
    with pytest.raises(WorkerError) as e:
        await model_draft.draft({'connection': connection(sqlite_source), 'context': CONTEXT, 'request': {'tables': ['customers', 'absent']}})
    assert e.value.code == 'DRAFT_TABLE_NOT_FOUND' and 'absent' in e.value.message


def test_sqlite_session_cannot_write_or_attach(sqlite_source):
    def attempt(src):
        for sql in ("ATTACH DATABASE ':memory:' AS x", 'DELETE FROM customers', "SELECT load_extension('x')", 'PRAGMA writable_schema=ON', 'CREATE TABLE t (a)'):
            with pytest.raises(sqlite3.DatabaseError):
                src.run(sql, ())
        return {}
    model_draft._sqlite_session(sqlite_source / 'shop.db', None, attempt)
    db = sqlite3.connect(sqlite_source / 'shop.db')
    assert db.execute('SELECT count(*) FROM customers').fetchone()[0] == 4


@pytest.mark.asyncio
async def test_sqlite_column_limit(sqlite_source):
    db = sqlite3.connect(sqlite_source / 'shop.db')
    db.execute('CREATE TABLE wide (' + ', '.join(f'c{i} TEXT' for i in range(model_draft.MAX_COLUMNS + 1)) + ')')
    db.commit()
    db.close()
    with pytest.raises(WorkerError) as e:
        await model_draft.draft({'connection': connection(sqlite_source), 'context': CONTEXT, 'request': {'tables': ['wide']}})
    assert e.value.code == 'DRAFT_LIMIT_EXCEEDED'


# ------------------------------------------------------------------------------------------- connection checks still apply

@pytest.mark.asyncio
async def test_connection_checks_apply(sqlite_source, tmp_path, monkeypatch):
    cases = [
        ({'tenants': ['tenant-b']}, 'CONNECTION_SCOPE_REQUIRED'),
        ({'effect': 'write'}, 'CONNECTION_EFFECT_DENIED'),
        ({'root': str(tmp_path)}, 'CONNECTION_PATH_DENIED'),
    ]
    for override, code in cases:
        with pytest.raises(WorkerError) as e:
            spec = connection(sqlite_source)
            spec['config'].update(override)
            await model_draft.draft({'connection': spec, 'context': CONTEXT})
        assert e.value.code == code
    monkeypatch.setenv('UAP_CONNECTION_ALLOWED_HOSTS', 'api.example.test')
    with pytest.raises(WorkerError) as e:
        await model_draft.draft({'connection': {'id': 'h', 'adapter': 'http', 'config': {'url': 'https://api.example.test/x', 'allowedHosts': ['api.example.test'], 'tenants': ['tenant-a']}},
                                 'context': CONTEXT})
    assert e.value.code == 'DRAFT_ADAPTER_UNSUPPORTED'

    async def denied(context):
        raise WorkerError('AUTHORIZATION_DENIED', 'denied', 403)
    monkeypatch.setattr('uap_worker.authorization.reauthorize', denied)
    with pytest.raises(WorkerError) as e:
        await model_draft.draft({'connection': connection(sqlite_source), 'context': CONTEXT})
    assert e.value.code == 'AUTHORIZATION_DENIED'


def test_driver_errors_return_a_code_only(monkeypatch):
    fake = types.SimpleNamespace(connect=lambda *a, **k: (_ for _ in ()).throw(RuntimeError('could not connect to secret-host.internal as admin')))
    monkeypatch.setitem(sys.modules, 'psycopg', fake)
    with pytest.raises(WorkerError) as e:
        model_draft.draft_from_config({'adapter': 'postgresql', '_secrets': {'dsn': 'host=secret-host.internal'}}, {}, 'tenant-a')
    assert e.value.code == 'DRAFT_SOURCE_UNAVAILABLE' and 'secret-host' not in e.value.message and e.value.status == 502


# ------------------------------------------------------------------------------------------------------------ CSV

@pytest.mark.asyncio
async def test_csv_draft(sqlite_source):
    (sqlite_source / 'staff.csv').write_text(
        'id,tenant_id,name,age,salary,active,hired,notes\n'
        '1,tenant-a,SECRETVALUE Ann,30,1000.5,true,2020-01-02,\n'
        '2,tenant-a,SECRETVALUE Ben,41,2000,false,2021-03-04,x\n'
        '2,tenant-a,SECRETVALUE Cat,,300,yes,2022-05-06,\n'
        '9,tenant-b,SECRETVALUE Dee,50,9,no,2023-07-08,\n', encoding='utf-8')
    conn = {'id': 'csv-1', 'adapter': 'csv', 'config': {'root': str(sqlite_source), 'path': str(sqlite_source / 'staff.csv'), 'tenants': ['tenant-a'], 'tenantColumn': 'tenant_id'}}
    result = await model_draft.draft({'connection': conn, 'context': CONTEXT})
    assert_contract_shape(result)
    [staff] = result['objectTypes']
    assert staff['id'] == 'Staff'
    assert {f['name']: (f['type'], f['required']) for f in staff['fields']} == {
        'id': ('integer', True), 'tenant_id': ('string', True), 'name': ('string', True), 'age': ('integer', False), 'salary': ('number', True),
        'active': ('boolean', True), 'hired': ('date', True), 'notes': ('string', False)}
    stats = result['profile']['staff']
    assert stats['rowCount'] == 3 and stats['tenantScoped'] is True and stats['primaryKeyUnique'] is False and stats['columns']['notes']['nulls'] == 2
    assert any(f['code'] == 'PRIMARY_KEY_NOT_UNIQUE' for f in result['findings'])
    assert_no_values(result, ['SECRETVALUE', '1000.5', '2020-01-02'])
    with pytest.raises(WorkerError) as e:
        await model_draft.draft({'connection': conn, 'context': CONTEXT, 'request': {'tables': ['staff']}})
    assert e.value.code == 'DRAFT_REQUEST_INVALID'


@pytest.mark.asyncio
async def test_csv_values_beyond_the_sample_are_counted_as_unparsable(sqlite_source, monkeypatch):
    monkeypatch.setattr(model_draft, 'CSV_SAMPLE', 2)
    (sqlite_source / 'm.csv').write_text('id,amount\n1,10\n2,11\n3,SECRETVALUE\n', encoding='utf-8')
    conn = {'id': 'csv-2', 'adapter': 'csv', 'config': {'root': str(sqlite_source), 'path': str(sqlite_source / 'm.csv'), 'tenants': ['tenant-a']}}
    result = await model_draft.draft({'connection': conn, 'context': CONTEXT})
    assert result['profile']['m']['unparsable'] == {'amount': 1}
    assert any(f['code'] == 'CSV_UNPARSABLE' and f['column'] == 'amount' for f in result['findings'])
    assert_no_values(result, ['SECRETVALUE'])


# ------------------------------------------------------------------------------------------------------------ MySQL

class FakeMySQL:
    """Answers the catalog and profile queries the MySQL path sends; records every statement."""

    def __init__(self):
        self.statements = []

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.statements.append((sql, params))
        if 'information_schema.TABLES' in sql:
            self.rows = [('branches', '网点'), ('customers', '')]
        elif 'information_schema.COLUMNS' in sql:
            self.rows = [('branches', 'branch_id', 'varchar(10)', 'NO', '', 1), ('branches', 'tenant_id', 'varchar(20)', 'NO', '', 2),
                         ('customers', 'id', 'int(11)', 'NO', '', 1), ('customers', 'tenant_id', 'varchar(20)', 'NO', '', 2),
                         ('customers', 'vip', 'tinyint(1)', 'NO', '贵宾', 3), ('customers', 'branch_id', 'varchar(10)', 'YES', '', 4),
                         ('other', 'x', 'int', 'NO', '', 1)]
        elif 'KEY_COLUMN_USAGE' in sql:
            self.rows = [('branches', 'PRIMARY', 'PRIMARY KEY', 'branch_id', 1, None, None, None), ('customers', 'PRIMARY', 'PRIMARY KEY', 'id', 1, None, None, None),
                         ('customers', 'fk_branch', 'FOREIGN KEY', 'branch_id', 1, 'shop', 'branches', 'branch_id')]
        elif sql.startswith('SELECT count(*), '):
            self.rows = [(5, 5, 5, 5, 4)] if 'customers' in sql else [(2, 2, 2)]
        elif 'DISTINCT' in sql:
            self.rows = [(5,)] if 'customers' in sql else [(2,)]
        elif 'NOT EXISTS' in sql:
            self.rows = [(1,)]
        else:
            self.rows = []

    def fetchall(self):
        return self.rows

    def rollback(self):
        pass

    def close(self):
        pass


def test_mysql_path_with_a_fake_driver(monkeypatch):
    fake = FakeMySQL()
    monkeypatch.setitem(sys.modules, 'pymysql', types.SimpleNamespace(connect=lambda **kw: fake))
    result = model_draft.draft_from_config({'adapter': 'mysql', 'tenantColumn': 'tenant_id', '_secrets': {'dsn': 'mysql://reader:pw@db.example.test/shop'}}, {}, 'tenant-a')
    assert_contract_shape(result)
    assert result['schema'] == 'shop' and [t['id'] for t in result['objectTypes']] == ['Branches', 'Customers']
    customers = next(t for t in result['objectTypes'] if t['id'] == 'Customers')
    assert {f['name']: (f['type'], f['required'], f['label']) for f in customers['fields']}['vip'] == ('boolean', True, '贵宾')
    assert [(r['source'], r['target'], r['sourceField']) for r in result['relationships']] == [('Customers', 'Branches', 'branch_id')]
    assert result['profile']['customers']['columns']['branch_id']['nulls'] == 1 and result['profile']['customers']['foreignKeys'][0]['orphans'] == 1
    sql = [s for s, _ in fake.statements]
    assert sql[0] == 'START TRANSACTION READ ONLY'
    assert any('`shop`.`customers`' in s and '`tenant_id` = %s' in s for s in sql)
    assert all(p in (None, (), ('tenant-a',), ('shop',)) for _, p in fake.statements)


# ------------------------------------------------------------------------------------------------- PostgreSQL contract

def pg_config(**extra):
    return {'adapter': 'postgresql', '_secrets': {'dsn': os.environ['UAP_MODEL_DRAFT_TEST_DSN']}, **extra}


@PG
def test_postgres_catalog_profile_and_privileges():
    result = model_draft.draft_from_config(pg_config(tenantColumn='tenant_id'), {'schema': 'draft_demo'}, 'tenant-a')
    assert_contract_shape(result)
    types_ = {t['id']: t for t in result['objectTypes']}
    # hidden_table is not granted to the reader role; secret_note has no column grant.
    assert set(types_) == {'AuditLog', 'Branches', 'Customers'}
    fields = {f['name']: f for f in types_['Customers']['fields']}
    assert 'secret_note' not in fields and fields['full_name']['label'] == '客户姓名' and types_['Customers']['name'] == '客户'
    assert {n: f['type'] for n, f in fields.items()} == {'tenant_id': 'string', 'customer_id': 'string', 'full_name': 'string', 'risk_level': 'integer', 'home_branch': 'string',
                                                          'vip': 'boolean', 'balance': 'number', 'created_at': 'date', 'tags': 'string', 'Display_Name': 'string'}
    assert fields['home_branch']['refType'] == 'Branches' and fields['vip']['required'] is True and fields['balance']['required'] is False
    assert [(r['id'], r['source'], r['target']) for r in result['relationships']] == [('home_branch', 'Customers', 'Branches')]
    stats = result['profile']['customers']
    # Tenant-a: four customers; "gone" does not exist and b9 belongs to tenant-b.
    assert stats['rowCount'] == 4 and stats['tenantScoped'] is True and stats['primaryKeyUnique'] is True
    assert stats['foreignKeys'] == [{'column': 'home_branch', 'refTable': 'branches', 'orphans': 2, 'orphanRate': 0.5}]
    assert stats['columns']['risk_level'] == {'nulls': 1, 'nullRate': 0.25}
    codes = {(f['code'], f['table'], f.get('column')) for f in result['findings']}
    assert {('NO_PRIMARY_KEY', 'audit_log', None), ('FK_ORPHANS', 'customers', 'home_branch'), ('TYPE_UNMAPPED', 'customers', 'tags'),
            ('NAME_RENAMED', 'customers', 'Display Name')} <= codes
    assert result['governedQuerySuggestion']['tenantColumn'] == 'tenant_id' and result['governedQuerySuggestion']['tables']['Branches']['primaryKey'] == 'branch_id'
    assert_no_values(result, ['LEAKCHECK', '100.50', 'gone', '2020-01-01'])
    # The semantic engine's ModelDraftGenerationTest runs the item-1 generator over exactly this merged draft.
    fixture = Path(__file__).resolve().parents[2] / 'semantic' / 'src' / 'test' / 'resources' / 'model-draft-postgres.json'
    assert strip(result) == json.loads(fixture.read_text(encoding='utf-8'))


@PG
def test_postgres_selected_tables_unscoped_and_not_found():
    result = model_draft.draft_from_config(pg_config(), {'schema': 'draft_demo', 'tables': ['branches']}, 'tenant-a')
    assert [t['id'] for t in result['objectTypes']] == ['Branches'] and result['profile']['branches']['rowCount'] == 3
    for request in ({'schema': 'draft_demo', 'tables': ['hidden_table']}, {'schema': 'public', 'tables': ['branches']}):
        with pytest.raises(WorkerError) as e:
            model_draft.draft_from_config(pg_config(), request, 'tenant-a')
        assert e.value.code == 'DRAFT_TABLE_NOT_FOUND'


@PG
def test_postgres_session_is_read_only():
    import psycopg
    with psycopg.connect(os.environ['UAP_MODEL_DRAFT_TEST_DSN']) as db:
        db.execute('SET TRANSACTION READ ONLY')
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            db.execute("INSERT INTO draft_demo.branches VALUES ('tenant-a','zz','x',NULL)")


def test_route_requires_the_service_token(sqlite_source, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from uap_worker.app import app
    token = 'TEST_ONLY_' + os.urandom(8).hex()
    monkeypatch.setenv('UAP_SERVICE_TOKEN', token)
    monkeypatch.setenv('UAP_WORKER_DATA', str(tmp_path / 'worker'))
    body = {'connection': connection(sqlite_source), 'context': CONTEXT, 'request': {'tables': ['branches']}}
    with TestClient(app) as client:
        assert client.post('/connections/draft-model', json=body).status_code == 401
        response = client.post('/connections/draft-model', json=body, headers={'X-UAP-Service-Token': token})
    assert response.status_code == 200 and [t['id'] for t in response.json()['objectTypes']] == ['Branches']
