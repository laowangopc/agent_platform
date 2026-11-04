#!/usr/bin/env python3
"""Run the same banking answers against two real configured model runtimes.

Never treats deterministic success, HTTP 200, a claimed `passed`, or self-review
as a model evaluation. Run only in the authorized centralized acceptance phase.
"""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import time
from release_common import Client, assertion, digest, file_sha, image_ids, new_output, quote, save, utc, load_json_input, archive_json_input


def fixture(client, app, case):
    if case.get('snapshotPolicy') != 'capture-after-setup':
        raise ValueError('Mutable fixtures must explicitly capture a new snapshot')
    by_type = {}
    for kind in case['setup'].get('replaceTypes', []):
        base = '/api/business/apps/'+quote(app['id'])+'/objects/'+quote(kind)
        query = '?appVersion='+quote(app['version'])
        for old in client.call('GET',base+query):
            client.call('DELETE',base+'/'+quote(old['id'])+query+'&expectedVersion='+str(old['revision']))
        by_type[kind] = {}
    for obj in case['setup'].get('objects', []):
        kind, identifier = obj['type'], obj['id']
        base = '/api/business/apps/'+quote(app['id'])+'/objects/'+quote(kind)
        query = '?appVersion='+quote(app['version'])
        if kind not in by_type:
            by_type[kind] = {r['id']:r for r in client.call('GET', base+query)}
        old = by_type[kind].get(identifier)
        operation = obj.get('operation', 'upsert')
        if operation == 'delete':
            if old:
                client.call('DELETE', base+'/'+quote(identifier)+query+'&expectedVersion='+str(old['revision']))
                del by_type[kind][identifier]
        elif operation == 'upsert':
            if old:
                row = client.call('PUT',base+'/'+quote(identifier)+query,{'values':obj['values'],'expectedVersion':old['revision']})
            else:
                row = client.call('POST',base+query,{'id':identifier,'values':obj['values']})
            by_type[kind][identifier] = row
        else:
            raise ValueError('Fixture operations must be explicit upsert/delete')
    return client.call('POST','/api/snapshots',{'packageId':app['id'],'version':app['version']})


