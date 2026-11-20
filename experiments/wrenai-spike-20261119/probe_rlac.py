import json, sys
from mdl import mdl_from_package, encode
from wren.engine import WrenEngine
pkg = json.load(open('domain-package.json'))
conn = {'host': '127.0.0.1', 'port': '55433', 'database': 'wren_spike', 'user': 'spike_reader', 'password': 'spike-reader-test-only'}
engine = WrenEngine(encode(mdl_from_package(pkg)), 'postgres', conn)
sql = 'SELECT branch_id, SUM(balance) AS total FROM loans GROUP BY branch_id ORDER BY branch_id'
for props in (None, {'session_tenant': 'tenant-a'}, {'x-wren-variable-session_tenant': 'tenant-a'}, {'@session_tenant': 'tenant-a'}):
    try:
        print(props, '->', engine.dry_plan(sql, props)[-300:].replace('\n', ' '))
    except Exception as e:
        print(props, 'ERROR', type(e).__name__, str(e)[:200])
