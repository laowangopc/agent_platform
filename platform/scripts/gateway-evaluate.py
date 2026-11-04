#!/usr/bin/env python3
"""Run explicitly selected synthetic banking cases through one real gateway.

This is a pilot, never a release qualification or independent answer review.
Tokens are supplied through a named environment variable; model keys belong
exclusively to the Worker server and are not accepted by this tool.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import time
from urllib.parse import urlsplit
import uuid

from release_common import Client, archive_json_input, digest, load_json_input, new_output, save, utc


_spec = importlib.util.spec_from_file_location('single_gateway_release_evaluate', Path(__file__).with_name('release-evaluate.py'))
_release = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_release)
evaluate = _release.evaluate


def locked_input(path):
    """Parse and retain the same bytes that will identify the archived suite."""
    value, raw = load_json_input(path)
    def unique_pairs(pairs):
        result = {}
        for key, item in pairs:
            if key in result:
                raise ValueError('Pilot JSON input must not contain duplicate keys')
            result[key] = item
        return result
    json.loads(raw.decode('utf-8-sig'), object_pairs_hook=unique_pairs)
    return value, raw


def validate_route(route):
    fields = {'id', 'coreUrl', 'tokenEnv', 'model'}
    model_fields = {'provider', 'model', 'modelVersion', 'routeId'}
    if not isinstance(route, dict) or set(route) != fields or not isinstance(route.get('model'), dict) or set(route['model']) != model_fields:
        raise ValueError('Route requires only id/coreUrl/tokenEnv/model and the four non-secret model identity fields')
    strings = [route['id'], route['coreUrl'], route['tokenEnv'], *route['model'].values()]
    if any(not isinstance(value, str) or not value.strip() or len(value) > 2048 or
           any(ord(char) < 32 or ord(char) == 127 for char in value) for value in strings):
        raise ValueError('Route identity fields must be nonempty bounded strings without control characters')
    if any(value == 'unknown' for value in route['model'].values()):
        raise ValueError('Route must declare an actual provider/model/version/route identity')
    if not re.fullmatch(r'[A-Z][A-Z0-9_]{1,79}', route['tokenEnv']):
        raise ValueError('Route tokenEnv must name an environment variable')
    try:
        url = urlsplit(route['coreUrl'])
        _ = url.port
        if url.scheme not in {'http', 'https'} or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError('invalid')
    except ValueError:
        raise ValueError('Core URL must use HTTP(S) without inline credentials, query or fragment') from None
    return deepcopy(route)


def select_cases(suite, case_ids=None, full_suite=False):
    if not isinstance(suite, dict) or not isinstance(suite.get('cases'), list) or not 1 <= len(suite['cases']) <= 1000:
        raise ValueError('Suite must contain 1..1000 cases')
    cases = suite['cases']
    if any(not isinstance(case, dict) or not isinstance(case.get('id'), str) or not case['id'] or
           not isinstance(case.get('appId'), str) or not case['appId'] for case in cases):
        raise ValueError('Every suite case requires a case ID and application ID')
    by_id = {case['id']:case for case in cases}
    if len(by_id) != len(cases):
        raise ValueError('Suite case IDs must be unique')
    selected = list(case_ids or [])
    if bool(selected) == bool(full_suite):
        raise ValueError('Choose explicit --case IDs or --full-suite, never both or neither')
    if len(selected) != len(set(selected)) or any(case_id not in by_id for case_id in selected):
        raise ValueError('Selected case IDs must be distinct and present in the supplied suite')
    return list(cases) if full_suite else [by_id[case_id] for case_id in selected]


def unique_fixture(case, namespace):
    actual = deepcopy(case)
    for obj in actual.get('setup', {}).get('objects', []):
        if obj['type'] != 'BankingCase':
            # Object identity is opaque; business IDs and references in values
            # remain byte-for-byte equivalent. Hash preserves long-ID uniqueness.
            original = obj['id']
            identity = hashlib.sha256((obj['type']+'\0'+original).encode('utf-8')).hexdigest()[:8]
            obj['id'] = original[:72]+'-'+namespace+'-'+identity
    return actual


class CaseClient:
    """Retain safe task identifiers when evaluation raises after task creation."""
    def __init__(self, client):
        self.client = client
        self.identifiers = {}

    def call(self, method, path, body=None, **kwargs):
        value = self.client.call(method, path, body, **kwargs)
        if method == 'POST' and path in ('/api/runs', '/api/snapshots') and isinstance(value, dict):
            identifier = value.get('id')
            if isinstance(identifier, str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', identifier):
                self.identifiers['runId' if path == '/api/runs' else 'snapshotId'] = identifier
        return value

    def completed_run(self, run, timeout):
        return self.client.completed_run(run, timeout)


def safe_result(value, token):
    if isinstance(value, str):
        return value.replace(token, '[REDACTED_ACCESS_TOKEN]') if token else value
    if isinstance(value, dict):
        return {safe_result(key, token):safe_result(item, token) for key,item in value.items()}
    if isinstance(value, list):
        return [safe_result(item, token) for item in value]
    return value


def pilot(route, suite, suite_raw, cases, output, *, full_suite=False, allow_fixture_mutation=False, timeout=300):
    route = validate_route(route)
    if not isinstance(suite_raw, bytes) or json.loads(suite_raw.decode('utf-8-sig')) != suite:
        raise ValueError('Parsed suite must match the original archived input bytes')
    expected = select_cases(suite, None if full_suite else [case['id'] for case in cases], full_suite)
    if cases != expected:
        raise ValueError('Evaluated cases must match the selected original suite definitions')
    if any(case.get('setup') for case in cases) and not allow_fixture_mutation:
        raise ValueError('Mutable synthetic fixtures require --allow-fixture-mutation in an isolated project')
    client = Client(route['coreUrl'], route['tokenEnv'], timeout=60)
    if client.token.encode('utf-8') in suite_raw or client.token in json.dumps(route):
        raise ValueError('Access credentials must not appear in pilot source inputs')
    target = new_output(output)
    suite_sha = archive_json_input(target/'suite.json', suite_raw)
    report = {'kind':'SINGLE_GATEWAY_PILOT', 'classification':'SYNTHETIC_MOCK_NOT_CUSTOMER_ACCEPTANCE',
              'createdAt':utc(), 'dataMode':'mock', 'scope':'FULL_SUITE' if full_suite else 'PARTIAL',
              'suiteSha256':suite_sha, 'suiteCaseCount':len(suite['cases']),
              'selectedCaseIds':[case['id'] for case in cases], 'selectedCaseCount':len(cases),
              'route':route, 'cases':[], 'passed':False, 'releaseEligible':False,
              'independentAnswerReview':'NOT_RUN',
              'verificationScope':'Programmatic execution/schema/route/evidence/business assertions; independent answer correctness is not reviewed'}
    save(target/'gateway-pilot.json', report)
    namespace = 'gwp-'+uuid.uuid4().hex[:16]
    for index, case in enumerate(cases):
        started = time.monotonic()
        scoped_client = CaseClient(client)
        fixture_namespace = namespace+'-'+str(index)
        try:
            actual = unique_fixture(case, fixture_namespace)
            record = evaluate(scoped_client, route, actual, allow_fixture_mutation, timeout)
        except Exception as failure:
            record = {'caseId':case['id'], 'appId':case['appId'], 'passed':False,
                      'errorType':type(failure).__name__, **scoped_client.identifiers,
                      'message':'Gateway case did not produce verified evidence; inspect its task using an authorized identity. Payload and credentials omitted.'}
        record.update(fixtureNamespace=fixture_namespace, sourceFixtureDigest=digest(case.get('setup', {})),
                      durationMs=round((time.monotonic()-started)*1000), finishedAt=utc())
        report['cases'].append(safe_result(record, client.token))
        save(target/'gateway-pilot.json', report)
    report['passed'] = len(report['cases']) == len(cases) and bool(cases) and all(row.get('passed') is True for row in report['cases'])
    report['finishedAt'] = utc()
    save(target/'gateway-pilot.json', report)
    return report, target/'gateway-pilot.json'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--route', required=True, help='One non-secret route JSON; credentials only through tokenEnv')
    parser.add_argument('--suite', required=True)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument('--case', action='append', help='Explicit existing case ID; repeat for additional cases; always PARTIAL')
    selection.add_argument('--full-suite', action='store_true', help='Explicitly authorize the complete supplied suite')
    parser.add_argument('--allow-fixture-mutation', action='store_true')
    parser.add_argument('--output', required=True, help='New evidence directory; existing evidence is not overwritten')
    parser.add_argument('--timeout-seconds', type=int, default=300)
    args = parser.parse_args(argv)
    if not 5 <= args.timeout_seconds <= 1800:
        parser.error('Timeout must be 5..1800 seconds per case')
    try:
        route, _ = locked_input(args.route)
        route = validate_route(route)
        suite, suite_raw = locked_input(args.suite)
        cases = select_cases(suite, args.case, args.full_suite)
        report, path = pilot(route, suite, suite_raw, cases, args.output, full_suite=args.full_suite,
                             allow_fixture_mutation=args.allow_fixture_mutation, timeout=args.timeout_seconds)
    except (ValueError, OSError, KeyError, TypeError):
        print(json.dumps({'kind':'SINGLE_GATEWAY_PILOT', 'passed':False, 'releaseEligible':False,
                          'message':'Pilot input, access identity, or evidence output is invalid; configuration values and credentials omitted.'}))
        return 2
    print(json.dumps({'report':str(path), 'passed':report['passed'], 'scope':report['scope'],
                      'cases':len(report['cases']), 'releaseEligible':False, 'independentAnswerReview':'NOT_RUN'}))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
