"""Offline doubles for the concentrated OIDC acceptance driver.

Prepared with implementation; run only during the centralized test phase.
No real account file, network, browser, token or bank data is used here.
"""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest


spec = importlib.util.spec_from_file_location('iteration_acceptance_under_test', Path(__file__).resolve().parents[2] / 'local/iteration_acceptance.py')
acceptance = importlib.util.module_from_spec(spec)
spec.loader.exec_module(acceptance)


def config():
    return {'issuer': 'http://localhost:8180/realms/uap', 'tenantId': 'synthetic-test',
            'accounts': {role: {'username': 'uap-accept-' + role, 'password': 'SYNTHETIC_PRIVATE_' + role} for role in acceptance.ROLES}}


def identity(role):
    return {'issuer': config()['issuer'], 'tenantId': config()['tenantId'], 'subject': role + '-subject',
            'externalSubject': role + '-keycloak', 'enabled': True, 'roles': [role.upper()]}


def task_fixture(app='bank-credit-materials'):
    package = {'id': app, 'version': '1.1.0', 'digest': 'a' * 64, 'snapshotId': 'snapshot-fixture'}
    binding = {'environmentId': 'mock', 'appId': app, 'packageId': app, 'version': '1.1.0',
               'packageDigest': package['digest'], 'deploymentRevision': 2, 'bindingKind': 'ENVIRONMENT_DEPLOYMENT'}
    task = {'id': 'task-fixture', 'status': 'COMPLETED', 'packageId': app, 'version': '1.1.0',
            'artifactId': 'artifact-fixture', 'environmentBinding': binding, 'sourceMode': 'mock'}
    result = {'decisions': [{'id': 'material-current', 'status': 'unknown'}]}
    full = {'status': 'COMPLETED', 'snapshotId': 'snapshot-fixture', 'result': result}
    evidence = {'context': deepcopy(binding), 'packageDigest': package['digest'], 'snapshotId': package['snapshotId'],
                'packageVersion': '1.1.0', 'sourceMode': 'mock', 'sources': [{'sourceDigest': 'c' * 64}],
                'templateDigest': 'd' * 64, 'assemblyManifest': {'assemblyId': 'fixed-fixture'},
                'resolvedDomainProfiles': [{'id': 'domain-fixture'}], 'resolvedSemanticMappings': [{'id': 'mapping-fixture'}],
                'skillExecution': [{'skillId': 'business-completeness', 'steps': [{'stepId': 'done', 'type': 'return', 'status': 'COMPLETED'}]}],
                'decisionsDigest': acceptance.checksum(result['decisions']), 'resultDigest': acceptance.checksum(result)}
    manifest = {'environment': deepcopy(binding)}
    oracle = {'expectedDecisions': {'material-current': 'unknown'}, 'requiredSkillIds': ['business-completeness'], 'requiredStepIds': ['done']}
    return task, full, evidence, package, manifest, oracle


def test_private_account_schema_has_no_access_token_shortcut(tmp_path):
    data = config()
    path = tmp_path / 'private.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    assert acceptance.load_accounts(path)['accounts'] == data['accounts']
    data['accessToken'] = 'SYNTHETIC_TOKEN_MUST_NOT_LOG'
    with pytest.raises(acceptance.MissingInput) as caught:
        acceptance.validate_accounts(data)
    assert 'SYNTHETIC_TOKEN_MUST_NOT_LOG' not in str(caught.value)


@pytest.mark.parametrize('role', acceptance.ROLES)
def test_every_role_is_required_in_private_file(role):
    data = config()
    del data['accounts'][role]
    with pytest.raises(acceptance.MissingInput):
        acceptance.validate_accounts(data)


def test_same_account_cannot_build_and_independently_review():
    data = config()
    data['accounts']['reviewer']['username'] = data['accounts']['builder']['username'].upper()
    with pytest.raises(acceptance.MissingInput):
        acceptance.validate_accounts(data)


