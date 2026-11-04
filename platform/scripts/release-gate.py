#!/usr/bin/env python3
"""Derive Mock release readiness from exact centralized/runtime evidence.

A successful build or a caller-supplied `passed` flag cannot satisfy this gate.
Missing evidence remains a failing gate; this command never runs deferred tests.
"""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
import shutil
from release_common import file_sha, image_ids, new_output, save, utc

REQUIRED_STEPS = {'contracts','core','semantic','worker','banking','scripts','studio','sdk','live-check','live'}
REQUIRED_OPERATIONS = {'offline-install','backup-restore','pause-restart-resume','unknown-effect-reconcile',
    'permission-denial','artifact-download','credentials-decrypt','mock-live-versioned-binding','source-schema-drift','context-boundary',
    'keycloak-multi-role-organization','https','upgrade-failure-rollback','queue-resource-limits','capacity-cancellation-recovery'}
BANK_APPLICATIONS = {'bank-knowledge','bank-corporate-account','bank-credit-materials',
    'bank-credit-exposure','bank-wealth-suitability','bank-sme-presign'}
BANK_CHECKS = {'completed','modelNotUsed','businessDecisions','reportGenerated','environmentBound','mockResult',
    'snapshotEvidenceBound','packageEvidenceBound','ontologyReferenced','independentAssertions','forbiddenClaimsAbsent'}
MODEL_CHECKS = {'completed','modelUsed','reportGenerated','environmentBound','mockResult','realModelRoutes',
    'businessDecisions','outputAssertions','forbiddenClaimsAbsent','citationsBound','narrativeNumbersValidated'}


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def exact_images(report, images):
    return sorted(report.get('imageIds',[])) == images


def central(report):
    steps = {s['name']:s for s in report.get('steps',[])}
    return (report.get('status') == 'PASSED_REQUESTED_LOCAL_AND_LIVE_SCOPE'
        and report.get('sourceChangedDuringVerification') is False
        and bool(report.get('sourceAfter',{}).get('sha256'))
        and REQUIRED_STEPS.issubset(steps)
        and all(steps[k].get('status') == 'PASS' and steps[k].get('exitCode') == 0 and steps[k].get('timedOut') is not True for k in REQUIRED_STEPS))


def models(report, suite, images):
    routes = report.get('routes',[])
    if report.get('kind') != 'DUAL_MODEL_EVALUATION' or report.get('dataMode') != 'mock' or not exact_images(report,images) or len(routes) != 2:
        return False
    identities = {(r['model'].get('provider'),r['model'].get('model'),r['model'].get('modelVersion')) for r in routes}
    if len(identities) != 2 or any(v in ('','unknown',None) for identity in identities for v in identity):
        return False
    if {r.get('modelArtifactLock',{}).get('deploymentKind') for r in routes} != {'offline','gateway'}:
        return False
    cases = suite.get('cases',[])
    ids = {c['id'] for c in cases}
    by_id = {c['id']:c for c in cases}
    required = set(suite.get('requiredApplications',[]))
    if required != BANK_APPLICATIONS or set(c['appId'] for c in cases) != required or len(cases) != len(ids) or any(Counter(c['appId'] for c in cases)[app] < 20 for app in required):
        return False
    for route in routes:
        lock = route.get('modelArtifactLock',{})
        if not model_lock(lock,route['model']):
            return False
        records = route.get('cases',[])
        if len(records) != len(ids) or {r['caseId'] for r in records} != ids or len({r.get('runId') for r in records}) != len(records):
            return False
        for row in records:
            case = by_id[row['caseId']]
            expected = case.get('expectedDecisions',{})
            if row.get('appId') != by_id[row['caseId']]['appId'] or row.get('status') != 'COMPLETED' or not row.get('artifactId') or not row.get('packageDigest') or not row.get('snapshotDigest') or not row.get('modelRoutes') or not MODEL_CHECKS.issubset(row.get('checks',{})) or not all(v is True for v in row['checks'].values()):
                return False
            if not expected or any(row.get('actualDecisions',{}).get(k) != v for k,v in expected.items()):
                return False
            if case.get('expectedOntologyQuery') and (row.get('ontologyQuery',{}).get('queryId') != case['expectedOntologyQuery'] or row.get('ontologyQuery',{}).get('state') != case.get('expectedOntologyState')):
                return False
        for app in required:
            selected = [r for r in records if r['appId'] == app]
            # Twenty reset scenes must involve material data/assertion differences.
            if len({r['fixtureDigest'] for r in selected}) < 20:
                return False
    return True


