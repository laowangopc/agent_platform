"""WrenAI governed-query spike (TEST_ONLY). Hand-written SQL stands in for model output; no model is called.

Run:  python -B spike.py --output results.json   (needs the TEST_ONLY database from setup.sql)
"""
import argparse
import json
import subprocess
import sys
from importlib.metadata import version

from mdl import encode, mdl_from_package
from wren.engine import WrenEngine

CONN = {'host': '127.0.0.1', 'port': '55433', 'database': 'wren_spike', 'user': 'spike_reader', 'password': 'spike-reader-test-only'}


def tenant(value):
    """The platform, not the agent, supplies the tenant: quoted as a SQL string literal, quotes rejected."""
    if "'" in value or '\\' in value:
        raise ValueError('tenant id must not contain quotes')
    return {'session_tenant': "'" + value + "'"}


def text(value):
    return value.decode() if isinstance(value, bytes) else value


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    package = json.load(open('domain-package.json', encoding='utf-8'))
    manifest = mdl_from_package(package)
    engine = WrenEngine(encode(manifest), 'postgres', CONN)
    results = []

    def check(name, expected, function):
        try:
            actual = function()
        except Exception as error:  # a refusal is an observable outcome
            actual = 'REJECTED: ' + type(error).__name__ + ': ' + ' '.join(str(error).split())[:240]
        if isinstance(expected, str) and expected == 'REJECTED':
            passed = isinstance(actual, str) and actual.startswith('REJECTED')
        else:
            passed = actual == expected
        results.append({'check': name, 'passed': passed, 'actual': actual, 'expected': expected})
        print(('PASS ' if passed else 'FAIL ') + name)

    def rows(sql, who='tenant-a', limit=100):
        table = engine.query(sql, limit, tenant(who), read_only=True)
        return [{k: (text(v) if not hasattr(v, 'quantize') else str(v)) for k, v in row.items()} for row in table.to_pylist()]

    totals = 'SELECT branch_id, SUM(balance) AS total FROM loans GROUP BY branch_id ORDER BY branch_id'
    check('aggregate for tenant-a only', [{'branch_id': "b'b1'", 'total': '350.50'}, {'branch_id': "b'b2'", 'total': '120.00'}], lambda: rows(totals))
    check('aggregate for tenant-b only', [{'branch_id': "b'b1'", 'total': '9999.00'}], lambda: rows(totals, 'tenant-b'))
    check('tenant property is mandatory', 'REJECTED', lambda: engine.query(totals, 100, None, read_only=True))
    check('tenant property injection is rejected by the engine', 'REJECTED',
          lambda: engine.query(totals, 100, {'session_tenant': "'tenant-a' OR 1=1"}, read_only=True))
    check('join through the relationship keeps both sides tenant-scoped',
          [{'region': "b'east'", 'total': '350.50'}, {'region': "b'west'", 'total': '120.00'}],
          lambda: rows('SELECT b.region, SUM(l.balance) AS total FROM loans l JOIN branches b ON l.branch_id = b.branch_id GROUP BY b.region ORDER BY b.region'))
    check('row limit is applied', 2, lambda: len(rows('SELECT loan_id FROM loans ORDER BY loan_id', limit=2)))
    check('unknown column is rejected', 'REJECTED', lambda: rows('SELECT interest_rate FROM loans'))
    check('database column absent from the MDL is unreachable', 'REJECTED', lambda: rows('SELECT internal_score FROM loans'))
    check('SELECT * returns only MDL columns', ['tenant_id', 'loan_id', 'branch_id', 'quarter', 'balance'],
          lambda: engine.query('SELECT * FROM loans', 1, tenant('tenant-a'), read_only=True).column_names)
    check('table outside the MDL is rejected', 'REJECTED', lambda: rows('SELECT * FROM platform_secrets'))
    check('schema-qualified physical table is rejected', 'REJECTED', lambda: rows('SELECT usename FROM pg_catalog.pg_user'))
    for statement in ("DELETE FROM loans", "UPDATE loans SET balance = 0", "INSERT INTO loans VALUES ('tenant-a','x','b1','2026Q3',1)", "DROP TABLE loans"):
        check('write statement rejected: ' + statement.split()[0], 'REJECTED', lambda s=statement: engine.query(s, 10, tenant('tenant-a'), read_only=True))
    check('read-only database role refuses writes even outside the engine', 'REJECTED', lambda: subprocess.run(
        ['/usr/lib/postgresql/16/bin/psql', '-h', '127.0.0.1', '-p', '55433', '-U', 'spike_reader', '-d', 'wren_spike', '-v', 'ON_ERROR_STOP=1',
         '-c', 'DELETE FROM loans'], env={'PGPASSWORD': CONN['password']}, capture_output=True, text=True, check=True).stdout)
    planned = engine.dry_plan(totals, tenant('tenant-a'))
    check('planned SQL carries the tenant predicate', True, lambda: "tenant_id = 'tenant-a'" in planned)
    for dialect in ('mysql', 'oracle'):
        def transpile(d=dialect):
            other = dict(manifest, dataSource=d)
            return ' '.join(WrenEngine(encode(other), d, {}).dry_plan(totals, tenant('tenant-a')).split())[:160]
        check('transpile to ' + dialect + ' without a connection', True, lambda f=transpile: bool(f()))
    report = {'kind': 'WRENAI_SPIKE', 'classification': 'TEST_ONLY', 'modelCalled': False,
              'versions': {'wrenai': version('wrenai'), 'wren-core-py': version('wren-core-py'), 'python': sys.version.split()[0]},
              'plannedSqlExample': ' '.join(planned.split()), 'checks': results,
              'passed': sum(r['passed'] for r in results), 'total': len(results)}
    json.dump(report, open(args.output, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    print(json.dumps({'passed': report['passed'], 'total': report['total']}))


if __name__ == '__main__':
    main()