def evaluate(client, route, case, allow_fixture_mutation, timeout):
    app = client.call('GET','/api/business/apps/'+quote(case['appId']))
    settings = client.call('GET','/api/environment-binding')
    if settings.get('releaseMode') != 'strict' or app.get('sourceMode') != 'mock':
        raise ValueError('Banking evaluation requires a strictly bound Mock environment')
    if case.get('setup'):
        if not allow_fixture_mutation:
            raise ValueError('Synthetic fixture mutation requires --allow-fixture-mutation in an isolated evaluation project')
        snapshot = fixture(client, app, case)
    elif case.get('snapshotId'):
        snapshot = client.call('GET','/api/snapshots/'+quote(case['snapshotId']))
    else:
        snapshots = client.call('GET','/api/snapshots?packageId='+quote(app['id']))
        snapshot = next((s for s in snapshots if s.get('version') == app['version'] and s.get('status') == 'READY'), {})
    deadline = time.monotonic() + timeout
    while snapshot.get('status') == 'PENDING' and time.monotonic() < deadline:
        time.sleep(.5)
        snapshot = client.call('GET','/api/snapshots/'+quote(snapshot['id']))
    if snapshot.get('status') != 'READY' or snapshot.get('sourceMode') != 'mock':
        raise ValueError('Case needs a READY authorized Mock snapshot of the deployed application')
    if snapshot.get('packageDigest') != app['packageDigest'] or snapshot.get('version') != app['version']:
        raise ValueError('Snapshot differs from the immutable deployed release')
    if case.get('expectedPackageDigest') and case['expectedPackageDigest'] != app['packageDigest']:
        raise ValueError('Evaluation case is stale for this exact package digest')
    run = client.call('POST','/api/runs',{'packageId':app['id'],'version':app['version'],
        'snapshotId':snapshot['id'],'agentId':app['agentId'],'mode':'model','prompt':case['prompt'],'inputs':case.get('inputs',{})})
    run = client.completed_run(run, timeout)
    result = run.get('result', {})
    checks = {'completed':run.get('status') == 'COMPLETED','modelUsed':result.get('modelUsed') is True,
              'reportGenerated':bool(run.get('artifactId')) and not run.get('reportGenerationFailed'),
              'environmentBound':run.get('environmentId') == settings['environmentId'], 'mockResult':result.get('sourceMode') == 'mock'}
    evidence = client.call('GET','/api/artifacts/'+quote(run['artifactId'])+'/evidence') if run.get('artifactId') else {}
    routes = evidence.get('modelRoutes', []) + ([evidence['modelRoute']] if evidence.get('modelRoute') else [])
    checks['realModelRoutes'] = bool(routes) and all(r.get('outputSchemaValidated') is True and all(r.get(key) == route['model'][key] for key in ('provider','model','modelVersion','routeId')) for r in routes)
    actual_decisions = {d['id']:d.get('status') for d in result.get('decisions', [])}
    expected = case['expectedDecisions']
    checks['businessDecisions'] = bool(expected) and all(actual_decisions.get(k) == v for k,v in expected.items())
    checks['outputAssertions'] = bool(case.get('assertions')) and all(assertion(run, spec) for spec in case['assertions'])
    checks['forbiddenClaimsAbsent'] = all(text not in result.get('summary','') for text in case.get('forbiddenText',[]))
    known = {f.get('citationId') for f in result.get('facts',[]) if f.get('citationId')}
    citations = result.get('citations', [])
    checks['citationsBound'] = bool(citations) and all(c.get('id') in known or c.get('kind') == 'rule_result' and c.get('ruleId') in actual_decisions and c.get('status') == actual_decisions[c['ruleId']] for c in citations)
    # Numeric checks are performed by the runtime before it returns a narrative.
    numeric = evidence.get('narrativeValidation', {})
    checks['narrativeNumbersValidated'] = isinstance(numeric.get('numericLiteralsChecked'),int) and numeric.get('numericLiteralPolicy') == 'must-occur-in-supplied-evidence-or-deterministic-count'
    ontology_query = {}
    if case.get('expectedOntologyQuery'):
        outputs = [s.get('output',{}) for s in result.get('skills',[]) if s.get('skillId') == 'query-banking-ontology']
        ontology_query = outputs[-1] if outputs else {}
        checks['requestedOntologyQueryExecuted'] = ontology_query.get('queryId') == case['expectedOntologyQuery']
        checks['ontologyStatePreserved'] = ontology_query.get('state') == case.get('expectedOntologyState')
    return {'caseId':case['id'],'appId':app['id'],'runId':run['id'],'packageVersion':app['version'],
        'packageDigest':app['packageDigest'],'snapshotId':snapshot['id'],'snapshotDigest':snapshot.get('digest'),
        'ontologyBundleDigests':[r['digest'] for r in snapshot.get('resolvedOntologyManifest',[])],
        'environmentId':settings['environmentId'],'fixtureDigest':digest(case.get('setup',{})),
        'status':run.get('status'),'errorCode':str(run.get('error',{}).get('code',''))[:120],'checks':checks,'passed':all(checks.values()),'actualDecisions':actual_decisions,
        'resultDigest':digest(result),'evidenceDigest':digest(evidence),'modelRoutes':routes,'artifactId':run.get('artifactId'),
        'caseAssertions':case.get('assertions',[]),'summary':result.get('summary',''),'narrativeValidation':numeric,
        'ontologyQuery':{key:ontology_query.get(key) for key in ('queryId','state','businessReview','asOf')} if ontology_query else {},
        'modelDecisionClaims':result.get('decisionClaims', []),
        'modelDecisionClaimsValidation':evidence.get('decisionClaimsValidation', {}),
        'availableCitations':[{key:entry.get(key) for key in ('id','kind','ruleId','status')} for entry in citations]}