def model_lock(lock, identity):
    raw = lock.get('manifestText')
    if lock.get('verified') is not True or not isinstance(raw,str) or hashlib.sha256(raw.encode('utf-8')).hexdigest() != lock.get('manifestSha256'):
        return False
    try:
        manifest = json.loads(raw)
    except ValueError:
        return False
    deployment = lock.get('deploymentKind')
    allowed = {'weight','license','tokenizer','config'} if deployment == 'offline' else {'provider-terms','route-config','license'}
    required = {'weight','license'} if deployment == 'offline' else {'provider-terms','route-config'}
    if deployment not in {'offline','gateway'} or manifest.get('deploymentKind') != deployment or any(manifest.get(k) != identity.get(k) or lock.get(k) != identity.get(k) for k in ('provider','model','modelVersion')):
        return False
    declared = manifest.get('files',[])
    measured = lock.get('files',[])
    if not declared or len(declared) != len(measured) or len({f.get('path') for f in declared}) != len(declared):
        return False
    if not required.issubset({f.get('kind') for f in measured}):
        return False
    actual = {row.get('path'):row for row in measured}
    for row in declared:
        path = row.get('path','')
        relative = PurePosixPath(path)
        value = actual.get(path,{})
        if not path or relative.is_absolute() or '..' in relative.parts or '\\' in path or ':' in path or row.get('kind') not in allowed or not re.fullmatch(r'[0-9a-f]{64}',row.get('sha256','')) or any(row.get(k) != value.get(k) for k in ('path','kind','sha256')) or not isinstance(value.get('bytes'),int) or value['bytes'] <= 0:
            return False
    return True


def answer_quality(report, evaluation, evaluation_sha):
    """Independent answer judgments must refer to the exact observed outputs."""
    if report.get('kind') != 'MODEL_ANSWER_REVIEW' or report.get('evaluationSha256') != evaluation_sha or not report.get('reviewerSubject') or report.get('reviewMethod') not in {'human-ground-truth','independent-ground-truth'}:
        return False
    observed = {(route['id'],row['caseId']):(row,route) for route in evaluation.get('routes',[]) for row in route.get('cases',[])}
    rows = report.get('cases',[])
    if not observed or len(rows) != len(observed) or {(r.get('routeId'),r.get('caseId')) for r in rows} != set(observed):
        return False
    for row in rows:
        actual,_ = observed[(row['routeId'],row['caseId'])]
        if row.get('runId') != actual.get('runId') or row.get('resultDigest') != actual.get('resultDigest') or not isinstance(row.get('correct'),bool) or not row.get('rationale') or not row.get('groundTruthReferences') or row.get('criticalFindings') != []:
            return False
    for route in evaluation.get('routes',[]):
        for app in BANK_APPLICATIONS:
            selected = [r for r in rows if r['routeId'] == route['id'] and observed[(r['routeId'],r['caseId'])][0]['appId'] == app]
            if len(selected) < 20 or sum(r['correct'] for r in selected)/len(selected) < .9:
                return False
    return True


def banking(report, suite):
    if report.get('kind') != 'BANKING_DETERMINISTIC_HTTP_BUSINESS_CHAIN' or report.get('scope') != 'FULL_SUITE':
        return False
    cases = suite.get('cases',[])
    expected = {c['id']:c for c in cases}
    rows = report.get('cases',[])
    if set(suite.get('requiredApplications',[])) != BANK_APPLICATIONS or set(c['appId'] for c in cases) != BANK_APPLICATIONS or len(cases) != len(expected):
        return False
    if any(Counter(c['appId'] for c in cases)[app] < 20 for app in BANK_APPLICATIONS) or len(rows) != len(expected) or {r.get('caseId') for r in rows} != set(expected):
        return False
    for row in rows:
        case = expected[row['caseId']]
        decisions = case.get('expectedDecisions',{})
        if row.get('appId') != case['appId'] or row.get('status') != 'COMPLETED' or not row.get('runId') or not row.get('artifactId') or not row.get('snapshotDigest') or not row.get('packageDigest') or not row.get('ontologyBundleDigests'):
            return False
        if not decisions or row.get('actualDecisions') != decisions or not BANK_CHECKS.issubset(row.get('checks',{})) or not all(v is True for v in row['checks'].values()):
            return False
        if case.get('expectedOntologyQuery') and (row.get('ontologyQuery',{}).get('queryId') != case['expectedOntologyQuery'] or row.get('ontologyQuery',{}).get('state') != case.get('expectedOntologyState')):
            return False
    return len({r['runId'] for r in rows}) == len(rows)


