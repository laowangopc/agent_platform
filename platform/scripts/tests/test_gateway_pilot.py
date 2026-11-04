"""Single gateway pilot safety checks using synthetic, non-network clients."""
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SCRIPTS))
spec = importlib.util.spec_from_file_location('gateway_pilot_tests',SCRIPTS/'gateway-evaluate.py')
pilot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pilot)
TOKEN = 'synthetic-not-a-real-bearer-token'


def route():
    return {'id':'single-gateway','coreUrl':'http://127.0.0.1:8188', 'tokenEnv':'SYNTHETIC_TOKEN',
            'model':{'provider':'fixture','model':'fixture-model','modelVersion':'fixture-version','routeId':'fixture-route'}}


def case(identifier='case-1'):
    return {'id':identifier,'appId':'app-1','prompt':'synthetic input','expectedDecisions':{'decision':'pass'},
            'assertions':[{'path':'result.modelUsed','operator':'eq','expected':True}],
            'snapshotPolicy':'capture-after-setup','setup':{'replaceTypes':['Customer'], 'objects':[
                {'type':'BankingCase','id':'stable-case','values':{'targetCustomerId':'business-customer'}},
                {'type':'Customer','id':'opaque-object','values':{'customerId':'business-customer','reference':'stable-case'}}]}}


def suite():
    return {'cases':[case('case-1'),case('case-2')]}


class FakeClient:
    def __init__(self,*args,**kwargs):
        self.token = TOKEN
    def call(self,method,path,body=None,**kwargs):
        if path == '/api/runs':
            return {'id':'safe-run-id','status':'FAILED'}
        return {}


@pytest.mark.parametrize('mutation', [
    lambda r:r.update(apiKey=TOKEN), lambda r:r.update(token=TOKEN),
    lambda r:r['model'].update(apiKey=TOKEN), lambda r:r.pop('tokenEnv'),
    lambda r:r.update(coreUrl='https://user:'+TOKEN+'@example.com'),
    lambda r:r.update(coreUrl='https://example.com?token='+TOKEN),
    lambda r:r.update(tokenEnv=TOKEN), lambda r:r['model'].update(modelVersion='unknown'),
])
def test_route_rejects_inline_credentials_and_non_contract_fields(mutation):
    value = route()
    mutation(value)
    with pytest.raises(ValueError) as failure:
        pilot.validate_route(value)
    assert TOKEN not in str(failure.value)


def test_route_accepts_only_non_secret_contract_and_returns_independent_copy():
    value = route()
    parsed = pilot.validate_route(value)
    parsed['model']['model'] = 'changed'
    assert value['model']['model'] == 'fixture-model'


@pytest.mark.parametrize('ids,full', [(None,False),(['case-1'],True),(['case-1','case-1'],False),(['missing'],False)])
def test_selection_requires_explicit_distinct_existing_case_ids_or_full_suite(ids,full):
    with pytest.raises(ValueError):
        pilot.select_cases(suite(),ids,full)


def test_full_suite_and_selected_cases_keep_exact_input_order():
    value = suite()
    assert pilot.select_cases(value,['case-2','case-1']) == value['cases'][::-1]
    assert pilot.select_cases(value,full_suite=True) == value['cases']
    value['cases'].append(deepcopy(value['cases'][0]))
    with pytest.raises(ValueError,match='unique'):
        pilot.select_cases(value,full_suite=True)


def test_unique_fixture_preserves_business_identifiers_references_and_banking_case():
    original = case()
    original['setup']['objects'] += [
        {'type':'Customer','id':'a'*95+'1','values':{'customerId':'business-1'}},
        {'type':'Customer','id':'a'*95+'2','values':{'customerId':'business-2'}}]
    before = deepcopy(original)
    first = pilot.unique_fixture(original,'run-1')
    second = pilot.unique_fixture(original,'run-2')
    assert original == before
    assert first['setup']['objects'][0] == original['setup']['objects'][0]
    assert all(actual['values'] == source['values'] for actual,source in zip(first['setup']['objects'],original['setup']['objects']))
    first_ids = [obj['id'] for obj in first['setup']['objects'][1:]]
    second_ids = [obj['id'] for obj in second['setup']['objects'][1:]]
    assert len(first_ids) == len(set(first_ids))
    assert not set(first_ids).intersection(second_ids)
    assert all(len(identifier) <= 128 for identifier in first_ids)


def test_pilot_persists_each_result_without_retry_and_redacts_errors_and_token(tmp_path,monkeypatch):
    monkeypatch.setattr(pilot,'Client',FakeClient)
    calls = []
    def evaluate(client,selected_route,actual,allow,timeout):
        calls.append(actual)
        assert allow and timeout == 20
        if actual['id'] == 'case-1':
            client.call('POST','/api/runs',{})
            raise ValueError('raw body must not survive '+TOKEN)
        return {'caseId':actual['id'],'appId':actual['appId'],'passed':True,'summary':'echo '+TOKEN}
    monkeypatch.setattr(pilot,'evaluate',evaluate)
    source = suite()
    raw = b'\xef\xbb\xbf'+json.dumps(source,ensure_ascii=False,indent=2).encode('utf-8')+b'\r\n'
    report,path = pilot.pilot(route(),source,raw,source['cases'],tmp_path/'out',allow_fixture_mutation=True,timeout=20)
    assert len(calls) == 2 and [c['id'] for c in calls] == ['case-1','case-2']
    assert report['kind'] == 'SINGLE_GATEWAY_PILOT' and report['scope'] == 'PARTIAL'
    assert report['releaseEligible'] is False and report['independentAnswerReview'] == 'NOT_RUN'
    assert report['passed'] is False
    assert report['cases'][0]['runId'] == 'safe-run-id'
    assert report['cases'][0]['errorType'] == 'ValueError'
    assert report['cases'][1]['summary'] == 'echo [REDACTED_ACCESS_TOKEN]'
    assert TOKEN not in path.read_text(encoding='utf-8')
    assert (path.parent/'suite.json').read_bytes() == raw
    assert report['suiteSha256'] == hashlib.sha256(raw).hexdigest()
    assert len(json.loads(path.read_text(encoding='utf-8'))['cases']) == 2


