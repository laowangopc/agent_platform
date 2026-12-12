"""WrenAI 0.18 / wren-core-py 0.8.2 adapter for governed queries (refactor phase 4, slice 4, item 5).

Runs in the separate WrenAI virtual environment, never in the Worker's own: `python -I run.py` reads one JSON request
on stdin and writes one JSON line on stdout. It does not import the platform. Errors leave only as a code and the
engine phase: the engine's own message contains the rewritten SQL with the tenant predicate, so it is never returned.

Request: {"operation": "query" | "plan" | "transpile", "mdl": <base64 MDL>, "dataSource": "postgres" | "mysql" | "oracle",
          "connection": {host, port, database, user, password}, "sql": str, "limit": int, "tenant": "'<literal>'"}
"""
import json
import sys


def classify(text):
    if 'session property' in text and 'required' in text:
        return 'GOVERNED_QUERY_TENANT_REQUIRED'
    if 'read-only analytical query policy' in text:
        return 'GOVERNED_QUERY_WRITE_DENIED'
    if 'MODEL_NOT_FOUND' in text or 'does not exist' in text or 'not found' in text.lower():
        return 'GOVERNED_QUERY_OUTSIDE_MODEL'
    if 'timeout' in text.lower() or 'canceling statement' in text:
        return 'GOVERNED_QUERY_TIMEOUT'
    return 'GOVERNED_QUERY_REJECTED'


def phase(text):
    marker = 'phase='
    return text[text.rindex(marker) + len(marker):].split()[0] if marker in text else None


def main():
    request = json.loads(sys.stdin.read())
    from importlib.metadata import version
    from wren.engine import WrenEngine
    out = {'engine': {'wrenai': version('wrenai'), 'wren-core-py': version('wren-core-py')}}
    try:
        properties = {'session_tenant': request['tenant']} if request.get('tenant') else None
        operation = request['operation']
        if operation == 'transpile':
            engine = WrenEngine(request['mdl'], request['dataSource'], {})
            out['planned'] = engine.dry_plan(request['sql'], properties)
        else:
            engine = WrenEngine(request['mdl'], 'postgres', request['connection'])
            if operation == 'plan':
                out['planned'] = engine.dry_plan(request['sql'], properties)
            else:
                table = engine.query(request['sql'], int(request['limit']), properties, read_only=True)
                out['columns'] = list(table.column_names)
                out['rows'] = [{k: (str(v) if hasattr(v, 'quantize') else v) for k, v in row.items()} for row in table.to_pylist()]
                out['planned'] = engine.dry_plan(request['sql'], properties)
        out['ok'] = True
    except Exception as error:  # noqa: BLE001 - every refusal becomes a code; the message is not returned
        text = ' '.join(str(error).split())
        out = {'ok': False, 'error': {'code': classify(text), 'phase': phase(text), 'type': type(error).__name__}, 'engine': out['engine']}
    sys.stdout.write(json.dumps(out, default=str, ensure_ascii=False) + '\n')


if __name__ == '__main__':
    main()