def peak_intervals(rows):
    events = []
    for row in rows:
        start, end = row.get('startedAtMs'), row.get('endedAtMs')
        if not isinstance(start,(int,float)) or not isinstance(end,(int,float)) or not math.isfinite(start) or not math.isfinite(end) or end <= start:
            return 0
        events.extend([(start,1),(end,-1)])
    active = peak = 0
    for _, change in sorted(events):
        active += change
        peak = max(active,peak)
    return peak


def capacity(report, records, images):
    if report.get('kind') != 'CAPACITY_EVALUATION' or report.get('dataMode') != 'mock' or not exact_images(report,images):
        return False
    profile = report.get('profile',{})
    if len(records) < 100 or len(records) != profile.get('requests') or len({r['sequence'] for r in records}) != len(records) or not report.get('hardware'):
        return False
    identities = report.get('authenticatedPrincipals',[])
    sessions = report.get('onlineSessions',[])
    principals = {r.get('subject') for r in identities if r.get('authorized') is True and r.get('tenantId') == report.get('tenantId')}
    if None in principals or len(principals) < 100 or len({r.get('subject') for r in sessions}) < 20 or any(r.get('subject') not in principals or r.get('authorized') is not True for r in sessions) or peak_intervals(sessions) < 20:
        return False
    accepted = [r for r in records if r.get('runId')]
    if any(r.get('subject') not in principals for r in records) or peak_intervals(accepted) < 5 or len({r['runId'] for r in accepted}) != len(accepted):
        return False
    failures = sum(r.get('passed') is not True or r.get('status') != 'COMPLETED' for r in records)
    latency = sorted(r['latencyMs'] for r in records)
    return (5 <= profile.get('concurrency',0) <= 32 and all(isinstance(v,(int,float)) and math.isfinite(v) and v >= 0 for v in latency) and 0 <= profile.get('maxFailureRate',-1) <= .05
        and failures/len(records) <= profile['maxFailureRate']
        and latency[math.ceil(len(latency)*.95)-1] <= profile.get('p95LimitMs',0))


def safe_relative(root, value):
    relative = PurePosixPath(value)
    if not value or relative.is_absolute() or '..' in relative.parts or '\\' in value or ':' in value:
        raise ValueError('Unsafe evidence path')
    target = root.joinpath(*relative.parts)
    for part in (target,*target.parents):
        if part.is_symlink() or hasattr(part,'is_junction') and part.is_junction():
            raise ValueError('Evidence links/reparse points are not accepted')
    if not target.resolve().is_relative_to(root.resolve()):
        raise ValueError('Evidence path escapes its root')
    return target


def operation_records(report, root, images):
    if report.get('kind') != 'DEPLOYMENT_ACCEPTANCE' or report.get('dataMode') != 'mock' or not exact_images(report,images):
        return False
    checks = {row['id']:row for row in report.get('checks',[])}
    if not REQUIRED_OPERATIONS.issubset(checks):
        return False
    for name in REQUIRED_OPERATIONS:
        row = checks[name]
        if not row.get('observations') or not row.get('evidenceFiles') or row.get('simulated') is not False:
            return False
        for item in row['observations']:
            if not item.get('name') or 'actual' not in item or 'expected' not in item or item['actual'] != item['expected']:
                return False
        for record in row['evidenceFiles']:
            path = safe_relative(root,record['path'])
            if not path.is_file() or path.stat().st_size == 0 or file_sha(path) != record['sha256']:
                return False
    return True


