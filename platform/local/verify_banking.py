"""Deferred centralized HTTP qualification of synthetic banking business chains.

Uses actual Core, semantic engine and Worker endpoints. It does not qualify a
model route, Keycloak, real bank policies or a customer's production deployment.
Tokens are read only from explicitly named environment variables.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
from queue import Empty, Queue
import sys
import time
import uuid

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
sys.path.insert(0,str(ROOT))
from release_common import assertion, digest, file_sha, new_output, quote, save, utc, load_json_input, archive_json_input

from verified_http import Client, ApiFailure

_spec=importlib.util.spec_from_file_location('banking_release_fixture',ROOT/'scripts/release-evaluate.py')
_release=importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_release)


def bootstrap(args):
    from banking.install import Client as InstallClient, apps, ontology
    client=InstallClient(args.api_base,os.environ['UAP_VERIFY_BEARER_TOKEN'])
    bundle=ontology(client,os.environ['UAP_VERIFY_SECOND_BEARER_TOKEN'],args.api_base)
    if bundle['status']!='RELEASED':
        raise ValueError('Actual separate reviewer must release the ontology before application qualification')
    environment=client.call('GET','/api/environment-binding')['environmentId']
    return {'ontology':bundle,'apps':apps(client,argparse.Namespace(mock_url=args.mock_url,environment=environment,publish=True))}


def unique_fixture(case, suffix):
    actual=deepcopy(case)
    # Replacement uses soft deletion. Give each execution new opaque object IDs
    # while retaining business/source identifiers and the stable BankingCase ID.
    for obj in actual.get('setup',{}).get('objects',[]):
        if obj['type']!='BankingCase':
            obj['id']=obj['id'][:90]+'-'+suffix
    return actual


def evaluate(client, case, timeout, suffix):
    record={'caseId':case['id'],'appId':case['appId'],'startedAt':utc(),'passed':False,'stage':'resolve-deployment'}
    started=time.monotonic()
    try:
        app=client.call('GET','/api/business/apps/'+quote(case['appId']))
        settings=client.call('GET','/api/environment-binding')
        if settings.get('releaseMode')!='strict' or app.get('sourceMode')!='mock':
            raise ValueError('This exercise requires a strictly bound isolated Mock deployment')
        actual=unique_fixture(case,suffix)
        record.update(packageVersion=app['version'],packageDigest=app['packageDigest'],environmentId=settings['environmentId'],fixtureDigest=digest(actual['setup']))
        record['stage']='apply-cas-fixture-and-capture-snapshot'
        snapshot=_release.fixture(client,app,actual)
        record.update(snapshotId=snapshot['id'],snapshotDigest=snapshot.get('digest'))
        deadline=time.monotonic()+timeout
        while snapshot.get('status')=='PENDING' and time.monotonic()<deadline:
            time.sleep(.5)
            snapshot=client.call('GET','/api/snapshots/'+quote(snapshot['id']))
        if snapshot.get('status')!='READY' or snapshot.get('sourceMode')!='mock':
            record['snapshotState']={k:snapshot.get(k) for k in ['status','sourceMode','error','semantic']}
            raise ValueError('Snapshot did not become a READY verified Mock knowledge space')
        if snapshot.get('packageDigest')!=app['packageDigest'] or snapshot.get('version')!=app['version']:
            raise ValueError('Snapshot differs from the immutable deployed release')
        record['stage']='execute-deterministic-agent'
        run=client.call('POST','/api/runs',{'packageId':app['id'],'version':app['version'],'snapshotId':snapshot['id'],
                         'agentId':app['agentId'],'mode':'deterministic','prompt':case['prompt'],'inputs':case.get('inputs',{})})
        record['runId']=run['id']
        run=client.completed_run(run,timeout)
        result=run.get('result',{})
        actual_decisions={d['id']:d.get('status') for d in result.get('decisions',[])}
        expected=case['expectedDecisions']
        evidence=client.call('GET','/api/artifacts/'+quote(run['artifactId'])+'/evidence') if run.get('artifactId') else {}
        report_html=client.call('GET','/api/artifacts/'+quote(run['artifactId']),text=True) if run.get('artifactId') else ''
        # The same cases have modelUsed:true assertions for the independent model
        # suite. This runner checks the actual deterministic result separately.
        custom_assertions=[s for s in case.get('assertions',[]) if s['path']!='result.modelUsed']
        checks={'completed':run.get('status')=='COMPLETED','modelNotUsed':result.get('modelUsed') is False,
                'businessDecisions':bool(expected) and set(actual_decisions)==set(expected) and all(actual_decisions.get(k)==v for k,v in expected.items()),
                'reportGenerated':bool(run.get('artifactId')) and not run.get('reportGenerationFailed') and '<html' in report_html.lower(),
                'environmentBound':run.get('environmentId')==settings['environmentId'],'mockResult':result.get('sourceMode')=='mock',
                'snapshotEvidenceBound':evidence.get('snapshotId')==snapshot['id'] and evidence.get('snapshotDigest')==snapshot.get('digest'),
                'packageEvidenceBound':evidence.get('packageDigest')==app['packageDigest'],
                'ontologyReferenced':bool(snapshot.get('resolvedOntologyManifest')),
                'independentAssertions':all(assertion(run,s) for s in custom_assertions),
                'forbiddenClaimsAbsent':all(text not in result.get('summary','') and text not in report_html for text in case.get('forbiddenText',[]))}
        if case.get('expectedOntologyQuery'):
            queries=[skill.get('output',{}) for skill in result.get('skills',[]) if skill.get('skillId')=='query-banking-ontology']
            actual_query=queries[0] if len(queries)==1 else {}
            checks['requestedOntologyQueryExecuted']=actual_query.get('queryId')==case['expectedOntologyQuery']
            checks['ontologyStatePreserved']=actual_query.get('state')==case['expectedOntologyState']
            record['ontologyQuery']={key:actual_query.get(key) for key in ['queryId','state','businessReview','asOf']}
        record.update(stage='assert-business-evidence',status=run.get('status'),checks=checks,passed=all(checks.values()),
                      expectedDecisions=expected,actualDecisions=actual_decisions,
                      mismatches={k:{'expected':v,'actual':actual_decisions.get(k)} for k,v in expected.items() if actual_decisions.get(k)!=v},
                      artifactId=run.get('artifactId'),resultDigest=digest(result),evidenceDigest=digest(evidence),
                      ontologyBundleDigests=[r['digest'] for r in snapshot.get('resolvedOntologyManifest',[])],
                      error=run.get('error'),summary=result.get('summary',''))
    except Exception as exc:
        record.update(errorType=type(exc).__name__,message=str(exc)[:500],passed=False)
        if isinstance(exc,ApiFailure):record['failedOperation']=exc.operation
    record['durationMs']=round((time.monotonic()-started)*1000)
    record['finishedAt']=utc()
    return record


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api-base',required=True)
    parser.add_argument('--output',required=True,help='New evidence directory; existing evidence is never overwritten')
    parser.add_argument('--suite',default=str(ROOT/'banking/business_cases.json'))
    parser.add_argument('--mock-url',default='http://banking-mock:8094')
    parser.add_argument('--bootstrap',action='store_true',help='Import, actually review, publish and deploy using the two supplied real fixture identities')
    parser.add_argument('--allow-fixture-mutation',action='store_true',help='Required: this replaces only explicitly listed object types in an isolated synthetic deployment')
    parser.add_argument('--timeout-seconds',type=int,default=180)
    parser.add_argument('--case',action='append',default=[],help='Run selected existing case IDs; reports remain marked PARTIAL')
    parser.add_argument('--parallel-apps',type=int,default=4,help='1..4 independent application groups; cases within each app remain sequential')
    args=parser.parse_args()
    if not args.allow_fixture_mutation:parser.error('--allow-fixture-mutation is required for isolated synthetic qualification')
    if not 5<=args.timeout_seconds<=1800:parser.error('Timeout must be 5..1800 seconds')
    if not 1<=args.parallel_apps<=4:parser.error('--parallel-apps must be 1..4')
    for name in ['UAP_VERIFY_BEARER_TOKEN','UAP_VERIFY_SECOND_BEARER_TOKEN']:
        if not os.getenv(name):parser.error('Configure '+name+' as an actual authorized identity')
    owner=Client(args.api_base,'UAP_VERIFY_BEARER_TOKEN',timeout=300)
    reviewer=Client(args.api_base,'UAP_VERIFY_SECOND_BEARER_TOKEN',timeout=300)
    first=owner.call('GET','/api/me');second=reviewer.call('GET','/api/me')
    if first.get('tenantId')!=second.get('tenantId') or first.get('subject')==second.get('subject'):
        parser.error('The supplied principals must be distinct real identities in the same isolated tenant')
    suite, suite_raw = load_json_input(args.suite)
    all_cases=suite['cases'];counts=Counter(c['appId'] for c in all_cases)
    if len({c['id'] for c in all_cases})!=len(all_cases) or set(counts)!=set(suite['requiredApplications']) or any(n<20 for n in counts.values()):
        parser.error('The complete suite must include at least 20 unique cases for every declared application')
    selected=[c for c in all_cases if not args.case or c['id'] in args.case]
    if not selected or set(args.case)-{c['id'] for c in all_cases}:parser.error('Case selection contains unknown case IDs')
    output=new_output(args.output)
    suite_sha = archive_json_input(output/'suite.json', suite_raw)
    report={'kind':'BANKING_DETERMINISTIC_HTTP_BUSINESS_CHAIN','createdAt':utc(),'suiteSha256':suite_sha,
            'classification':'SYNTHETIC_MOCK_INTEGRATION_FIXTURE_NOT_CUSTOMER_ACCEPTANCE','scope':'PARTIAL' if args.case else 'FULL_SUITE',
            'identityProviderQualification':'NOT_KEYCLOAK_TESTED','realModelQualification':'NOT_RUN','productionReleaseReady':False,
            'humanWorkflowQualification':{'status':'NOT_RUN','reason':'Independent human workflow exercise requires submitter plus two distinct authorized reviewers and separate evidence; these deterministic cases only qualify deterministic Agent results'},
            'requiredApplications':suite['requiredApplications'],'minimumCasesPerApplication':20,'cases':[],'passed':False}
    report['concurrency']={'maxApplicationWorkers':args.parallel_apps,'withinApplication':'SEQUENTIAL','evidenceWriter':'SINGLE_MAIN_THREAD'}
    save(output/'banking-deterministic.json',report)
    if args.bootstrap:
        report['bootstrap']=bootstrap(args)
        save(output/'banking-deterministic.json',report)
    suffix=uuid.uuid4().hex[:16]
    groups={app:[case for case in selected if case['appId']==app] for app in dict.fromkeys(c['appId'] for c in selected)}
    completed=Queue()
    def group(cases):
        # Each application has separate object namespaces and its own HTTP
        # client. Never overlap fixture replacement within an application.
        client=Client(args.api_base,'UAP_VERIFY_BEARER_TOKEN',timeout=300)
        for case in cases:
            completed.put(evaluate(client,case,args.timeout_seconds,suffix))
    order={case['id']:i for i,case in enumerate(selected)}
    with ThreadPoolExecutor(max_workers=args.parallel_apps) as pool:
        futures=[pool.submit(group,cases) for cases in groups.values()]
        while len(report['cases'])<len(selected):
            try:record=completed.get(timeout=.5)
            except Empty:
                if all(f.done() for f in futures):break
                continue
            report['cases'].append(record)
            report['cases'].sort(key=lambda item:order[item['caseId']])
            save(output/'banking-deterministic.json',report)
            print(json.dumps({'caseId':record['caseId'],'passed':record['passed'],'stage':record['stage']},ensure_ascii=False),flush=True)
        for future in futures:future.result()
    report['finishedAt']=utc()
    report['passed']=not args.case and len(report['cases'])==len(all_cases) and all(c['passed'] for c in report['cases'])
    report['selectedCasesPassed']=all(c['passed'] for c in report['cases'])
    report['counts']={'selected':len(selected),'passed':sum(c['passed'] for c in report['cases']),'failed':sum(not c['passed'] for c in report['cases'])}
    save(output/'banking-deterministic.json',report)
    print(json.dumps({'report':str(output/'banking-deterministic.json'),'passed':report['passed'],'selectedCasesPassed':report['selectedCasesPassed'],'counts':report['counts']},ensure_ascii=False))
    if not report['selectedCasesPassed']:raise SystemExit(1)


if __name__=='__main__':main()
