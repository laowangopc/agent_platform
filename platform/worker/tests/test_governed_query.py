"""Phase 4 slice 4 item 5: governed queries (WrenAI) under the platform's tenant rule and connection governance.

Unit tests need no WrenAI. The contract tests port the 2026-11-19 spike's checks onto the Worker tool and the versioned
adapter; they need UAP_WREN_PYTHON (the separate WrenAI environment) and UAP_GOVERNED_QUERY_TEST_DSN (the TEST_ONLY
database from experiments/wrenai-spike-20261119/setup.sql, read-only role). Without them they are skipped with that
reason; the CI job governed-query provides both.
"""
import json
import os
import subprocess

import pytest

from uap_worker import governed_mdl, governed_query
from uap_worker.common import WorkerError

OBJECT_MODEL = {
    'objectTypes': [
        {'id': 'Branch', 'name': '支行', 'fields': [{'name': 'branch_id', 'type': 'string', 'label': '支行编号'}, {'name': 'name', 'type': 'string'}, {'name': 'region', 'type': 'string', 'label': '区域'}]},
        {'id': 'Loan', 'name': '贷款', 'fields': [{'name': 'loan_id', 'type': 'string'}, {'name': 'branch_id', 'type': 'string', 'refType': 'Branch', 'label': '所属支行'},
                                                 {'name': 'quarter', 'type': 'string'}, {'name': 'balance', 'type': 'number', 'label': '余额'}]},
        {'id': 'Secret', 'fields': [{'name': 'value', 'type': 'string'}]},
    ],
    'relationships': [{'id': 'atBranch', 'source': 'Loan', 'target': 'Branch', 'sourceField': 'branch_id', 'cardinality': 'many'}],
}
GOVERNED = {'tenantColumn': 'tenant_id', 'tables': {'Branch': {'table': 'branches', 'primaryKey': 'branch_id'}, 'Loan': {'table': 'loans', 'primaryKey': 'loan_id'}}}


def config(**extra):
    return {'adapter': 'postgresql', 'effect': 'read', 'maxRows': 100, 'governedQuery': GOVERNED, '_secrets': {'dsn': os.getenv('UAP_GOVERNED_QUERY_TEST_DSN', 'host=127.0.0.1 dbname=x user=y')}, **extra}


def context(tenant='tenant-a'):
    return {'tenantId': tenant, 'subject': 'u', 'objectModel': OBJECT_MODEL}


# ---- unit: no WrenAI needed ----

def test_mdl_exposes_only_administrator_mapped_types_and_puts_the_tenant_rule_on_every_model():
    manifest = governed_mdl.build(OBJECT_MODEL, GOVERNED)
    assert [m['name'] for m in manifest['models']] == ['branches', 'loans']  # Secret is declared by the package but not exposed
    for model in manifest['models']:
        assert model['rowLevelAccessControls'] == [{'name': 'platform_tenant', 'requiredProperties': [{'name': 'session_tenant', 'required': True}], 'condition': 'tenant_id = @session_tenant'}]
        assert model['columns'][0] == {'name': 'tenant_id', 'type': 'varchar'}
    assert manifest['relationships'] == [{'name': 'loans_atBranch', 'models': ['loans', 'branches'], 'joinType': 'MANY_TO_ONE',
                                          'condition': 'loans.branch_id = branches.branch_id AND loans.tenant_id = branches.tenant_id'}]
    one = dict(OBJECT_MODEL, relationships=[dict(OBJECT_MODEL['relationships'][0], cardinality='one')])
    assert governed_mdl.build(one, GOVERNED)['relationships'][0]['joinType'] == 'ONE_TO_ONE'
    default = dict(OBJECT_MODEL, relationships=[])
    assert governed_mdl.build(default, GOVERNED)['relationships'][0]['name'] == 'loans_branch_id'  # reference field without a declared relationship
    assert governed_mdl.manifest_digest(manifest) == governed_mdl.manifest_digest(governed_mdl.build(OBJECT_MODEL, GOVERNED))


@pytest.mark.parametrize('broken', [
    {}, {'tenantColumn': 'tenant_id'}, {'tenantColumn': 'Tenant', 'tables': GOVERNED['tables']}, {**GOVERNED, 'extra': 1},
    {'tenantColumn': 'tenant_id', 'tables': {'Loan': {'table': 'loans; drop', 'primaryKey': 'loan_id'}}},
    {'tenantColumn': 'tenant_id', 'tables': {'Loan': {'table': 'loans', 'primaryKey': 'missing'}}},
    {'tenantColumn': 'tenant_id', 'tables': {'Unknown': {'table': 'x', 'primaryKey': 'id'}}},
    {'tenantColumn': 'tenant_id', 'tables': {'Loan': {'table': 'loans', 'primaryKey': 'loan_id'}, 'Branch': {'table': 'loans', 'primaryKey': 'branch_id'}}},
])
def test_an_invalid_administrator_declaration_is_refused(broken):
    with pytest.raises(WorkerError):
        governed_mdl.build(OBJECT_MODEL, broken)