@pytest.mark.parametrize('role', acceptance.ROLES)
def test_admin_cannot_stand_in_for_a_real_test_role(role):
    data = identity(role)
    data['roles'].append('ADMIN')
    with pytest.raises(acceptance.AcceptanceError):
        acceptance.verify_identity(role, data, config())


@pytest.mark.parametrize('change', [{'issuer': '_local'}, {'tenantId': 'other'}, {'enabled': False}, {'externalSubject': ''}, {'roles': []}])
def test_real_issuer_tenant_enabled_state_and_roles_are_verified(change):
    data = identity('operator')
    data.update(change)
    with pytest.raises(acceptance.AcceptanceError):
        acceptance.verify_identity('operator', data, config())


def test_operator_cannot_have_build_or_review_privileges():
    data = identity('operator')
    data['roles'].append('REVIEWER')
    with pytest.raises(acceptance.AcceptanceError):
        acceptance.verify_identity('operator', data, config())


def test_subjects_are_compared_after_actual_server_resolution():
    identities = {role: identity(role) for role in acceptance.ROLES}
    acceptance.verify_distinct(identities)
    identities['reviewer']['subject'] = identities['builder']['subject']
    with pytest.raises(acceptance.AcceptanceError):
        acceptance.verify_distinct(identities)


def test_identity_evidence_is_whitelisted_and_contains_no_login_values():
    safe = acceptance.verify_identity('operator', identity('operator'), config())
    assert safe['roles'] == ['OPERATOR']
    assert 'operator-subject' not in json.dumps(safe)
    assert len(safe['subjectDigest']) == 64


@pytest.mark.parametrize('origin', ['http://localhost:5174', 'http://example.org:5173', 'https://localhost:5173', 'http://user:password@localhost:5173', 'http://localhost:5173/?token=value'])
def test_only_the_single_local_studio_entry_is_used(origin):
    with pytest.raises(acceptance.AcceptanceError):
        acceptance.single_origin(origin)


def test_single_origin_accepts_both_local_host_spellings_on_same_port():
    assert acceptance.single_origin('http://127.0.0.1:5173/') == 'http://127.0.0.1:5173'
    assert acceptance.single_origin('http://localhost:5173') == 'http://localhost:5173'


@pytest.mark.parametrize('issuer', ['http://example.org/realms/uap', 'http://localhost:8180/realms/master', 'http://localhost:8180/realms/uap?x=1', 'http://admin:password@localhost:8180/realms/uap'])
def test_provisioning_cannot_target_remote_or_other_realms(issuer):
    with pytest.raises(acceptance.AcceptanceError):
        acceptance.local_issuer(issuer)


def test_missing_private_accounts_has_safe_error_without_file_contents(tmp_path):
    with pytest.raises(acceptance.MissingInput) as caught:
        acceptance.load_accounts(tmp_path / 'missing.json')
    assert 'password' not in str(caught.value).lower()


def test_read_actual_admin_note_by_labels_without_using_keycloak_admin(tmp_path):
    note = tmp_path / 'login.txt'
    note.write_text('Keycloak管理账号：admin-only\nKeycloak管理密码：SYNTHETIC_KC\n平台演示账号：platform-only\n平台演示密码：SYNTHETIC_PLATFORM\n', encoding='utf-8')
    assert acceptance.read_admin(note) == {'username': 'platform-only', 'password': 'SYNTHETIC_PLATFORM'}


def test_bootstrap_file_is_management_only_and_not_a_test_identity(tmp_path):
    path = tmp_path / 'private.env'
    path.write_text('KC_BOOTSTRAP_ADMIN_USERNAME=setup\nKC_BOOTSTRAP_ADMIN_PASSWORD=SYNTHETIC_KC\n', encoding='utf-8')
    assert acceptance.bootstrap_values(path)['username'] == 'setup'
    with pytest.raises(acceptance.AcceptanceError):
        acceptance.verify_identity('operator', {'issuer': '_local', 'roles': ['ADMIN']}, config())