def test_full_suite_stays_ineligible_and_cannot_mislabel_a_subset(tmp_path,monkeypatch):
    monkeypatch.setattr(pilot,'Client',FakeClient)
    monkeypatch.setattr(pilot,'evaluate',lambda client,route,case,*args:{'caseId':case['id'],'passed':True})
    source = suite()
    raw = json.dumps(source).encode()
    with pytest.raises(ValueError):
        pilot.pilot(route(),source,raw,source['cases'][:1],tmp_path/'invalid',full_suite=True,allow_fixture_mutation=True)
    report,_ = pilot.pilot(route(),source,raw,source['cases'],tmp_path/'out',full_suite=True,allow_fixture_mutation=True)
    assert report['passed'] is True and report['scope'] == 'FULL_SUITE'
    assert report['releaseEligible'] is False and report['independentAnswerReview'] == 'NOT_RUN'


def test_fixture_authorization_and_input_byte_binding_precede_any_client(tmp_path,monkeypatch):
    monkeypatch.setattr(pilot,'Client',lambda *a,**kw:pytest.fail('must fail before client creation'))
    source = suite()
    with pytest.raises(ValueError,match='allow-fixture-mutation'):
        pilot.pilot(route(),source,json.dumps(source).encode(),source['cases'],tmp_path/'out')
    with pytest.raises(ValueError,match='original archived'):
        pilot.pilot(route(),source,b'{"cases":[]}',source['cases'],tmp_path/'out',allow_fixture_mutation=True)


def test_locked_input_rejects_hidden_duplicate_keys_without_echo(tmp_path):
    path = tmp_path/'route.json'
    path.write_text('{"apiKey":"'+TOKEN+'","apiKey":"duplicate"}',encoding='utf-8')
    with pytest.raises(ValueError) as failure:
        pilot.locked_input(path)
    assert TOKEN not in str(failure.value)


@pytest.mark.parametrize('selection', [[],['--case','case-1','--full-suite']])
def test_cli_never_defaults_to_full_suite_or_combines_selection_modes(tmp_path,monkeypatch,selection):
    monkeypatch.setattr(pilot,'Client',lambda *a,**kw:pytest.fail('no client may be created'))
    with pytest.raises(SystemExit) as failure:
        pilot.main(['--route','unused.json','--suite','unused.json','--output',str(tmp_path/'out'),*selection])
    assert failure.value.code == 2


@pytest.mark.parametrize('correct_route', [True,False])
def test_reused_evaluate_posts_real_model_mode_and_checks_actual_provider_route(correct_route):
    requested = route()
    actual_route = deepcopy(requested['model'])
    if not correct_route:
        actual_route['modelVersion'] = 'different-version'
    actual_route['outputSchemaValidated'] = True
    result = {'modelUsed':True,'sourceMode':'mock','summary':'synthetic explanation',
              'decisions':[{'id':'decision','status':'pass'}],
              'facts':[{'citationId':'fact-1'}],'citations':[{'id':'fact-1'}]}
    run = {'id':'run-1','status':'COMPLETED','artifactId':'artifact-1','environmentId':'mock-1','result':result}
    evidence = {'modelRoutes':[actual_route],'narrativeValidation':{
        'numericLiteralsChecked':0,'numericLiteralPolicy':'must-occur-in-supplied-evidence-or-deterministic-count'}}
    posts = []
    class HttpFixture:
        def call(self,method,path,body=None):
            if path == '/api/business/apps/app-1':
                return {'id':'app-1','version':'1','agentId':'agent','sourceMode':'mock','packageDigest':'digest'}
            if path == '/api/environment-binding':
                return {'releaseMode':'strict','environmentId':'mock-1'}
            if path == '/api/snapshots/snapshot-1':
                return {'id':'snapshot-1','status':'READY','sourceMode':'mock','version':'1','packageDigest':'digest'}
            if path == '/api/runs':
                posts.append(body)
                return run
            if path == '/api/artifacts/artifact-1/evidence':
                return evidence
            pytest.fail('unexpected API path')
        def completed_run(self,value,timeout):
            return value
    selected = case()
    selected.pop('setup')
    selected['snapshotId'] = 'snapshot-1'
    record = pilot.evaluate(HttpFixture(),requested,selected,False,10)
    assert len(posts) == 1 and posts[0]['mode'] == 'model'
    assert record['checks']['realModelRoutes'] is correct_route
    assert record['passed'] is correct_route