@pytest.mark.parametrize('tenant', ["tenant-a' OR 1=1", 'a\\b', '', None, 'x' * 200])
def test_the_tenant_literal_refuses_anything_but_a_plain_identifier(tenant):
    with pytest.raises(WorkerError):
        governed_mdl.tenant_literal(tenant)


def test_text_columns_from_the_connector_are_decoded():
    assert governed_query.text_value("b'b1'") == 'b1'
    assert governed_query.text_value("b'\\xe4\\xb8\\x9c'") == '东'
    assert governed_query.text_value('plain') == 'plain' and governed_query.text_value(5) == 5


@pytest.mark.asyncio
async def test_the_standard_image_has_no_governed_query(monkeypatch):
    monkeypatch.delenv('UAP_WREN_PYTHON', raising=False)
    with pytest.raises(WorkerError) as error:
        await governed_query.run(config(), {'sql': 'SELECT 1'}, context())
    assert error.value.code == 'CAPABILITY_UNAVAILABLE'


@pytest.mark.asyncio
async def test_engine_errors_reach_the_agent_as_codes_only(monkeypatch):
    async def fake(request, timeout):
        assert request['tenant'] == "'tenant-a'" and request['limit'] == 11
        return {'ok': False, 'error': {'code': 'GOVERNED_QUERY_OUTSIDE_MODEL', 'phase': 'SQL_EXECUTION'}}
    monkeypatch.setattr(governed_query, 'adapter', fake)
    with pytest.raises(WorkerError) as error:
        await governed_query.run(config(), {'sql': 'SELECT internal_score FROM loans', 'limit': 10}, context())
    assert error.value.code == 'GOVERNED_QUERY_OUTSIDE_MODEL' and 'tenant' not in error.value.message and 'SELECT' not in error.value.message


@pytest.mark.asyncio
@pytest.mark.parametrize('cfg, args, ctx, code', [
    (config(effect='write'), {'sql': 'SELECT 1'}, context(), 'GOVERNED_QUERY_CONFIG_INVALID'),
    (config(adapter='mysql'), {'sql': 'SELECT 1'}, context(), 'GOVERNED_QUERY_CONFIG_INVALID'),
    (config(), {'sql': ''}, context(), 'GOVERNED_QUERY_SQL_INVALID'),
    (config(), {'sql': 'SELECT 1', 'limit': True}, context(), 'GOVERNED_QUERY_SQL_INVALID'),
    (config(), {'sql': 'SELECT 1'}, {'tenantId': 'tenant-a'}, 'GOVERNED_QUERY_MODEL_MISSING'),
    (config(), {'sql': 'SELECT 1'}, context("bad'tenant"), 'GOVERNED_QUERY_TENANT_INVALID'),
])
async def test_platform_checks_run_before_the_engine(monkeypatch, cfg, args, ctx, code):
    async def never(request, timeout):
        raise AssertionError('the engine must not be reached')
    monkeypatch.setattr(governed_query, 'adapter', never)
    with pytest.raises(WorkerError) as error:
        await governed_query.run(cfg, args, ctx)
    assert error.value.code == code


# ---- contract: the spike's checks on the real adapter and a TEST_ONLY database ----

CONTRACT = pytest.mark.skipif(not (os.getenv('UAP_WREN_PYTHON') and os.getenv('UAP_GOVERNED_QUERY_TEST_DSN')),
                              reason='needs UAP_WREN_PYTHON (WrenAI environment) and UAP_GOVERNED_QUERY_TEST_DSN (TEST_ONLY database); the governed-query CI job provides both')


async def rows(sql, tenant='tenant-a', limit=100):
    return (await governed_query.run(config(), {'sql': sql, 'limit': limit}, context(tenant)))['rows']


async def refused(sql, tenant='tenant-a'):
    with pytest.raises(WorkerError) as error:
        await governed_query.run(config(), {'sql': sql}, context(tenant))
    return error.value.code


TOTALS = 'SELECT branch_id, SUM(balance) AS total FROM loans GROUP BY branch_id ORDER BY branch_id'