def test_expectations_are_independent_of_seed_execution_tests_and_cover_eight_apps(tmp_path):
    path = tmp_path / 'expectations.json'
    value = {'classification': 'SYNTHETIC_MOCK_SYNC_EXPECTATIONS', 'applications': {app: {'version': acceptance.DOMAIN_VERSION, 'inputs': {}, 'expectedDecisions': {'ready': 'unknown'}} for app in acceptance.APP_IDS}}
    path.write_text(json.dumps(value), encoding='utf-8')
    rows, digest = acceptance.expectations(path)
    assert set(rows) == acceptance.APP_IDS and len(digest) == 64
    value['applications'].pop('manufacturing')
    path.write_text(json.dumps(value), encoding='utf-8')
    with pytest.raises(acceptance.MissingInput):
        acceptance.expectations(path)


@pytest.mark.parametrize('value', [[], {}, {'classification': 'SYNTHETIC_SEED_SNAPSHOT_NOT_FULL_BUSINESS_ACCEPTANCE', 'applications': {}}])
def test_seed_or_unstructured_expected_results_do_not_satisfy_mock_business_oracle(tmp_path, value):
    path = tmp_path / 'bad.json'
    path.write_text(json.dumps(value), encoding='utf-8')
    with pytest.raises(acceptance.MissingInput):
        acceptance.expectations(path)


def test_missing_mock_oracle_is_not_synthesized_from_actual_output():
    assert acceptance.expectations(None) == ({}, None)


def test_report_and_task_pin_the_same_snapshot_package_deployment_and_sop():
    values = task_fixture()
    safe = acceptance.assert_task(*values)
    assert safe['snapshotId'] == 'snapshot-fixture' and safe['stepCount'] == 1
    assert 'result' not in safe and 'context' not in safe


@pytest.mark.parametrize('field', ['environmentId', 'appId', 'packageId', 'version', 'packageDigest', 'deploymentRevision', 'bindingKind'])
def test_changed_task_binding_is_detected(field):
    values = list(task_fixture())
    values[0]['environmentBinding'][field] = 'CHANGED'
    with pytest.raises(acceptance.AcceptanceError):
        acceptance.assert_task(*values)


@pytest.mark.parametrize('field', ['snapshotId', 'packageDigest', 'templateDigest', 'assemblyManifest', 'resolvedDomainProfiles', 'resolvedSemanticMappings', 'skillExecution', 'sources', 'resultDigest', 'decisionsDigest'])
def test_missing_or_tampered_evidence_is_not_a_pass(field):
    values = list(task_fixture())
    values[2].pop(field)
    with pytest.raises(acceptance.AcceptanceError):
        acceptance.assert_task(*values)


def test_unknown_provenance_is_not_relabelled_mock():
    values = list(task_fixture())
    values[2]['sourceMode'] = 'unknown'
    with pytest.raises(acceptance.AcceptanceError):
        acceptance.assert_task(*values)


def test_independent_decisions_fail_even_when_tool_execution_succeeded():
    values = list(task_fixture())
    values[5]['expectedDecisions']['material-current'] = 'pass'
    with pytest.raises(acceptance.AcceptanceError):
        acceptance.assert_task(*values)


def test_unexecuted_required_steps_and_skills_fail():
    values = list(task_fixture())
    values[5]['requiredStepIds'].append('not-executed')
    with pytest.raises(acceptance.AcceptanceError):
        acceptance.assert_task(*values)


def test_installation_failure_prevents_any_business_request(tmp_path):
    class NoRequests:
        def request(self, *args):
            raise AssertionError('Business call after failed installation')
    report = acceptance.Evidence(tmp_path / 'evidence')
    with pytest.raises(acceptance.AcceptanceError):
        acceptance.execute_apps(NoRequests(), {'status': 'FAILED', 'failures': [{'type': 'failure'}]}, {}, report, 5)
    assert not report.result['tasks']


