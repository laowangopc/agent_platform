"""Explicit real-service acceptance with synthetic, isolated business data.

Import is side-effect free: no credential read, directory creation or HTTP.
Run against an authorized local acceptance environment. Extensions temporarily
add denied actions to the current ADMIN policy, then restore original content
with revision CAS. No external model calls or customer-system writes are made.
Credentials come from UAP_VERIFY_BEARER_TOKEN/UAP_SERVICE_TOKEN or the protected
launcher state; never pass them as command arguments.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import copy
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import time
import traceback
from urllib.parse import quote, urlencode
import uuid

SOURCE = Path(__file__).resolve().parents[1]


class LiveAcceptance:
    def __init__(self, args):
        import httpx
        self.args = args
        self.source = Path(args.source_root).resolve(strict=True)
        state = {}
        token = os.getenv('UAP_VERIFY_BEARER_TOKEN', '')
        service_token = os.getenv('UAP_SERVICE_TOKEN', '')
        if not token or not service_token:
            path = Path(args.state_file).expanduser() if args.state_file else self.source.parent / 'data/local-launch.json'
            if path.exists():
                state = json.loads(path.read_text(encoding='utf-8'))
        token = token or state.get('devToken', '')
        service_token = service_token or state.get('serviceToken', '')
        if not token or not service_token:
            raise ValueError('Supply UAP_VERIFY_BEARER_TOKEN and UAP_SERVICE_TOKEN, or an authorized launcher state file')
        self.secrets = [v for v in (token, service_token, state.get('secretKey', '')) if v]
        self.api = httpx.Client(base_url=args.api_base.rstrip('/'), headers={'Authorization': 'Bearer ' + token}, timeout=120, trust_env=False, follow_redirects=False)
        self.semantic = httpx.Client(base_url=args.semantic_base.rstrip('/'), headers={'X-UAP-Service-Token': service_token}, timeout=60, trust_env=False, follow_redirects=False)
        self.public = httpx.Client(timeout=10, trust_env=False, follow_redirects=False)
        self.output = Path(args.output).expanduser().absolute() if args.output else self.source.parent / 'evidence' / ('integration-' + time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8])
        if self.output.exists():
            raise ValueError('Evidence output must be new; previous evidence is never overwritten')
        self.output.mkdir(parents=True, mode=0o700)
        self.results = []
        self.suite_id = uuid.uuid4().hex[:12]
        self.started = datetime.now(timezone.utc).isoformat()

    def close(self):
        self.api.close()
        self.semantic.close()
        self.public.close()

    def clean(self, value):
        if isinstance(value, dict):
            return {k: '[REDACTED]' if any(p in k.lower() for p in ('password', 'secret', 'authorization', 'token', 'credential')) else self.clean(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.clean(v) for v in value]
        if isinstance(value, str):
            for secret in self.secrets:
                value = value.replace(secret, '[REDACTED]')
        return value

    def save(self, name, data):
        (self.output / name).write_text(json.dumps(self.clean(data), ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    def summary(self):
        counts = {s: sum(r['status'] == s for r in self.results) for s in ('PASS', 'FAIL', 'SKIP')}
        self.save('results.json', {'classification': 'SYNTHETIC_LIVE_REAL_HTTP_INTEGRATION', 'startedAt': self.started, 'updatedAt': datetime.now(timezone.utc).isoformat(), 'suiteId': self.suite_id, 'checks': self.results, 'counts': counts, 'passed': counts['PASS'], 'total': len(self.results), 'scope': 'Actual Core/Semantic/Worker HTTP; isolated synthetic packages; no paid model call or customer-system write; no production qualification'})
        return counts

    def record(self, name, ok, detail=None):
        self.results.append({'name': name, 'status': 'PASS' if ok else 'FAIL', 'passed': bool(ok), 'detail': self.clean(detail)})
        self.summary()
        print(('PASS ' if ok else 'FAIL ') + name, flush=True)
        if not ok:
            raise AssertionError(name + ': ' + str(self.clean(detail)))

    def skip(self, name, reason):
        self.results.append({'name': name, 'status': 'SKIP', 'passed': None, 'reason': reason})
        self.summary()
        print('SKIP ' + name + ': ' + reason, flush=True)

    def case(self, name, action):
        started = time.monotonic()
        try:
            action()
        except Exception as exc:
            self.results.append({'name': name, 'status': 'FAIL', 'passed': False, 'error': self.clean(str(exc)), 'traceback': self.clean(traceback.format_exc()), 'elapsedSeconds': round(time.monotonic() - started, 3)})
            print('FAIL ' + name + ': ' + str(self.clean(str(exc))), flush=True)
        finally:
            self.summary()

    def req(self, method, path, body=None, expected=200, **kwargs):
        response = self.api.request(method, path, json=body, **kwargs)
        if response.status_code != expected:
            raise AssertionError(path + ' HTTP ' + str(response.status_code) + ': ' + str(self.clean(response.text[:2000])))
        return response.json() if 'application/json' in response.headers.get('content-type', '') else response.text

    def preflight(self):
        for name, base in (('core', self.args.api_base), ('semantic', self.args.semantic_base), ('worker', self.args.worker_base)):
            response = self.public.get(base.rstrip('/') + '/health')
            self.record('preflight/' + name + ' real health', response.status_code == 200, {'httpStatus': response.status_code, 'response': response.json() if response.status_code == 200 else response.text[:200]})
        who = self.req('GET', '/me')
        self.record('preflight/authenticated identity', bool(who.get('subject') and who.get('tenantId')), who)
        response = self.semantic.post('/decide', json={'rules': [{'id': 'probe', 'name': 'Probe', 'expression': '1 = 1'}], 'inputs': {}})
        self.record('preflight/semantic authentication and real FEEL', response.status_code == 200 and any(d.get('id') == 'probe' and d.get('status') == 'pass' for d in response.json().get('decisions', [])), {'httpStatus': response.status_code})
        self.save('preflight-system.json', self.req('GET', '/system'))

    def example(self, name):
        return json.loads((self.source / 'examples' / (name + '.json')).read_text(encoding='utf-8'))

    def isolate(self, name, purpose):
        package = self.example(name)
        old = package['id']
        package['id'] = 'verify-' + purpose + '-' + self.suite_id + '-' + old
        package['name'] += ' [isolated live acceptance]'
        for key in ('turtle', 'shapes'):
            package['ontology'][key] = package['ontology'].get(key, '').replace('urn:uap:' + old + ':', 'urn:uap:' + package['id'] + ':')
        return package

    def publish(self, package):
        path = '/packages/' + package['id'] + '/versions/' + package['version']
        self.req('POST', '/packages', package)
        published = self.req('POST', path + '/publish', {})
        self.record(package['id'] + '/published', published.get('status') == 'PUBLISHED', published.get('validation'))
        return path, published

    def snapshot(self, package):
        snapshot = self.req('POST', '/snapshots', {'packageId': package['id'], 'version': package['version']})
        self.record(package['id'] + '/snapshot ' + snapshot['id'] + ' ready', snapshot.get('status') == 'READY', snapshot.get('error', snapshot.get('semantic')))
        return snapshot

    def run(self, package, snapshot):
        result = self.req('POST', '/runs', {'packageId': package['id'], 'version': package['version'], 'snapshotId': snapshot['id'], **copy.deepcopy(package['exampleRun'])})
        result = self.wait_run(result)
        self.save(package['id'] + '-' + result['id'] + '-run.json', result)
        return result

    def wait_run(self, result, timeout=180):
        """Poll the original async task; never replay its creation request."""
        run_id = result['id']
        deadline = time.monotonic() + timeout
        while result.get('status') in {'CREATED', 'RUNNING', 'RECOVERING', 'APPROVED'}:
            if time.monotonic() >= deadline:
                self.save(run_id + '-poll-timeout.json', result)
                raise TimeoutError('Original task did not finish within the acceptance deadline: ' + run_id)
            time.sleep(.25)
            result = self.req('GET', '/runs/' + quote(run_id, safe=''))
        return result

    @staticmethod
    def statuses(run):
        return {d['id']: d['status'] for d in run.get('result', {}).get('decisions', [])}

    @staticmethod
    def business_state(objects):
        return sorted(({k: obj.get(k) for k in ('id', 'type', 'values', 'revision')} for obj in objects), key=lambda obj: (obj['type'], obj['id']))

    def golden(self):
        for name in ('finance', 'manufacturing', 'human-resources'):
            package = self.example(name)
            for case in package['tests']:
                def evaluate(case=case, package=package, name=name):
                    response = self.semantic.post('/decide', json={'rules': package['rules'], 'inputs': case['inputs']})
                    data = response.json()
                    actual = {d['id']: d['status'] for d in data.get('decisions', [])} if response.status_code == 200 else {}
                    self.save(name + '-' + case['id'] + '-golden.json', {'case': case, 'httpStatus': response.status_code, 'response': data})
                    self.record(name + '/' + case['id'], response.status_code == 200 and actual == case['expectedDecisions'], {'expected': case['expectedDecisions'], 'actual': actual})
                self.case('golden/' + name + '/' + case['id'], evaluate)

    def object_path(self, package, kind, object_id=None):
        return '/objects/' + quote(kind, safe='') + (('/' + quote(object_id, safe='')) if object_id else '') + '?' + urlencode({'packageId': package['id'], 'version': package['version']})

    def chain_domain(self, name):
        package = self.isolate(name, 'chain')
        path, published = self.publish(package)
        tests = published.get('validation', {}).get('testResults', [])
        self.record(name + '/20 real golden tests at publication', len(tests) >= 20 and all(t.get('passed') for t in tests))
        self.record(name + '/published duplicate denied', self.api.post('/packages', json=package).status_code == 409)
        self.req('POST', path + '/seed', {})
        snapshot = self.snapshot(package)
        self.save(name + '-snapshot.json', snapshot)
        query = self.req('POST', '/semantic/query', {'snapshotId': snapshot['id'], 'query': 'SELECT ?s ?p ?o WHERE { ?s ?p ?o } LIMIT 100'})
        self.record(name + '/actual graph queried', bool(query.get('rows')))
        run = self.run(package, snapshot)
        self.record(name + '/deterministic run completed', run.get('status') == 'COMPLETED', run)
        self.record(name + '/no fabricated model call', run['result'].get('modelUsed') is False)
        artifact = self.req('GET', '/artifacts/' + run['artifactId'])
        (self.output / (name + '-report.html')).write_text(self.clean(artifact), encoding='utf-8')
        evidence = self.req('GET', '/artifacts/' + run['artifactId'] + '/evidence')
        self.save(name + '-evidence.json', evidence)
        context = evidence.get('context', {})
        self.record(name + '/version snapshot evidence bound', evidence.get('snapshotId', context.get('snapshotId')) == snapshot['id'] and context.get('packageDigest') == published['digest'] and evidence.get('snapshotDigest') == snapshot['digest'])
        self.record(name + '/report generated without credentials', len(artifact) > 300 and not any(secret in artifact for secret in self.secrets))
        source = package['seedObjects'][0]
        current = next(o for o in self.req('GET', self.object_path(package, source['type'])) if o['id'] == source['id'])
        self.record(name + '/stale revision rejected', self.api.put(self.object_path(package, source['type'], source['id']), json={'values': current['values'], 'expectedVersion': 999999}).status_code == 409)
        self.record(name + '/snapshot remains historical', self.req('GET', '/snapshots/' + snapshot['id'])['digest'] == snapshot['digest'])
        mcp = self.req('POST', '/mcp', {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list', 'params': {}})
        self.record(name + '/MCP discovery real', len(mcp.get('result', {}).get('tools', [])) >= 3)
        health = self.public.get(self.args.worker_base.rstrip('/') + '/health').json()
        if health.get('modelConfigured'):
            self.skip(name + '/unconfigured model fails without fallback', 'MODEL_IS_CONFIGURED; no paid external call is made')
        else:
            failed = self.req('POST', '/runs', {'packageId': package['id'], 'version': package['version'], 'snapshotId': snapshot['id'], **package['exampleRun'], 'mode': 'model'})
            failed = self.wait_run(failed)
            self.save(name + '-unconfigured-model.json', failed)
            self.record(name + '/unconfigured model fails without fallback', failed.get('status') == 'FAILED' and not failed.get('artifactId'), failed)

    def ask(self, snapshot, query):
        result = self.req('POST', '/semantic/query', {'snapshotId': snapshot['id'], 'query': query, 'mode': 'materialized'})
        if not result.get('rows') or not isinstance(result['rows'][0].get('ask'), bool):
            raise AssertionError('Expected a real boolean SPARQL ASK result')
        return result['rows'][0]['ask']

    def changes(self):
        package = self.isolate('finance', 'changes')
        path, _ = self.publish(package)
        self.req('POST', path + '/seed', {})
        original = self.snapshot(package)
        first = self.run(package, original)
        self.record('changes/original guarantee conclusion passes', first.get('status') == 'COMPLETED' and self.statuses(first).get('guarantee-coverage') == 'pass', first)
        object_path = self.object_path(package, 'Guarantee', 'guarantee-001')
        obj = next(o for o in self.req('GET', self.object_path(package, 'Guarantee')) if o['id'] == 'guarantee-001')
        updated = self.req('PUT', object_path, {'values': {**obj['values'], 'guaranteedAmount': 1}, 'expectedVersion': obj['revision']})
        changed = self.snapshot(package)
        second = self.run(package, changed)
        self.record('changes/update recomputes rule from new snapshot', second.get('status') == 'COMPLETED' and self.statuses(second).get('guarantee-coverage') == 'fail', second)
        ns = 'urn:uap:' + package['id'] + ':'
        subject = '<' + ns + 'Guarantee/guarantee-001>'
        old_value = 'ASK { ' + subject + ' <' + ns + 'guaranteedAmount> ?v FILTER (?v = 900000) }'
        self.record('changes/old numeric fact absent from new materialized graph', self.ask(changed, old_value) is False)
        self.req('DELETE', object_path, {'expectedVersion': updated['revision']})
        deleted = self.snapshot(package)
        third = self.run(package, deleted)
        self.record('changes/delete yields unknown rather than stale conclusion', third.get('status') == 'COMPLETED' and self.statuses(third).get('guarantee-coverage') == 'unknown', third)
        self.record('changes/deleted object absent from new materialized graph', self.ask(deleted, 'ASK { ' + subject + ' a <' + ns + 'Guarantee> }') is False and all(o['id'] != 'guarantee-001' for o in deleted['objects']))
        entail = self.req('POST', '/semantic/entails', {'snapshotId': deleted['id'], 'kind': 'type', 'subject': ns + 'Guarantee/guarantee-001', 'object': ns + 'Guarantee'})
        self.record('changes/deleted class entailment unknown', entail.get('truth') == 'UNKNOWN', entail)
        historical = self.run(package, original)
        self.record('changes/old snapshot retains old result and digest', self.statuses(historical).get('guarantee-coverage') == 'pass' and self.req('GET', '/snapshots/' + original['id'])['digest'] == original['digest'] and self.ask(original, old_value) is True)
        self.save('changes-snapshots.json', {'original': original, 'updated': changed, 'deleted': deleted, 'entailmentAfterDelete': entail})

    @contextmanager
    def denied(self, *actions):
        who = self.req('GET', '/me')
        if 'ADMIN' not in who.get('roles', []):
            raise AssertionError('Live revocation checks require an authorized local administrator')
        rows = self.req('GET', '/governance/policies')
        row = next((r for r in rows if r.get('subject_id') == who['subject']), None)
        original = copy.deepcopy(row['policy']) if row else {'enabled': True}
        revision = row['revision'] if row else 0
        replacement = copy.deepcopy(original)
        replacement['enabled'] = True
        replacement['deniedActions'] = sorted(set(original.get('deniedActions', [])) | set(actions))
        path = '/governance/policies/' + quote(who['subject'], safe='')
        applied = self.req('PUT', path, {'expectedRevision': revision, 'policy': replacement})
        try:
            yield applied
        finally:
            restored = self.req('PUT', path, {'expectedRevision': applied['revision'], 'policy': original})
            self.record('policy/original content restored using CAS', {k: v for k, v in restored.items() if k != 'revision'} == original, {'revision': restored['revision']})

    def upload_table(self, package, kind, filename, content, content_type):
        parsed = self.req('POST', '/tables/parse', files={'file': (filename, content, content_type)}, data={'packageId': package['id'], 'version': package['version']})
        self.record('tables/' + kind + ' parsed through real Worker', parsed.get('sourceDigest') == hashlib.sha256(content).hexdigest() and bool(parsed.get('rows')), parsed)
        preview = self.req('POST', '/tables/' + parsed['id'] + '/preview', {'objectType': 'Enterprise', 'idField': 'id', 'mode': 'create', 'fields': {'enterpriseName': 'enterpriseName', 'enterpriseActive': 'enterpriseActive'}})
        self.record('tables/' + kind + ' preview validated', preview.get('canCommit') is True and not preview.get('errors'), preview)
        return parsed, preview

    def tables(self):
        from openpyxl import Workbook
        package = self.isolate('finance', 'tables')
        self.publish(package)
        content = ('id,enterpriseName,enterpriseActive\nimport-csv,合成导入企业,true\n').encode('utf-8')
        parsed, preview = self.upload_table(package, 'CSV', 'synthetic.csv', content, 'text/csv')
        path = '/tables/' + parsed['id'] + '/commit'
        self.record('tables/stale preview digest rejected', self.api.post(path, json={'expectedDigest': '0' * 64}).status_code == 409)
        committed = self.req('POST', path, {'expectedDigest': preview['digest'], 'rows': [{'id': 'forged', 'enterpriseName': 'untrusted', 'enterpriseActive': False}]})
        rows = self.req('GET', self.object_path(package, 'Enterprise'))
        self.record('tables/server preview committed and supplied rows ignored', committed.get('upserted') == 1 and any(o['id'] == 'import-csv' and o['values']['enterpriseActive'] is True for o in rows) and not any(o['id'] == 'forged' for o in rows), committed)
        repeated = self.req('POST', path, {'expectedDigest': preview['digest']})
        self.record('tables/commit repeat is idempotent', repeated.get('syncId') == committed.get('syncId') and len(self.req('GET', self.object_path(package, 'Enterprise'))) == 1)
        self.record('tables/import snapshot and source bytes bound', committed.get('snapshot', {}).get('status') == 'READY' and committed.get('sourceWatermark', {}).get('sourceDigest') == hashlib.sha256(content).hexdigest())
        book = Workbook()
        book.active.append(['id', 'enterpriseName', 'enterpriseActive'])
        book.active.append(['import-xlsx', '合成工作簿企业', True])
        buffer = io.BytesIO()
        book.save(buffer)
        book.close()
        parsed_xlsx, preview_xlsx = self.upload_table(package, 'XLSX', 'synthetic.xlsx', buffer.getvalue(), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        before = self.req('GET', self.object_path(package, 'Enterprise'))
        with self.denied('data.manage'):
            response = self.api.post('/tables/' + parsed_xlsx['id'] + '/commit', json={'expectedDigest': preview_xlsx['digest']})
            self.record('tables/revocation after preview denies real commit', response.status_code == 403, {'httpStatus': response.status_code, 'response': response.json()})
            self.record('tables/revoked commit produces no partial writes', self.business_state(self.req('GET', self.object_path(package, 'Enterprise'))) == self.business_state(before))
        xlsx = self.req('POST', '/tables/' + parsed_xlsx['id'] + '/commit', {'expectedDigest': preview_xlsx['digest']})
        self.record('tables/XLSX commit after restored access succeeds', xlsx.get('upserted') == 1 and xlsx.get('snapshot', {}).get('status') == 'READY' and len(self.req('GET', self.object_path(package, 'Enterprise'))) == 2)
        self.save('tables-results.json', {'csv': committed, 'xlsx': xlsx})

    def recovery(self):
        package = self.isolate('finance', 'recover')
        path, _ = self.publish(package)
        self.req('POST', path + '/seed', {})
        snapshot = self.snapshot(package)
        baseline = self.business_state(snapshot['objects'])
        with self.denied('execution.read'):
            failed = self.run(package, snapshot)
            self.record('recover/real Worker reauthorization produces failed read run', failed.get('status') == 'FAILED' and failed.get('error', {}).get('code') == 'AUTHORIZATION_REVOKED' and not failed.get('artifactId'), failed)
        path = '/runs/' + failed['id']
        self.record('recover/stale run revision rejected', self.api.post(path + '/recover', json={'expectedRevision': failed['revision'] - 1}).status_code == 409)
        with self.denied('run.read'):
            response = self.api.post(path + '/recover', json={'expectedRevision': failed['revision']})
            self.record('recover/revoked run access denies recovery', response.status_code == 403, {'httpStatus': response.status_code})
        self.record('recover/denied recovery leaves original unchanged', self.req('GET', path)['revision'] == failed['revision'])
        response = self.req('POST', path + '/recover', {'expectedRevision': failed['revision']})
        recovered = self.wait_run(response.get('recoveredRun', {}))
        response['recoveredRun'] = recovered
        self.record('recover/read-only creates a new successful execution', response.get('sourceRunId') == failed['id'] and recovered.get('id') != failed['id'] and recovered.get('status') == 'COMPLETED' and bool(recovered.get('artifactId')), response)
        self.record('recover/old run cancelled without business writes', self.req('GET', path).get('status') == 'CANCELLED' and self.business_state(self.snapshot(package)['objects']) == baseline)
        self.record('recover/cancelled source cannot be replayed again', self.api.post(path + '/recover', json={'expectedRevision': self.req('GET', path)['revision']}).status_code == 409)
        self.save('readonly-recovery.json', {'failed': failed, 'recovery': response})

    def chain(self):
        self.record('unauthenticated packages denied', self.public.get(self.args.api_base.rstrip('/') + '/packages').status_code == 401)
        for name in ('finance', 'manufacturing', 'human-resources'):
            self.case('chain/' + name, lambda name=name: self.chain_domain(name))

    def extensions(self):
        self.case('extensions/object-update-delete-no-stale-conclusions', self.changes)
        self.case('extensions/csv-xlsx-import-and-revocation', self.tables)
        self.case('extensions/readonly-recovery-and-revocation', self.recovery)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('phase', choices=['preflight', 'golden', 'chain', 'extensions', 'all'])
    parser.add_argument('--source-root', default=str(SOURCE))
    parser.add_argument('--state-file', default=os.getenv('UAP_VERIFY_STATE_FILE'))
    parser.add_argument('--output', default=os.getenv('UAP_VERIFY_LIVE_OUTPUT'))
    parser.add_argument('--api-base', default=os.getenv('UAP_VERIFY_API_BASE', 'http://127.0.0.1:8088/api'))
    parser.add_argument('--semantic-base', default=os.getenv('UAP_VERIFY_SEMANTIC_BASE', 'http://127.0.0.1:8091'))
    parser.add_argument('--worker-base', default=os.getenv('UAP_VERIFY_WORKER_BASE', 'http://127.0.0.1:8092'))
    args = parser.parse_args(argv)
    suite = LiveAcceptance(args)
    try:
        suite.case('preflight', suite.preflight)
        if any(r['status'] == 'FAIL' for r in suite.results):
            if args.phase != 'preflight':
                suite.skip(args.phase, 'REAL_SERVICE_PREFLIGHT_FAILED')
        else:
            if args.phase in ('golden', 'all'):
                suite.case('golden suite', suite.golden)
            if args.phase in ('chain', 'all'):
                suite.case('chain suite', suite.chain)
            if args.phase in ('extensions', 'all'):
                suite.case('extensions suite', suite.extensions)
    finally:
        counts = suite.summary()
        suite.close()
    print('Evidence: ' + str(suite.output), flush=True)
    return 1 if counts['FAIL'] else 2 if counts['SKIP'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