@CONTRACT
@pytest.mark.asyncio
async def test_contract_tenants_see_only_their_rows_with_text_decoded():
    assert await rows(TOTALS) == [{'branch_id': 'b1', 'total': '350.50'}, {'branch_id': 'b2', 'total': '120.00'}]
    assert await rows(TOTALS, 'tenant-b') == [{'branch_id': 'b1', 'total': '9999.00'}]


@CONTRACT
@pytest.mark.asyncio
async def test_contract_a_join_through_the_relationship_keeps_both_sides_in_the_tenant():
    sql = 'SELECT b.region, SUM(l.balance) AS total FROM loans l JOIN branches b ON l.branch_id = b.branch_id GROUP BY b.region ORDER BY b.region'
    assert await rows(sql) == [{'region': 'east', 'total': '350.50'}, {'region': 'west', 'total': '120.00'}]


@CONTRACT
@pytest.mark.asyncio
async def test_contract_the_row_limit_is_applied_and_reported():
    out = await governed_query.run(config(), {'sql': 'SELECT loan_id FROM loans ORDER BY loan_id', 'limit': 2}, context())
    assert out['rowCount'] == 2 and out['truncated'] is True and len(out['mdlDigest']) == 64 and out['engine']['wren-core-py'] == '0.8.2'


@CONTRACT
@pytest.mark.asyncio
async def test_contract_only_model_columns_and_tables_are_reachable():
    out = await governed_query.run(config(), {'sql': 'SELECT * FROM loans', 'limit': 1}, context())
    assert out['columns'] == ['tenant_id', 'loan_id', 'branch_id', 'quarter', 'balance']
    assert await refused('SELECT interest_rate FROM loans') == 'GOVERNED_QUERY_OUTSIDE_MODEL'
    assert await refused('SELECT internal_score FROM loans') == 'GOVERNED_QUERY_OUTSIDE_MODEL'  # in the database, not in the MDL
    assert await refused('SELECT * FROM platform_secrets') == 'GOVERNED_QUERY_OUTSIDE_MODEL'
    assert await refused('SELECT usename FROM pg_catalog.pg_user') == 'GOVERNED_QUERY_OUTSIDE_MODEL'


@CONTRACT
@pytest.mark.asyncio
@pytest.mark.parametrize('statement', ['DELETE FROM loans', 'UPDATE loans SET balance = 0', "INSERT INTO loans VALUES ('tenant-a','x','b1','2026Q3',1)", 'DROP TABLE loans'])
async def test_contract_writes_are_refused(statement):
    assert await refused(statement) == 'GOVERNED_QUERY_WRITE_DENIED'


@CONTRACT
def test_contract_the_engine_itself_requires_and_validates_the_tenant():
    manifest = governed_mdl.encode(governed_mdl.build(OBJECT_MODEL, GOVERNED))
    def call(tenant):
        request = {'operation': 'plan', 'mdl': manifest, 'connection': governed_query.connection_parts(os.environ['UAP_GOVERNED_QUERY_TEST_DSN']), 'sql': TOTALS, 'tenant': tenant}
        done = subprocess.run([os.environ['UAP_WREN_PYTHON'], '-I', str(governed_query.ADAPTER)], input=json.dumps(request), capture_output=True, text=True, timeout=60)
        return json.loads(done.stdout.strip().splitlines()[-1])
    assert call(None)['error']['code'] == 'GOVERNED_QUERY_TENANT_REQUIRED'
    assert call("'tenant-a' OR 1=1")['error']['code'] == 'GOVERNED_QUERY_TENANT_REQUIRED'
    planned = call("'tenant-a'")
    assert planned['ok'] is True and "tenant_id = 'tenant-a'" in planned['planned']


@CONTRACT
@pytest.mark.parametrize('dialect', ['mysql', 'oracle'])
def test_contract_rewrites_to_other_dialects_without_a_connection(dialect):
    manifest = governed_mdl.encode(governed_mdl.build(OBJECT_MODEL, GOVERNED, data_source=dialect))
    request = {'operation': 'transpile', 'mdl': manifest, 'dataSource': dialect, 'sql': TOTALS, 'tenant': "'tenant-a'"}
    done = subprocess.run([os.environ['UAP_WREN_PYTHON'], '-I', str(governed_query.ADAPTER)], input=json.dumps(request), capture_output=True, text=True, timeout=60)
    out = json.loads(done.stdout.strip().splitlines()[-1])
    assert out['ok'] is True and 'tenant-a' in out['planned']


@CONTRACT
def test_contract_the_read_only_role_refuses_writes_outside_the_engine():
    import psycopg
    with psycopg.connect(os.environ['UAP_GOVERNED_QUERY_TEST_DSN']) as db:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute('DELETE FROM loans')