def test_missing_app_coverage_prevents_business_request(tmp_path):
    class NoRequests:
        def request(self, *args):
            raise AssertionError('Business call with incomplete applications')
    with pytest.raises(acceptance.AcceptanceError):
        acceptance.execute_apps(NoRequests(), {'status': 'COMPLETED', 'applications': []}, {}, acceptance.Evidence(tmp_path / 'evidence'), 5)


def test_mutating_transport_timeout_is_not_replayed():
    calls = []
    class Request:
        def fetch(self, *args, **kwargs):
            calls.append((args, kwargs))
            raise RuntimeError('SYNTHETIC_SECRET_IN_EXCEPTION')
    session = acceptance.OidcSessions(None, 'http://localhost:5173', config())
    session.contexts['operator'] = SimpleNamespace(request=Request())
    session.authorization['operator'] = 'Bearer SYNTHETIC_ISSUED'
    with pytest.raises(acceptance.UnknownMutation) as caught:
        session.response('operator', 'POST', '/api/business/apps/example/tasks', {})
    assert len(calls) == 1 and 'SYNTHETIC_SECRET_IN_EXCEPTION' not in str(caught.value)


def test_unreadable_mutation_response_does_not_mean_safe_to_repeat():
    class Response:
        status = 200
        def json(self):
            raise ValueError('SYNTHETIC_RESPONSE')
    session = acceptance.OidcSessions(None, 'http://localhost:5173', config())
    session.response = lambda *args: Response()
    with pytest.raises(acceptance.UnknownMutation):
        session.request('operator', 'POST', '/api/business/apps/example/tasks', {})


def test_installer_bridge_preserves_unknown_mutation_type():
    class InstallationError(RuntimeError):
        pass
    class IndeterminateRequest(InstallationError):
        pass
    module = SimpleNamespace(InstallationError=InstallationError, IndeterminateRequest=IndeterminateRequest)
    class Session:
        def response(self, *args):
            raise acceptance.UnknownMutation('synthetic')
    api = acceptance.InstallerAPI(Session(), 'builder', module)
    with pytest.raises(IndeterminateRequest):
        api.call('POST', '/api/packages', {})


def test_evidence_keeps_skip_fail_unknown_separate_and_no_release_claim(tmp_path):
    report = acceptance.Evidence(tmp_path / 'evidence')
    report.record('business', 'PASS')
    report.record('historical-binding', 'SKIP')
    assert report.exit_code() == 2 and report.result['releaseEligible'] is False
    report.record('unknown-effect', 'UNKNOWN_EFFECT')
    assert report.exit_code() == 1
    assert report.result['counts']['PASS'] == 1 and report.result['counts']['SKIP'] == 1


def test_evidence_refuses_secret_bearing_fields(tmp_path):
    report = acceptance.Evidence(tmp_path / 'evidence')
    report.result['accessToken'] = 'SYNTHETIC_SECRET'
    with pytest.raises(acceptance.AcceptanceError):
        report.save()
    assert not (report.output / 'results.json').exists()


def test_existing_evidence_and_credentials_are_never_overwritten(tmp_path):
    path = tmp_path / 'private.json'
    path.write_text('SYNTHETIC_EXISTING', encoding='utf-8')
    with pytest.raises(acceptance.AcceptanceError):
        acceptance.private_write(path, config())
    assert path.read_text(encoding='utf-8') == 'SYNTHETIC_EXISTING'
    acceptance.Evidence(tmp_path / 'evidence')
    with pytest.raises(acceptance.AcceptanceError):
        acceptance.Evidence(tmp_path / 'evidence')


def test_without_execute_neither_accounts_nor_network_are_read(tmp_path, monkeypatch):
    def forbidden(*args):
        raise AssertionError('Prepared driver must remain inert')
    monkeypatch.setattr(acceptance, 'load_accounts', forbidden)
    args = SimpleNamespace(url='http://localhost:5173', output=str(tmp_path / 'prepared'), execute=False)
    assert acceptance.run(args) == 2
    value = json.loads((tmp_path / 'prepared/results.json').read_text(encoding='utf-8'))
    assert value['checks'][0]['status'] == 'SKIP'
