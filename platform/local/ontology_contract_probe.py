"""Actual semantic HTTP qualification of locked bank CQ and SPARQL contracts.

Uses a supplied isolated service, unique snapshots and synthetic shape examples.
Reads only serviceToken from the private fixture state; never outputs its value.
Original CQ15 remains knowledge_gap. This is not customer/bank-policy acceptance.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import time
import urllib.error
import urllib.request
import uuid

SOURCE = Path(__file__).resolve().parents[1]
PREFIXES = '@prefix cb:<urn:china-banking:core:>. @prefix xsd:<http://www.w3.org/2001/XMLSchema#>. '
FOCUS = '<urn:probe:focus>'


def checksum(value):
    return hashlib.sha256(value if isinstance(value, bytes) else value.encode('utf-8')).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def contract_failures(contract, result, prefixes):
    rows = result.get('rows', [])
    failures = []
    if result.get('state') != contract.get('expected_state'): failures.append('state_mismatch')
    if len(rows) < contract.get('min_rows', 0): failures.append('below_minimum_rows')
    if 'max_rows' in contract and len(rows) > contract['max_rows']: failures.append('above_maximum_rows')
    if contract.get('expected_state') in {'knowledge_gap', 'empty_by_policy', 'not_yet_effective_as_of'} and rows:
        failures.append('unexpected_rows_for_gap')
    values = [str(value) for row in rows for value in row.values()]
    for required in contract.get('required_values', []):
        expected = required
        for prefix, iri in prefixes.items():
            if expected.startswith(prefix + ':'):
                expected = iri + expected[len(prefix) + 1:]
                break
        if not any(expected in value for value in values): failures.append('missing_value:' + required)
    for forbidden in contract.get('forbidden_values', []):
        if any(forbidden in value for value in values): failures.append('forbidden_value:' + forbidden)
    for column in contract.get('required_columns', []):
        if any(column not in row for row in rows): failures.append('missing_column:' + column)
    return failures


def constraint_cases(root):
    examples = {
        ('assertions.ttl', 0): (FOCUS + ' cb:assertedPredicate cb:changeMonth; cb:assertedObject "2025-09" .',
                              FOCUS + ' cb:assertedPredicate cb:changeMonth; cb:assertedObject "2025-09-01"^^xsd:date .'),
        ('assertions.ttl', 1): (FOCUS + ' cb:assertedPredicate cb:changeMonth; cb:factualTimePrecision "month" .',
                              FOCUS + ' cb:assertedPredicate cb:changeMonth; cb:factualTimePrecision "day" .'),
        ('organization.ttl', 0): (FOCUS + ' cb:structuralPartOf <urn:probe:parent> .',
                                FOCUS + ' cb:structuralPartOf <urn:probe:parent> . <urn:probe:parent> cb:directUnitOf ' + FOCUS + ' .'),
        ('temporal.ttl', 0): (FOCUS + ' cb:factualTimePrecision "month"; cb:factualTime "2025-09" .',
                            FOCUS + ' cb:factualTimePrecision "month"; cb:factualTime "2025-09-01" .'),
        ('temporal.ttl', 1): (FOCUS + ' cb:factualTimePrecision "month"; cb:validFrom "2025-09" .',
                            FOCUS + ' cb:factualTimePrecision "month"; cb:validFrom "2025-09-01" .'),
    }
    cases = []
    for name in ('assertions.ttl', 'organization.ttl', 'temporal.ttl'):
        path = root / name
        text = path.read_text(encoding='utf-8')
        queries = re.findall(r'sh:select\s+"""(.*?)"""', text, re.DOTALL)
        for index, query in enumerate(queries):
            positive, negative = examples[(name, index)]
            shape = '@prefix sh:<http://www.w3.org/ns/shacl#>. <urn:probe:shape> a sh:NodeShape; sh:targetNode ' + FOCUS + '; sh:sparql [sh:message "Locked constraint example"; sh:select """' + query + '"""] .'
            for mode, data in [('positive', positive), ('negative', negative)]:
                cases.append({'id': name.removesuffix('.ttl') + '-' + str(index + 1) + '-' + mode,
                              'expectedValid': mode == 'positive', 'source': path.as_posix(),
                              'sourceSha256': checksum(path.read_bytes()), 'querySha256': checksum(query),
                              'request': {'turtle': '', 'shapes': shape, 'validationProfile': 'trusted-sparql',
                                          'datasetTrig': PREFIXES + '<urn:probe:graph> {' + data + '}'}})
    if len(cases) != 10:
        raise ValueError('The five original locked SPARQL constraints must each have both examples')
    return cases


class Client:
    def __init__(self, base, token):
        if not base.startswith('http://127.0.0.1:'):
            raise ValueError('This synthetic probe is limited to a loopback fixture service')
        self.base, self.token = base.rstrip('/'), token
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def post(self, path, body):
        request = urllib.request.Request(self.base + path, data=json.dumps(body, ensure_ascii=False).encode('utf-8'),
                                         headers={'Content-Type': 'application/json', 'X-UAP-Service-Token': self.token})
        with self.opener.open(request, timeout=150) as response:
            return json.load(response)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--semantic-base', default='http://127.0.0.1:8191')
    parser.add_argument('--state-file', type=Path, default=SOURCE.parent / 'data/banking-fixture/state.json')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args(argv)
    output = args.output.absolute()
    if output.exists() or output.resolve().is_relative_to(SOURCE):
        parser.error('Output must be a new directory outside source')
    state = json.loads(args.state_file.read_text(encoding='utf-8'))
    client = Client(args.semantic_base, state['serviceToken'])
    output.mkdir(parents=True, mode=0o700)
    report = {'classification': 'ACTUAL_ISOLATED_SEMANTIC_HTTP_BANK_CONTRACTS', 'status': 'RUNNING',
              'startedAt': datetime.now(timezone.utc).isoformat(), 'semanticBase': args.semantic_base,
              'scriptSha256': checksum(Path(__file__).read_bytes()), 'cases': [], 'bundles': [],
              'limitations': ['Internal service identity and synthetic examples; not Keycloak or customer-bank qualification.',
                             'Original locked query contracts and evidence-review statuses are unchanged.',
                             'Constraint examples reuse each original SPARQL text with an explicit synthetic target node.']}
    save(output / 'summary.json', report)
    try:
        for name, path in [('original', SOURCE / 'banking/ontology/reference-1.0.0/bundle.json'),
                           ('alignment', SOURCE / 'domains/banking' / json.loads((SOURCE / 'domains/manifest.json').read_text(encoding='utf-8'))['version'] / 'ontology-bundle.json')]:
            bundle = json.loads(path.read_text(encoding='utf-8'))
            compiled = client.post('/ontology/compile', {'definition': bundle['definition']})
            save(output / (name + '-compiled.json'), compiled)
            report['bundles'].append({'name': name, 'id': bundle['id'], 'version': bundle['version'],
                                     'sourceSha256': checksum(path.read_bytes()), 'validation': compiled.get('validation')})
            if compiled.get('validation', {}).get('valid') is not True:
                raise AssertionError(name + ' original bundle validation failed')
            expected_ids = {'CQ' + str(i).zfill(2) for i in range(1, 19)} if name == 'original' else {'ALIGN01', 'ALIGN02'}
            if {q['id'] for q in compiled['queries']} != expected_ids:
                raise AssertionError('Locked query ID set changed')
            if name == 'original' and compiled['validation']['shacl']['sparqlConstraintCount'] != 5:
                raise AssertionError('Original five SPARQL constraints were not retained')
            snapshot_id = 'contract-' + name + '-' + uuid.uuid4().hex
            request = {'id': snapshot_id, 'turtle': compiled['dlTurtle'], 'shapes': compiled['shapes'],
                       'datasetTrig': compiled['datasetTrig'], 'queries': compiled['queries'],
                       'projection': compiled['projection'], 'asOf': compiled['asOf'], 'validationProfile': 'trusted-sparql'}
            snapshot = client.post('/snapshot', request)
            save(output / (name + '-snapshot.json'), snapshot)
            if snapshot.get('status') != 'READY':
                raise AssertionError('Independent semantic snapshot was not READY')
            prefixes = bundle['definition']['queryContracts'].get('prefixes', {})
            for contract in compiled['queries']:
                started = time.monotonic()
                result = client.post('/ontology/query', {'id': snapshot_id, 'queryId': contract['id']})
                save(output / (contract['id'] + '.json'), result)
                failures = contract_failures(contract, result, prefixes)
                report['cases'].append({'id': contract['id'], 'status': 'PASS' if not failures else 'FAIL',
                                        'failures': failures, 'state': result.get('state'), 'rows': len(result.get('rows', [])),
                                        'snapshotId': snapshot_id, 'durationMs': round((time.monotonic() - started) * 1000)})
                print(json.dumps(report['cases'][-1]), flush=True)
                save(output / 'summary.json', report)
            if name == 'original':
                result = client.post('/ontology/query', {'id': snapshot_id, 'queryId': 'CQ02', 'asOf': '2025-08-31'})
                save(output / 'CQ02-historical.json', result)
                passed = result.get('state') == 'not_yet_effective_as_of' and result.get('rows') == []
                report['cases'].append({'id': 'CQ02-historical', 'status': 'PASS' if passed else 'FAIL',
                                        'state': result.get('state'), 'rows': len(result.get('rows', []))})
        shape_root = SOURCE / 'banking/ontology/reference-1.0.0/originals/shapes'
        for case in constraint_cases(shape_root):
            result = client.post('/validate', case['request'])
            save(output / (case['id'] + '-request.json'), case['request'])
            save(output / (case['id'] + '.json'), result)
            quality = result.get('shapeValidation', {})
            passed = result.get('valid') is case['expectedValid'] and quality.get('valid') is case['expectedValid'] and quality.get('sparqlConstraintCount') == 1 and quality.get('allConstraintsExecuted') is True
            report['cases'].append({k: v for k, v in case.items() if k != 'request'} | {'status': 'PASS' if passed else 'FAIL',
                                   'actualValid': result.get('valid'), 'shapeValidation': quality})
            print(json.dumps({'id': case['id'], 'status': report['cases'][-1]['status']}), flush=True)
            save(output / 'summary.json', report)
        report['status'] = 'PASS' if len(report['cases']) == 31 and all(c['status'] == 'PASS' for c in report['cases']) else 'FAIL'
    except Exception as exc:
        report['status'] = 'FAIL'
        report['error'] = {'type': type(exc).__name__, 'message': str(exc)[:500]}
    report['completedAt'] = datetime.now(timezone.utc).isoformat()
    report['counts'] = {status: sum(c['status'] == status for c in report['cases']) for status in ('PASS', 'FAIL')}
    save(output / 'summary.json', report)
    print(json.dumps({'status': report['status'], 'counts': report['counts'], 'summary': str(output / 'summary.json')}), flush=True)
    return 0 if report['status'] == 'PASS' else 1


if __name__ == '__main__':
    raise SystemExit(main())
