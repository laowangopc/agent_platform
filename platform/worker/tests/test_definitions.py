from copy import deepcopy
import pytest
from uap_worker import capabilities
from uap_worker.common import WorkerError
from uap_worker.definitions import validate_definitions
from uap_worker.schemas import check_schema, validate_value


def definition():
    return {'context': {'tenantId': 't1', 'subject': 'operator'}, 'package': {'skills': [{'id': 'lookup', 'toolIds': ['read']}], 'agents': [{'id': 'agent', 'skillIds': ['lookup']}], 'report': {}}}


def test_builtin_ontology_and_decision_tools_are_publishable():
    body = definition()
    body['package']['skills'][0]['toolIds'] = ['ontology.query', 'decision.results', 'decision.issues']
    result = validate_definitions(body)
    assert result['valid'] is True
    assert {s['id'] for s in result['capabilities']} == {'ontology.query', 'decision.results', 'decision.issues'}


@pytest.fixture
def registry(monkeypatch):
    configured = {'read': {'adapter': 'http', 'effect': 'read'}, 'write': {'adapter': 'http', 'effect': 'write', 'approvalPolicy': 'automatic'}}
    monkeypatch.setattr(capabilities, 'registry', lambda: deepcopy(configured))
    return configured


def test_automatic_write_requires_explicit_tenant_and_subject_grants(registry):
    body = definition()
    body['package']['skills'][0]['toolIds'] = ['write']
    with pytest.raises(WorkerError) as error:
        validate_definitions(body)
    assert error.value.code == 'CAPABILITY_POLICY_INVALID'
    registry['write'].update(tenants=['t1'], subjects=['operator'])
    assert validate_definitions(body)['valid'] is True
    registry['write']['subjects'] = 'operator'
    with pytest.raises(WorkerError):
        validate_definitions(body)


def test_expert_write_is_denied_and_budget_is_bounded(registry):
    registry['write'].update(tenants=['t1'], subjects=['operator'])
    body = definition()
    body['package']['skills'].append({'id': 'mutate', 'toolIds': ['write']})
    body['package']['agents'][0]['collaboration'] = {'agents': ['expert']}
    body['package']['agents'].append({'id': 'expert', 'skillIds': ['mutate']})
    with pytest.raises(WorkerError) as error:
        validate_definitions(body)
    assert error.value.code == 'AGENT_EXPERT_WRITE_DENIED'
    body = definition()
    body['package']['agents'][0]['budget'] = {'maxSteps': 13}
    with pytest.raises(WorkerError) as error:
        validate_definitions(body)
    assert error.value.code == 'AGENT_BUDGET_INVALID'


def test_dependency_cycles_and_agent_dependency_whitelist(registry):
    body = definition()
    body['package']['skills'] += [{'id': 'base', 'toolIds': []}]
    body['package']['skills'][0]['dependencies'] = ['base']
    with pytest.raises(WorkerError) as error:
        validate_definitions(body)
    assert error.value.code == 'AGENT_SKILL_INVALID'
    body['package']['agents'][0]['skillIds'].append('base')
    assert validate_definitions(body)['valid']
    body['package']['skills'][1]['dependencies'] = ['lookup']
    with pytest.raises(WorkerError) as error:
        validate_definitions(body)
    assert error.value.code == 'SKILL_DEPENDENCY_CYCLE'


def test_remote_schema_refs_and_nested_base_uris_are_denied():
    for schema in ({'$ref': 'https://example.com/schema'}, {'properties': {'x': {'$id': 'https://example.com/', '$ref': '#thing'}}}):
        with pytest.raises(WorkerError):
            check_schema(schema)
    with pytest.raises(WorkerError) as error:
        validate_value({'$ref': '#/$defs/absent'}, {}, 'fixture')
    assert error.value.code == 'SCHEMA_REFERENCE_INVALID'


@pytest.mark.asyncio
async def test_manifest_drift_and_optional_null_omission(registry):
    spec = capabilities.safe_spec('read', {'adapter': 'http', 'effect': 'read', 'version': None})
    assert 'version' not in spec and 'inputSchema' not in spec and spec['approvalPolicy'] == 'none'
    context = {'expectedCapabilityDigests': {'read': spec['configDigest']}}
    # First compare against the exact configuration used to create the manifest.
    registry['read']['version'] = None
    assert (await capabilities.resolve('read', context))['effect'] == 'read'
    registry['read']['url'] = 'https://changed.example.com'
    with pytest.raises(WorkerError) as error:
        await capabilities.resolve('read', context)
    assert error.value.code == 'CAPABILITY_CONFIGURATION_CHANGED'


def test_dynamic_binding_cannot_upload_sandbox_script(registry):
    body = definition()
    body['trustedBindings'] = [{'id': 'custom', 'adapter': 'sandbox', 'effect': 'read', 'script': 'def main(inputs): return inputs'}]
    with pytest.raises(WorkerError):
        validate_definitions(body)
