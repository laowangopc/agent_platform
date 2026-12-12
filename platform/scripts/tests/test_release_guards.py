"""Deferred centralized tests for release/restore trust boundaries; never a live qualification."""
import importlib.util
import io
import json
from pathlib import Path
import sys
import tarfile

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SCRIPTS))


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name,SCRIPTS/filename)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


deploy = module('release_deploy_tool','deploy_tool.py')
gate = module('release_gate_test','release-gate.py')
model_tool = module('release_model_test','release-evaluate.py')


def environment(mode='mock'):
    return {'UAP_DATA_MODE':mode,'UAP_ENVIRONMENT_ID':'banking-'+mode,'UAP_RELEASE_MODE':'strict',
            'UAP_EXTERNAL_WRITES_FROZEN':'true','BANKING_MOCK_TOKEN':'x'*32}


def test_mock_cannot_share_live_overlay_or_environment(tmp_path):
    deploy.validate_deployment(environment(),['deploy/compose.yaml','deploy/compose.mock.yaml'],tmp_path)
    for values,files in [(environment(),['deploy/compose.yaml']),
                         (environment('live'),['deploy/compose.yaml','deploy/compose.mock.yaml']),
                         ({**environment(),'UAP_ENVIRONMENT_ID':'banking-live'},['deploy/compose.yaml','deploy/compose.mock.yaml']),
                         ({**environment('live'),'UAP_CONNECTION_ALLOWED_HOSTS':'banking-mock'},['deploy/compose.yaml'])]:
        with pytest.raises(RuntimeError):
            deploy.validate_deployment(values,files,tmp_path)


@pytest.mark.parametrize('relative',['../escape','/absolute','C:/escape','dir\\escape','folder/../../escape'])
def test_archive_and_qualification_paths_reject_escape(tmp_path,relative):
    with pytest.raises(RuntimeError):
        deploy.safe_path(tmp_path,relative)
    with pytest.raises(ValueError):
        gate.safe_relative(tmp_path,relative)


def test_restore_rejects_link_and_device_tar_entries(tmp_path):
    for kind in (tarfile.SYMTYPE,tarfile.LNKTYPE,tarfile.CHRTYPE):
        target = tmp_path/(str(kind)+'.tgz')
        with tarfile.open(target,'w:gz') as archive:
            info = tarfile.TarInfo('malicious')
            info.type = kind
            info.linkname = '../../outside'
            archive.addfile(info)
        with pytest.raises(RuntimeError):
            deploy.validate_tar(target)


def test_missing_evidence_never_becomes_eligible():
    checks = gate.evaluate_gates({},[],None)
    assert checks and not any(checks.values())


def test_model_pass_claim_does_not_replace_real_cases_and_artifacts():
    report = {'kind':'DUAL_MODEL_EVALUATION','dataMode':'mock','imageIds':['sha256:'+'a'*64],
              'passed':True,'routes':[{'model':{'provider':'a','model':'m1','modelVersion':'v1'},'passed':True},
                                      {'model':{'provider':'b','model':'m2','modelVersion':'v2'},'passed':True}]}
    suite = {'requiredApplications':['app'],'cases':[{'id':str(n),'appId':'app'} for n in range(20)]}
    assert gate.models(report,suite,report['imageIds']) is False


def test_capacity_recomputes_measurements_instead_of_pass_boolean():
    images = ['sha256:'+'a'*64]
    report = {'kind':'CAPACITY_EVALUATION','dataMode':'mock','imageIds':images,'passed':True,'hardware':'fixture',
              'profile':{'requests':20,'concurrency':2,'maxFailureRate':0,'p95LimitMs':100}}
    requests = [{'sequence':n,'status':'COMPLETED','passed':True,'latencyMs':500} for n in range(20)]
    assert gate.capacity(report,requests,images) is False
    for row in requests:
        row['latencyMs'] = 50
    # A passing small smoke profile is not the bank release capacity contract.
    assert gate.capacity(report,requests,images) is False
    requests[0]['status'] = 'UNKNOWN_EFFECT'
    assert gate.capacity(report,requests,images) is False