def verify_inventory(root):
    hashes = read(root/'SHA256.json')
    actual = {p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file() and p != root/'SHA256.json'}
    if actual != set(hashes) or not {'sbom.cdx.json','license-inventory.json'}.issubset(actual):
        return False
    if any(file_sha(safe_relative(root,name)) != value for name,value in hashes.items()):
        return False
    bom, inventory = read(root/'sbom.cdx.json'),read(root/'license-inventory.json')
    maven = inventory.get('maven',{})
    return bom.get('bomFormat') == 'CycloneDX' and bool(bom.get('components')) and all(maven.get(name,{}).get('components') for name in ('core','semantic'))


def rights_review(report, root, images, source_digest, model_report):
    if report.get('kind') != 'DISTRIBUTION_RIGHTS_REVIEW' or not exact_images(report,images) or not source_digest or report.get('sourceDigest') != source_digest or not report.get('reviewer') or report.get('pending') != []:
        return False
    decisions = report.get('assetDecisions',[])
    if not decisions or not {'source','image','model','ontology'}.issubset({r.get('kind') for r in decisions}):
        return False
    by_kind = {kind:{r.get('sha256') for r in decisions if r.get('kind') == kind} for kind in ('source','image','model','ontology')}
    expected_models = {r.get('modelArtifactLock',{}).get('manifestSha256') for r in model_report.get('routes',[])}
    expected_ontologies = {value for route in model_report.get('routes',[]) for case in route.get('cases',[]) for value in case.get('ontologyBundleDigests',[])}
    if source_digest not in by_kind['source'] or not {value.removeprefix('sha256:') for value in images}.issubset(by_kind['image']) or len(expected_models) != 2 or None in expected_models or not expected_models.issubset(by_kind['model']) or not expected_ontologies or not expected_ontologies.issubset(by_kind['ontology']):
        return False
    for row in decisions:
        if row.get('decision') != 'allowed' or not row.get('asset') or not row.get('use') or not row.get('version') or not re.fullmatch(r'[0-9a-f]{64}',row.get('sha256','')) or not row.get('evidenceFiles'):
            return False
        for item in row['evidenceFiles']:
            source = safe_relative(root,item['path'])
            if not source.is_file() or file_sha(source) != item['sha256']:
                return False
    return True


def evaluate_gates(paths, images, inventory):
    reports = {key:read(path) for key,path in paths.items()}
    recovery = reports.get('recovery',{})
    central_data = reports.get('central',{})
    return {'imageIdentity':bool(images),'centralizedTests':central(central_data),
        'sixBankingApplications':'banking' in paths and reports['banking'].get('suiteSha256') == file_sha(paths['banking'].parent/'suite.json') and banking(reports['banking'],read(paths['banking'].parent/'suite.json')),
        'twoRealModels':'models' in paths and reports['models'].get('suiteSha256') == file_sha(paths['models'].parent/'suite.json') and models(reports['models'],read(paths['models'].parent/'suite.json'),images),
        'modelAnswerQuality':'model_review' in paths and 'models' in paths and answer_quality(reports['model_review'],reports['models'],file_sha(paths['models'])),
        'measuredCapacity':'capacity' in paths and capacity(reports['capacity'],read(paths['capacity'].parent/'requests.json'),images),
        'frozenRecoveryDatabase':recovery.get('kind') == 'RECOVERY_DATABASE_CHECK' and recovery.get('externalWritesFrozen') is True and bool(recovery.get('checks')) and all(v is True for v in recovery['checks'].values()),
        'deploymentDrills':'operations' in paths and operation_records(reports['operations'],paths['operations'].parent,images),
        'dependencyInventory':inventory is not None and verify_inventory(inventory),
        'distributionRights':'rights' in paths and rights_review(reports['rights'],paths['rights'].parent,images,central_data.get('sourceAfter',{}).get('sha256'),reports.get('models',{}))}