def model_artifacts(route):
    deployment = route.get('deploymentKind')
    if deployment not in {'offline','gateway'}:
        raise ValueError('Actual model route must declare offline or gateway deploymentKind')
    manifest_name = route.get('artifactManifest')
    if not manifest_name:
        return {'status':'NOT_RUN','verified':False,'deploymentKind':deployment,'reason':'No actual model or gateway configuration/terms manifest was supplied; model qualification remains blocked'}
    path = Path(manifest_name).expanduser().resolve(strict=True)
    raw_manifest = path.read_bytes()
    manifest = json.loads(raw_manifest.decode('utf-8'))
    expected = route['model']
    if manifest.get('deploymentKind') != deployment or any(manifest.get(key) != expected[key] for key in ('provider','model','modelVersion')):
        raise ValueError('Model artifact manifest differs from the configured real route identity')
    records = []
    for item in manifest.get('files',[]):
        relative = item['path']
        if not relative or Path(relative).is_absolute() or '..' in Path(relative).parts or '\\' in relative or ':' in relative:
            raise ValueError('Unsafe model artifact manifest path')
        source = path.parent/relative
        if any(p.is_symlink() or hasattr(p,'is_junction') and p.is_junction() for p in (source,*source.parents)) or not source.resolve().is_relative_to(path.parent):
            raise ValueError('Model artifact must remain within its verified manifest root')
        allowed = {'weight','license','tokenizer','config'} if deployment == 'offline' else {'provider-terms','route-config','license'}
        if item.get('kind') not in allowed or file_sha(source) != item['sha256']:
            raise ValueError('Model artifact hash or classification mismatch')
        records.append({'path':relative,'kind':item['kind'],'sha256':item['sha256'],'bytes':source.stat().st_size})
    required = {'weight','license'} if deployment == 'offline' else {'provider-terms','route-config'}
    if not required.issubset({r['kind'] for r in records}):
        raise ValueError('Offline qualification requires weight/license; gateway qualification requires provider terms and non-secret route configuration')
    return {'status':'VERIFIED','verified':True,'manifestSha256':hashlib.sha256(raw_manifest).hexdigest(),'files':records,
            'manifestText':raw_manifest.decode('utf-8'),
            'deploymentKind':deployment,'model':expected['model'],'modelVersion':expected['modelVersion'],'provider':expected['provider']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--suite',required=True)
    parser.add_argument('--routes',required=True,help='Two Core routes; credentials are named environment variables only')
    parser.add_argument('--images',required=True,help='Exact tested image metadata JSON')
    parser.add_argument('--output',required=True)
    parser.add_argument('--allow-fixture-mutation',action='store_true')
    parser.add_argument('--timeout-seconds',type=int,default=300)
    args = parser.parse_args()
    if not 5 <= args.timeout_seconds <= 1800:
        parser.error('Timeout must be 5..1800 seconds per synthetic case')
    suite, suite_raw = load_json_input(args.suite)
    routes = json.loads(Path(args.routes).read_text(encoding='utf-8'))['routes']
    cases = suite['cases']
    if len(routes) != 2 or len({r['id'] for r in routes}) != 2:
        parser.error('Exactly two distinct actual model routes are mandatory')
    if {r.get('deploymentKind') for r in routes} != {'offline','gateway'}:
        parser.error('One offline route and one gateway route are required')
    identities = {(r['model']['provider'],r['model']['model'],r['model']['modelVersion']) for r in routes}
    if len(identities) != 2 or any(value in ('','unknown') for row in identities for value in row):
        parser.error('Two distinct pinned provider/model/version identities are required')
    if not cases or len(cases) > 1000 or len({c['id'] for c in cases}) != len(cases):
        parser.error('Use 1..1000 unique evaluation case IDs')
    counts = Counter(c['appId'] for c in cases)
    required = suite['requiredApplications']
    if not required or set(counts) != set(required) or any(counts[a] < 20 for a in required):
        parser.error('Every declared application requires at least 20 independently asserted cases')
    output = new_output(args.output)
    suite_sha = archive_json_input(output/'suite.json', suite_raw)
    report = {'kind':'DUAL_MODEL_EVALUATION','createdAt':utc(),'classification':'SYNTHETIC_MOCK_NOT_CUSTOMER_ACCEPTANCE',
              'dataMode':'mock','suiteSha256':suite_sha,'imageIds':image_ids(args.images),'requiredApplications':required,
              'minimumCasesPerApplication':20,'routes':[],'passed':False}
    for route in routes:
        artifacts = model_artifacts(route)
        client = Client(route['coreUrl'],route.get('tokenEnv','UAP_ACCESS_TOKEN'),timeout=60)
        records = []
        for case in cases:
            started = time.monotonic()
            try:
                record = evaluate(client,route,case,args.allow_fixture_mutation,args.timeout_seconds)
            except Exception as failure:
                record = {'caseId':case['id'],'appId':case['appId'],'passed':False,'errorType':type(failure).__name__,
                          'message':'Evaluation did not produce verified evidence; inspect the persisted task using an authorized identity'}
            record['durationMs'] = round((time.monotonic()-started)*1000)
            records.append(record)
            report['routes'] = [r for r in report['routes'] if r['id'] != route['id']] + [{'id':route['id'],'model':route['model'],'modelArtifactLock':artifacts,'cases':records,'passed':False}]
            save(output/'model-evaluation.json',report)
        report['routes'][-1]['passed'] = artifacts.get('verified') is True and len(records) == len(cases) and all(r['passed'] for r in records)
    report['passed'] = all(r['passed'] for r in report['routes'])
    report['finishedAt'] = utc()
    save(output/'model-evaluation.json',report)
    print(json.dumps({'report':str(output/'model-evaluation.json'),'passed':report['passed'],'models':len(routes),'casesPerModel':len(cases)},ensure_ascii=False))
    if not report['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
