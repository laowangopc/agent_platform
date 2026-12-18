"""Installer safety/contract tests. Synthetic API doubles only; no credentials read.

Prepared alongside implementation. Execute in the centralized test phase.
"""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path

import pytest


spec = importlib.util.spec_from_file_location('domain_asset_installer', Path(__file__).resolve().parents[1] / 'install_domain_assets.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


BUILDER = {'tenantId': 'synthetic', 'subject': 'builder-1', 'roles': ['BUILDER']}
REVIEWER = {'tenantId': 'synthetic', 'subject': 'reviewer-1', 'roles': ['REVIEWER']}


class FakeAPI:
    def __init__(self, identity=BUILDER):
        self.identity = deepcopy(identity)
        self.calls, self.records, self.handlers = [], {}, {}

    def call(self, method, path, body=None, missing=False):
        self.calls.append((method, path, deepcopy(body)))
        if (method, path) in self.handlers:
            return self.handlers[method, path](body)
        if method == 'GET' and path == '/api/me':
            return deepcopy(self.identity)
        if method == 'GET' and path in self.records:
            return deepcopy(self.records[path])
        if method == 'GET' and missing:
            return None
        raise AssertionError('Unexpected synthetic API call: ' + method + ' ' + path)


def profile():
    return {'id': 'profile-a', 'version': '1.1.0', 'name': '合成能力模型', 'definition': {'serviceDomains': [{'id': 'review', 'name': '复核', 'ownerTeam': '合成团队'}], 'operations': [{'id': 'read', 'serviceDomainId': 'review', 'capabilityId': 'decision.results', 'effect': 'read', 'inputSchema': {}, 'outputSchema': {}}]}}


def test_credentials_are_file_or_environment_only_and_do_not_leak_errors(tmp_path):
    secret = 'SYNTHETIC_SECRET_DO_NOT_LOG'
    path = tmp_path / 'protected.json'
    path.write_text(json.dumps({'accessToken': secret, 'reviewerAccessToken': 'REVIEWER_FIXTURE'}), encoding='utf-8')
    assert installer.credentials(path, {}) == (secret, 'REVIEWER_FIXTURE')
    assert installer.credentials(path, {'UAP_ACCESS_TOKEN': 'ENVIRONMENT_FIXTURE'})[0] == 'ENVIRONMENT_FIXTURE'
    path.write_text(json.dumps({'accessToken': secret, 'unexpected': secret}), encoding='utf-8')
    with pytest.raises(installer.InstallationError) as caught:
        installer.credentials(path, {})
    assert secret not in str(caught.value)


@pytest.mark.parametrize('identity', [BUILDER, {**REVIEWER, 'tenantId': 'another'}, {**REVIEWER, 'roles': ['OPERATOR']}])
def test_reviewer_is_a_real_distinct_authorized_identity(identity):
    with pytest.raises(installer.InstallationError):
        installer.Installer(FakeAPI(), FakeAPI(identity))


def test_same_version_different_definition_is_never_overwritten():
    api = FakeAPI()
    source = profile()
    route = '/api/domain-profiles/profile-a/versions/1.1.0'
    api.records[route] = {**source, 'definition': {'changed': True}, 'status': 'DRAFT', 'revision': 9}
    with pytest.raises(installer.InstallationError, match='same-version'):
        installer.Installer(api).ensure_reviewed('domain-profiles', source)
    assert all(method == 'GET' for method, _, _ in api.calls)


def test_missing_reviewer_submits_and_preserves_pending_state():
    api = FakeAPI()
    source = profile()
    route = '/api/domain-profiles/profile-a/versions/1.1.0'
    current = {**source, 'owner': BUILDER['subject'], 'status': 'DRAFT', 'revision': 1, 'digest': 'a' * 64}
    api.records[route] = current
    api.handlers['POST', route + '/validate'] = lambda body: {**current, 'revision': 2, 'validation': {'valid': True}}
    api.handlers['POST', route + '/submit-review'] = lambda body: {**current, 'revision': 3, 'status': 'REVIEW'}
    with pytest.raises(installer.PendingReview):
        installer.Installer(api).ensure_reviewed('domain-profiles', source)
    posts = [path for method, path, _ in api.calls if method == 'POST']
    assert posts == [route + '/validate', route + '/submit-review']
    assert not any('/review' == path[-7:] for path in posts)


def test_new_asset_version_uses_versions_route_and_independent_review():
    api, reviewer = FakeAPI(), FakeAPI(REVIEWER)
    source = profile()
    api.records['/api/domain-profiles/profile-a'] = {'id': 'profile-a', 'versions': [{'version': '1.0.0'}]}
    route = '/api/domain-profiles/profile-a/versions/1.1.0'
    current = {**source, 'owner': BUILDER['subject'], 'revision': 1, 'status': 'DRAFT', 'digest': 'b' * 64}
    api.handlers['POST', '/api/domain-profiles/profile-a/versions'] = lambda body: deepcopy(current)
    api.handlers['POST', route + '/validate'] = lambda body: {**current, 'revision': 2, 'validation': {'valid': True}}
    api.handlers['POST', route + '/submit-review'] = lambda body: {**current, 'revision': 3, 'status': 'REVIEW'}
    reviewer.handlers['POST', route + '/review'] = lambda body: {**current, 'revision': 4, 'status': 'RELEASED'}
    result = installer.Installer(api, reviewer).ensure_reviewed('domain-profiles', source)
    assert result['status'] == 'RELEASED'
    create = next(body for method, path, body in api.calls if method == 'POST' and path.endswith('/versions'))
    assert set(create) == {'version', 'definition'}
    assert reviewer.calls[-1][2]['expectedRevision'] == 3
    assert not any(method == 'PUT' for method, _, _ in api.calls + reviewer.calls)


def test_ontology_file_order_normalization_preserves_existing_review():
    api = FakeAPI()
    source = {'id': 'align', 'version': '1.1.0', 'name': '合成标准', 'definition': {'files': [{'path': 'z.ttl'}, {'path': 'a.ttl'}]}}
    api.records['/api/ontology-bundles/align/versions/1.1.0'] = {**source, 'definition': installer.normalized_definition('ontology-bundles', source['definition']), 'status': 'RELEASED', 'digest': 'c' * 64}
    assert installer.Installer(api).ensure_reviewed('ontology-bundles', source)['status'] == 'RELEASED'
    assert all(method == 'GET' for method, _, _ in api.calls)


def test_connection_revisions_are_queried_without_repointing_connections():
    api = FakeAPI()
    api.records['/api/connections'] = [{'id': 'existing-mock', 'revision': 7, 'config': {'sourceMode': 'mock', 'effect': 'read'}}]
    api.records['/api/ontology-bundles/china-banking-ontology/versions/1.0.2'] = {'status': 'RELEASED', 'digest': 'd' * 64}
    package = {'ontologyReferences': [{'bundleId': 'china-banking-ontology', 'version': '1.0.2', 'digest': '0' * 64}], 'capabilityBindings': [{'id': 'lookup', 'connectionId': 'existing-mock', 'connectionRevision': 1, 'effect': 'read'}], 'mappings': [{'connectionId': 'existing-mock', 'connectionRevision': 1}]}
    result = installer.Installer(api).resolve_references(package)
    assert result['ontologyReferences'][0]['digest'] == 'd' * 64
    assert result['capabilityBindings'][0]['connectionRevision'] == 7
    assert result['mappings'][0]['connectionRevision'] == 7
    assert package['capabilityBindings'][0]['connectionRevision'] == 1
    assert all(method == 'GET' for method, _, _ in api.calls)


def test_bank_ontology_stays_pinned_to_its_reviewed_version():
    for version in ('1.0.0', '1.0.1', '1.1.0'):
        package = {'ontologyReferences': [{'bundleId': 'china-banking-ontology', 'version': version, 'digest': '0' * 64}]}
        with pytest.raises(installer.InstallationError, match='pinned'):
            installer.Installer(FakeAPI()).resolve_references(package)


@pytest.mark.parametrize('config', [{'sourceMode': 'live', 'effect': 'read'}, {'sourceMode': 'unknown'}, {'sourceMode': 'mock', 'effect': 'write'}, {'sourceMode': 'mock', 'enabled': False}])
def test_mock_install_refuses_live_unknown_disabled_or_wrong_effect(config):
    api = FakeAPI()
    api.records['/api/connections'] = [{'id': 'source', 'revision': 3, 'config': config}]
    with pytest.raises(installer.InstallationError):
        installer.Installer(api).connection_revision('source', 'read')


def application_fixture(api, *, timeout=False, evaluation_valid=True, existing=False):
    source = {'id': 'application', 'version': '1.1.0', 'name': '合成应用', 'protocolVersion': '2.0', 'packageKind': 'application', 'mappings': []}
    package = installer.normalized_package(source)
    source_digest, candidate_digest = installer.digest(package), 'e' * 64
    package_route = '/api/packages/application/versions/1.1.0'
    assembly_route = '/api/package-assemblies/application-1-1-0'
    foundation = {'id': 'foundation', 'version': '1.1.0', 'digest': 'f' * 64}
    definition = {'application': {'packageId': source['id'], 'version': source['version'], 'digest': source_digest}, 'industryReferences': [{'packageId': 'foundation', 'version': '1.1.0', 'digest': 'f' * 64}], 'implementation': {}}
    draft = {'id': 'application-1-1-0', 'name': source['name'] + ' 安装', 'status': 'DRAFT', 'revision': 1, 'definition': definition, 'packageId': source['id'], 'version': source['version'], 'digest': ''}
    sealed = {**draft, 'status': 'SEALED', 'revision': 3, 'digest': candidate_digest}
    evaluated = {**sealed, 'status': 'EVALUATED', 'revision': 5, 'evaluation': {'valid': evaluation_valid, 'candidateDigest': candidate_digest, 'modelAnswerQualityQualified': False}}
    published = {**evaluated, 'status': 'PUBLISHED', 'revision': 6}
    if existing:
        api.records[assembly_route] = deepcopy(published)
        api.records[package_route] = {**package, 'status': 'PUBLISHED', 'digest': candidate_digest}
    else:
        def import_package(body):
            api.records[package_route] = {**package, 'status': 'DRAFT', 'digest': source_digest}
            return deepcopy(api.records[package_route])
        api.handlers['POST', '/api/packages'] = import_package
        api.handlers['POST', '/api/package-assemblies'] = lambda body: deepcopy(draft)
        api.handlers['POST', assembly_route + '/preview'] = lambda body: {**draft, 'revision': 2, 'preview': {'valid': True}}
        api.handlers['POST', assembly_route + '/seal'] = lambda body: deepcopy(sealed)
        def evaluate(body):
            if timeout:
                api.records[assembly_route] = {**sealed, 'revision': 4, 'status': 'EVALUATING'}
                raise installer.IndeterminateRequest('SYNTHETIC_TIMEOUT')
            return deepcopy(evaluated)
        api.handlers['POST', assembly_route + '/evaluate'] = evaluate
        def publish(body):
            api.records[package_route] = {**package, 'status': 'PUBLISHED', 'digest': candidate_digest}
            return deepcopy(published)
        api.handlers['POST', assembly_route + '/publish'] = publish
    api.handlers['POST', '/api/snapshots'] = lambda body: {'id': 'snapshot-1', 'status': 'READY'}
    return source, foundation, assembly_route


def test_full_application_sequence_publishes_without_switching_traffic():
    api = FakeAPI()
    source, foundation, route = application_fixture(api)
    result = installer.Installer(api).application(source, foundation, {})
    assert result['status'] == 'PUBLISHED'
    assert result['modelAnswerQualityQualified'] is False
    posts = [(path, body) for method, path, body in api.calls if method == 'POST']
    assert [path.rsplit('/', 1)[-1] for path, _ in posts] == ['packages', 'package-assemblies', 'preview', 'seal', 'evaluate', 'publish', 'snapshots']
    revisions = [body['expectedRevision'] for path, body in posts if path.startswith(route + '/')]
    assert revisions == [1, 2, 3, 5]
    assert not any('/deploy' in path for _, path, _ in api.calls)


def test_evaluation_failure_never_publishes_or_deploys():
    api = FakeAPI()
    source, foundation, _ = application_fixture(api, evaluation_valid=False)
    with pytest.raises(installer.InstallationError, match='evaluation failed'):
        installer.Installer(api).application(source, foundation, {})
    assert not any(path.endswith('/publish') or path.endswith('/deploy') for _, path, _ in api.calls)


def test_evaluate_timeout_is_queried_and_never_blindly_replayed():
    api = FakeAPI()
    source, foundation, route = application_fixture(api, timeout=True)
    with pytest.raises(installer.InstallationError, match='still in progress'):
        installer.Installer(api, wait_seconds=0).application(source, foundation, {})
    assert sum(method == 'POST' and path == route + '/evaluate' for method, path, _ in api.calls) == 1
    assert any(method == 'GET' and path == route for method, path, _ in api.calls)
    assert not any(path.endswith('/publish') or path.endswith('/deploy') for _, path, _ in api.calls)


def test_matching_immutable_application_is_resumed_without_import_or_evaluate():
    api = FakeAPI()
    source, foundation, _ = application_fixture(api, existing=True)
    result = installer.Installer(api).application(source, foundation, {})
    assert result['assemblyId'] == 'application-1-1-0'
    assert [(method, path) for method, path, _ in api.calls if method != 'GET'] == [('POST', '/api/snapshots')]


def test_existing_assembly_with_different_implementation_is_not_reused():
    api = FakeAPI()
    source, foundation, route = application_fixture(api, existing=True)
    api.records[route]['definition']['implementation'] = {'parameters': {'changed': True}}
    with pytest.raises(installer.InstallationError, match='Retained assembly differs'):
        installer.Installer(api).application(source, foundation, {})
    assert all(method == 'GET' for method, _, _ in api.calls)


def test_any_installation_failure_blocks_every_deployment_before_mutation():
    api = FakeAPI()
    run = installer.Installer(api)
    run.report['applications'] = [{'id': 'app', 'version': '1.1.0', 'digest': 'a' * 64}]
    run.report['failures'] = [{'type': 'InstallationError', 'reason': 'other application failed'}]
    with pytest.raises(installer.InstallationError, match='no traffic switching'):
        run.deploy('mock')
    assert all(method == 'GET' for method, _, _ in api.calls)


def test_explicit_deploy_uses_trusted_environment_and_exact_cas():
    api = FakeAPI()
    api.records['/api/environment-binding'] = {'releaseMode': 'strict', 'environmentId': 'mock'}
    api.records['/api/environments'] = [{'id': 'mock'}]
    api.records['/api/packages/app/versions/1.1.0'] = {'status': 'PUBLISHED', 'digest': 'a' * 64}
    api.records['/api/environments/mock/deployments'] = [{'package_id': 'app', 'package_version': '1.0.0', 'revision': 8}]
    api.handlers['POST', '/api/environments/mock/deploy'] = lambda body: {'revision': 9}
    run = installer.Installer(api)
    run.report['applications'] = [{'id': 'app', 'version': '1.1.0', 'digest': 'a' * 64}]
    run.deploy('mock')
    assert api.calls[-1][2] == {'packageId': 'app', 'version': '1.1.0', 'expectedRevision': 8}
    assert run.report['trafficSwitched'] is True


def test_input_traversal_and_evidence_overwrite_are_refused(tmp_path):
    output = tmp_path / 'retained.json'
    output.write_text('retained failure', encoding='utf-8')
    with pytest.raises(installer.InstallationError, match='already exists'):
        installer.Installer(FakeAPI(), output=output)
    assert output.read_text(encoding='utf-8') == 'retained failure'
    run = installer.Installer(FakeAPI(), domains_root=tmp_path)
    with pytest.raises(installer.InstallationError, match='escaped'):
        run.load('../outside.json')


def test_gateway_timeout_on_a_mutation_is_an_unknown_outcome_and_tokens_are_read_per_request():
    import httpx
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path, request.headers['authorization']))
        if request.method == 'POST':
            return httpx.Response(504, text='<html>gateway timeout</html>')
        return httpx.Response(504 if request.url.path == '/slow' else 200, json={'status': 'EVALUATED'})
    tokens = iter(['first-token', 'second-token', 'third-token'])
    client = installer.Client('http://core.invalid', 'unused', token_source=lambda: next(tokens))
    client.client = httpx.Client(base_url='http://core.invalid', transport=httpx.MockTransport(handler))
    with pytest.raises(installer.IndeterminateRequest, match='not replayed'):
        client.call('POST', '/api/package-assemblies/a/evaluate', {'expectedRevision': 1})
    assert client.call('GET', '/api/package-assemblies/a') == {'status': 'EVALUATED'}
    with pytest.raises(installer.InstallationError) as error:  # a GET is safe to report as a plain failure
        client.call('GET', '/slow')
    assert not isinstance(error.value, installer.IndeterminateRequest)
    assert [s[2] for s in seen] == ['Bearer first-token', 'Bearer second-token', 'Bearer third-token']
    assert [m for m, _, _ in seen].count('POST') == 1  # never replayed