def verify_report(value):
    path = Path(value).resolve(strict=True)
    report = read(path)
    if report.get('kind') != 'MOCK_RELEASE_QUALIFICATION' or not isinstance(report.get('files'),dict):
        raise ValueError('Invalid release qualification report')
    actual = {p.relative_to(path.parent).as_posix() for p in path.parent.rglob('*') if p.is_file() and p != path}
    if actual != set(report['files']):
        raise ValueError('Qualification files differ from their exact evidence manifest')
    for relative, expected in report['files'].items():
        if file_sha(safe_relative(path.parent,relative)) != expected:
            raise ValueError('Qualification evidence checksum mismatch')
    # Recompute from bundled measurements and assertions; do not trust gate booleans.
    paths = {key:safe_relative(path.parent,relative) for key,relative in report['evidencePaths'].items()}
    images = report['imageIds']
    computed = evaluate_gates(paths,images,path.parent/'inventory' if (path.parent/'inventory').is_dir() else None)
    if computed != report.get('gates'):
        raise ValueError('Claimed gates differ from bundled observed evidence')
    derived = all(value is True for value in computed.values())
    if report.get('readyForMockRelease') is not derived:
        raise ValueError('Readiness differs from the mandatory gate results')
    if report.get('releaseEligible') is not derived:
        raise ValueError('Release eligibility differs from its actual gate results')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('central','banking','models','capacity','recovery','operations','rights','inventory','model_review'):
        parser.add_argument('--'+name)
    parser.add_argument('--images')
    parser.add_argument('--output',required=True)
    args = parser.parse_args()
    images = image_ids(args.images) if args.images else []
    output = new_output(args.output)
    paths = {name:Path(getattr(args,name)).expanduser().resolve(strict=True) for name in ('central','banking','models','capacity','recovery','operations','rights','model_review') if getattr(args,name)}
    inventory = Path(args.inventory).expanduser().resolve(strict=True) if args.inventory else None
    evidence = {name:read(path) for name,path in paths.items()}
    gates = evaluate_gates(paths,images,inventory)
    for name,path in paths.items():
        destination = output/'evidence'/name
        destination.mkdir(parents=True)
        shutil.copy2(path,destination/path.name)
        if name in ('banking','models'):
            shutil.copy2(path.parent/'suite.json',destination/'suite.json')
        if name == 'capacity':
            shutil.copy2(path.parent/'requests.json',destination/'requests.json')
        if name in ('operations','rights'):
            for check in evidence[name].get('checks',[]) if name == 'operations' else evidence[name].get('assetDecisions',[]):
                for record in check.get('evidenceFiles',[]):
                    source = safe_relative(path.parent,record['path'])
                    target = safe_relative(destination,record['path'])
                    if target.exists():
                        if file_sha(target) != file_sha(source):
                            raise ValueError('Conflicting evidence file identity')
                    else:
                        target.parent.mkdir(parents=True,exist_ok=True)
                        shutil.copy2(source,target)
    for relative in (set(read(inventory/'SHA256.json')) | {'SHA256.json'}) if inventory else []:
        source = safe_relative(inventory,relative)
        target = safe_relative(output/'inventory',relative)
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(source,target)
    report = {'kind':'MOCK_RELEASE_QUALIFICATION','createdAt':utc(),'dataMode':'mock','imageIds':images,'gates':gates,
              'readyForMockRelease':all(gates.values()),'releaseEligible':all(gates.values()),'readyForLiveBankRelease':False,
              'gateStates':{gate:('PASSED' if value else 'BLOCKED' if gate == 'distributionRights' else 'NOT_RUN' if key not in paths and not (key == 'inventory' and inventory) else 'FAILED') for gate,key in [('imageIdentity','images'),('centralizedTests','central'),('sixBankingApplications','banking'),('twoRealModels','models'),('modelAnswerQuality','model_review'),('measuredCapacity','capacity'),('frozenRecoveryDatabase','recovery'),('deploymentDrills','operations'),('dependencyInventory','inventory'),('distributionRights','rights')] for value in [gates[gate]]},
              'sourceDigest':evidence.get('central',{}).get('sourceAfter',{}).get('sha256'),
              'evidencePaths':{key:'evidence/'+key+'/'+path.name for key,path in paths.items()},
              'scope':'Exact tested images and synthetic banking configuration only; real bank rules, rights, identities, interfaces and capacity need customer acceptance. Inventory collection does not grant distribution rights.',
              'files':{p.relative_to(output).as_posix():file_sha(p) for p in sorted(output.rglob('*')) if p.is_file()}}
    save(output/'release-gate.json',report)
    verify_report(output/'release-gate.json')
    print(json.dumps({'report':str(output/'release-gate.json'),'readyForMockRelease':report['readyForMockRelease'],'failedGates':[k for k,v in gates.items() if not v]}))
    if not report['readyForMockRelease']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