def capacity_fixture():
    images = ['sha256:'+'a'*64]
    report = {'kind':'CAPACITY_EVALUATION','dataMode':'mock','imageIds':images,'hardware':'synthetic-unit-fixture',
              'tenantId':'fixture','profile':{'requests':100,'concurrency':5,'maxFailureRate':0,'p95LimitMs':100},
              'authenticatedPrincipals':[{'subject':str(n),'tenantId':'fixture','authorized':True} for n in range(100)],
              'onlineSessions':[{'subject':str(n),'authorized':True,'startedAtMs':10,'endedAtMs':1000} for n in range(20)]}
    records = [{'sequence':n,'runId':'run-'+str(n),'subject':str(n),'status':'COMPLETED','passed':True,'latencyMs':50,
                'startedAtMs':n//5*100,'endedAtMs':n//5*100+50} for n in range(100)]
    samples = [{'endpoint':endpoint,'status':200,'latencyMs':40+n} for endpoint in gate.SYNC_API_ENDPOINTS for n in range(20)]
    report['measurements'] = {'syncApi':{'p95LimitMs':3000,'samples':samples}}
    return report, records, images


def test_capacity_requires_synchronous_api_p95_within_three_seconds_recomputed_from_samples():
    # 2026-12-11: platform SLO, synchronous APIs p95 <= 3 s excluding model generation, per endpoint.
    report, records, images = capacity_fixture()
    assert gate.capacity(report,records,images) is True
    del report['measurements']['syncApi']
    assert gate.capacity(report,records,images) is False
    report, records, images = capacity_fixture()
    report['measurements']['syncApi']['p95LimitMs'] = 5000  # the limit cannot be raised in the evidence
    assert gate.capacity(report,records,images) is False
    report, records, images = capacity_fixture()
    samples = report['measurements']['syncApi']['samples']
    for row in samples:
        if row['endpoint'] == 'POST /api/business/apps/{id}/tasks':
            row['latencyMs'] = 3500  # the stated summary is ignored; the raw samples decide
    report['measurements']['syncApi']['endpoints'] = {'POST /api/business/apps/{id}/tasks':{'p95Ms':10}}
    assert gate.capacity(report,records,images) is False
    report, records, images = capacity_fixture()
    sync = report['measurements']['syncApi']
    sync['samples'] = [s for s in sync['samples'] if s['endpoint'] != 'GET /api/business/tasks/{id}']
    assert gate.capacity(report,records,images) is False  # every endpoint must be measured
    report, records, images = capacity_fixture()
    report['measurements']['syncApi']['samples'][0]['status'] = 503  # no failures allowed at maxFailureRate 0
    assert gate.capacity(report,records,images) is False
    report['profile']['maxFailureRate'] = .05
    assert gate.capacity(report,records,images) is True
    report['measurements']['syncApi']['samples'][1]['latencyMs'] = float('nan')
    assert gate.capacity(report,records,images) is False


def test_capacity_requires_actual_distinct_users_and_overlapping_intervals():
    report, records, images = capacity_fixture()
    assert gate.capacity(report,records,images) is True
    report['authenticatedPrincipals'][-1]['subject'] = '0'
    assert gate.capacity(report,records,images) is False
    report, records, images = capacity_fixture()
    for n,row in enumerate(report['onlineSessions']):
        row.update(startedAtMs=n*100,endedAtMs=n*100+50)
    assert gate.capacity(report,records,images) is False
    report, records, images = capacity_fixture()
    for n,row in enumerate(records):
        row.update(startedAtMs=n*100,endedAtMs=n*100+50)
    assert gate.capacity(report,records,images) is False
    report, records, images = capacity_fixture()
    records[0]['latencyMs'] = float('nan')
    assert gate.capacity(report,records,images) is False


def test_capacity_allows_measured_http_failures_within_declared_limit():
    report,records,images = capacity_fixture()
    report['profile']['maxFailureRate'] = .05
    for row in records[-5:]:
        row.pop('runId')
        row.update(status='UNVERIFIED_REQUEST_FAILURE',passed=False)
    assert gate.capacity(report,records,images) is True
    records[-6].update(status='UNKNOWN_EFFECT',passed=False)
    assert gate.capacity(report,records,images) is False


def banking_fixture():
    cases = [{'id':app+'-'+str(n),'appId':app,'expectedDecisions':{'decision':'unknown'}}
             for app in sorted(gate.BANK_APPLICATIONS) for n in range(20)]
    suite = {'requiredApplications':sorted(gate.BANK_APPLICATIONS),'cases':cases}
    rows = [{'caseId':c['id'],'appId':c['appId'],'status':'COMPLETED','runId':c['id'],'artifactId':'artifact-'+c['id'],
             'snapshotDigest':'a'*64,'packageDigest':'b'*64,'ontologyBundleDigests':['c'*64],
             'checks':{name:True for name in gate.BANK_CHECKS},'actualDecisions':c['expectedDecisions']} for c in cases]
    return {'kind':'BANKING_DETERMINISTIC_HTTP_BUSINESS_CHAIN','scope':'FULL_SUITE','cases':rows}, suite


def test_banking_gate_rechecks_all_six_applications_decisions_and_cases():
    report,suite = banking_fixture()
    assert gate.banking(report,suite) is True
    report['cases'][0]['actualDecisions'] = {'decision':'pass'}
    report['passed'] = True
    assert gate.banking(report,suite) is False
    report,suite = banking_fixture()
    report['scope'] = 'PARTIAL'
    assert gate.banking(report,suite) is False
    report,suite = banking_fixture()
    report['cases'][0]['appId'] = report['cases'][-1]['appId']
    assert gate.banking(report,suite) is False
    report,suite = banking_fixture()
    report['cases'].pop()
    assert gate.banking(report,suite) is False
    report,suite = banking_fixture()
    suite['cases'][0].update(expectedOntologyQuery='CQ01',expectedOntologyState='unknown')
    report['cases'][0]['ontologyQuery'] = {'queryId':'CQ07','state':'unknown'}
    assert gate.banking(report,suite) is False
    report['cases'][0]['ontologyQuery']['queryId'] = 'CQ01'
    assert gate.banking(report,suite) is True


def test_model_answer_quality_is_independent_and_binds_actual_results():
    evaluation = {'routes':[{'id':route,'cases':[{'caseId':app+'-'+str(n),'appId':app,'runId':route+app+str(n),'resultDigest':'a'*64}
                  for app in sorted(gate.BANK_APPLICATIONS) for n in range(20)]} for route in ('offline','gateway')]}
    review = {'kind':'MODEL_ANSWER_REVIEW','evaluationSha256':'b'*64,'reviewerSubject':'independent-reviewer',
              'reviewMethod':'human-ground-truth','cases':[{'routeId':route['id'],'caseId':row['caseId'],
               'runId':row['runId'],'resultDigest':row['resultDigest'],'correct':True,'criticalFindings':[],
               'rationale':'unit fixture judgment, not real model evidence','groundTruthReferences':['fixture:'+row['caseId']]}
              for route in evaluation['routes'] for row in route['cases']]}
    assert gate.answer_quality(review,evaluation,'b'*64) is True
    for row in review['cases'][:2]:
        row['correct'] = False
    assert gate.answer_quality(review,evaluation,'b'*64) is True
    review['cases'][2]['correct'] = False
    assert gate.answer_quality(review,evaluation,'b'*64) is False
    review['cases'][2]['correct'] = True
    review['cases'][0]['criticalFindings'] = ['unsupported-approval']
    assert gate.answer_quality(review,evaluation,'b'*64) is False
    review['cases'][0]['criticalFindings'] = []
    review['cases'][0]['resultDigest'] = 'c'*64
    assert gate.answer_quality(review,evaluation,'b'*64) is False


@pytest.mark.parametrize('deployment,kinds',[('offline',['weight','license']),('gateway',['provider-terms','route-config'])])
def test_model_artifact_lock_distinguishes_offline_weights_and_gateway_terms(tmp_path,deployment,kinds):
    from hashlib import sha256
    records = []
    for kind in kinds:
        path = tmp_path/(kind+'.txt')
        path.write_text('synthetic unit fixture only: '+kind,encoding='utf-8')
        records.append({'path':path.name,'kind':kind,'sha256':sha256(path.read_bytes()).hexdigest()})
    identity = {'provider':'fixture','model':'model','modelVersion':'version'}
    manifest = tmp_path/'manifest.json'
    manifest.write_text(json.dumps({**identity,'deploymentKind':deployment,'files':records}),encoding='utf-8')
    route = {'model':identity,'deploymentKind':deployment,'artifactManifest':str(manifest)}
    result = model_tool.model_artifacts(route)
    assert result['verified'] is True and result['deploymentKind'] == deployment
    assert {r['kind'] for r in result['files']} == set(kinds)
    assert gate.model_lock(result,identity) is True
    assert gate.model_lock({**result,'manifestText':result['manifestText']+' '},identity) is False
    forged = {**result,'files':[{**r,'sha256':'0'*64} for r in result['files']]}
    assert gate.model_lock(forged,identity) is False
    assert gate.model_lock({k:v for k,v in result.items() if k != 'manifestText'},identity) is False
    assert gate.model_lock(result,{**identity,'modelVersion':'changed'}) is False
    manifest.write_text(json.dumps({**identity,'deploymentKind':deployment,'files':records[:1]}),encoding='utf-8')
    with pytest.raises(ValueError):
        model_tool.model_artifacts(route)


def test_model_gate_rejects_suite_drift_after_measurement(tmp_path,monkeypatch):
    from hashlib import sha256
    suite = tmp_path/'suite.json'
    suite.write_text('{"cases": []}',encoding='utf-8')
    path = tmp_path/'model-evaluation.json'
    path.write_text(json.dumps({'suiteSha256':sha256(suite.read_bytes()).hexdigest()}),encoding='utf-8')
    monkeypatch.setattr(gate,'models',lambda *args:True)
    assert gate.evaluate_gates({'models':path},[],None)['twoRealModels'] is True
    suite.write_text('{"cases": [], "altered": true}',encoding='utf-8')
    assert gate.evaluate_gates({'models':path},[],None)['twoRealModels'] is False


def test_rights_without_exact_reviewed_digests_stay_blocked(tmp_path):
    assert gate.rights_review({'kind':'DISTRIBUTION_RIGHTS_REVIEW','passed':True},tmp_path,['sha256:'+'a'*64],'b'*64,{}) is False


def test_forged_qualification_gate_boolean_cannot_override_evidence(tmp_path):
    payload = {'kind':'MOCK_RELEASE_QUALIFICATION','imageIds':[],'evidencePaths':{},'files':{},'gates':{'twoRealModels':True},'readyForMockRelease':True,'releaseEligible':True}
    target = tmp_path/'release-gate.json'
    target.write_text(json.dumps(payload),encoding='utf-8')
    with pytest.raises(ValueError):
        gate.verify_report(target)


@pytest.mark.parametrize('prefix,newline', [(b'', b'\r\n'), (b'\xef\xbb\xbf', b'\n')])
def test_suite_archive_preserves_original_bytes_and_gate_binding(tmp_path, prefix, newline):
    from release_common import archive_json_input, load_json_input
    report, suite = banking_fixture()
    raw = prefix + json.dumps(suite, ensure_ascii=False, separators=(', ', ': ')).encode('utf-8') + newline
    source = tmp_path/'original.json'
    source.write_bytes(raw)
    parsed, original = load_json_input(source)
    target = tmp_path/'suite.json'
    report['suiteSha256'] = archive_json_input(target, original)
    assert target.read_bytes() == raw
    assert parsed == suite
    evaluation = tmp_path/'banking.json'
    evaluation.write_text(json.dumps(report), encoding='utf-8')
    assert gate.evaluate_gates({'banking': evaluation}, [], None)['sixBankingApplications'] is True
    target.write_bytes(json.dumps(parsed).encode('utf-8'))
    assert gate.evaluate_gates({'banking': evaluation}, [], None)['sixBankingApplications'] is False


def test_suite_archive_refuses_overwriting_previous_evidence(tmp_path):
    from release_common import archive_json_input
    target = tmp_path/'suite.json'
    target.write_bytes(b'{"preserved": true}')
    with pytest.raises(FileExistsError):
        archive_json_input(target, b'{"replacement": true}')
    assert target.read_bytes() == b'{"preserved": true}'


def test_capacity_check_times_every_synchronous_call_without_payloads():
    # 2026-12-11: samples carry only endpoint template, status and latency; failed calls are counted, not hidden.
    check = module('capacity_check','capacity-check.py')
    recorder = check.SyncRecorder()

    class Fake:
        def __init__(self, failing=False):
            self.failing = failing

        def call(self, method, path, body=None):
            if self.failing:
                raise RuntimeError('Core HTTP 503; credentials and business payload omitted')
            return {'secret-business-value': 'x'}
    for _ in range(25):
        recorder.call(Fake(),'GET /api/me','GET','/api/me')
    with pytest.raises(RuntimeError):
        recorder.call(Fake(True),'GET /api/me','GET','/api/me')
    summary = recorder.summary(3000)
    me = summary['endpoints']['GET /api/me']
    assert me['count'] == 26 and me['failures'] == 1 and me['p95Ms'] is not None
    assert summary['endpoints']['GET /api/business/tasks/{id}']['count'] == 0
    assert {s['status'] for s in summary['samples']} == {200, 503}
    assert 'secret-business-value' not in json.dumps(summary)
    assert set(summary['samples'][0]) == {'endpoint','status','latencyMs','atMs'}
    assert tuple(check.SYNC_ENDPOINTS) == gate.SYNC_API_ENDPOINTS
