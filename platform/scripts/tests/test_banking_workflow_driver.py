"""Static safety checks for the Temporal SME human workflow driver.

These tests do not call the running fixture or read any real credential.
"""
import importlib.util
import json
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('banking_workflow_driver', ROOT / 'local/verify_banking_workflow.py')
driver = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(driver)


def fixture_target():
    return {
        'withTemporal': True,
        'environmentId': 'bank-fixture-mock',
        'urls': {'core': 'http://127.0.0.1:8188'},
        'temporal': {'address': '127.0.0.1:7235', 'namespace': 'default', 'taskQueue': 'bank-fixture'},
    }


def test_token_file_requires_all_four_roles_without_echoing_values(tmp_path):
    path = tmp_path / 'tokens.json'
    values = {role: 'SYNTHETIC-' + role for role in driver.TOKEN_ENV}
    path.write_text(json.dumps(values), encoding='utf-8')
    assert driver.load_tokens(path) == values
    path.write_text(json.dumps({key: value for key, value in values.items() if key != 'second'}), encoding='utf-8')
    with pytest.raises(ValueError) as error:
        driver.load_tokens(path)
    assert 'SYNTHETIC' not in str(error.value)


def test_fixture_target_rejects_non_loopback_or_wrong_temporal_configuration():
    assert driver.validate_fixture_target(fixture_target(), 'http://127.0.0.1:8188')['taskQueue'] == 'bank-fixture'
    wrong = fixture_target()
    wrong['urls']['core'] = 'http://127.0.0.1:9999'
    with pytest.raises(ValueError):
        driver.validate_fixture_target(wrong, 'http://127.0.0.1:8188')
    wrong = fixture_target()
    wrong['temporal']['taskQueue'] = 'other-queue'
    with pytest.raises(ValueError):
        driver.validate_fixture_target(wrong, 'http://127.0.0.1:8188')


def test_business_roles_are_least_privilege_and_independent():
    identities = {
        'operator': {'tenantId': 'tenant', 'subject': 'operator', 'roles': ['OPERATOR']},
        'reviewer': {'tenantId': 'tenant', 'subject': 'reviewer', 'roles': ['REVIEWER']},
        'second': {'tenantId': 'tenant', 'subject': 'second', 'roles': ['REVIEWER']},
    }
    assert driver.validate_identities(identities, {'tenantId': 'tenant', 'subject': 'builder', 'roles': ['ADMIN', 'BUILDER']})
    identities['reviewer']['roles'] = ['ADMIN', 'REVIEWER']
    with pytest.raises(ValueError):
        driver.validate_identities(identities, {'tenantId': 'tenant', 'subject': 'builder', 'roles': ['ADMIN', 'BUILDER']})


def test_deployment_requires_assembled_sme_workflow():
    app = {'sourceMode': 'mock', 'version': '1.1.0', 'packageDigest': 'digest'}
    package = {
        'id': 'bank-sme-presign', 'version': '1.1.0', 'status': 'PUBLISHED', 'digest': 'digest',
        'protocolVersion': '2.0', 'packageKind': 'application',
        'assemblyManifest': {'compilerVersion': 'uap-assembly-1.0', 'assemblyId': 'a', 'sourceApplication': {'version': '1.1.0'}, 'industryPackages': [{'packageId': 'banking-foundation'}]},
        'domainProfileReferences': [{'profileId': 'banking-service-domains'}],
        'semanticMappingReferences': [{'mappingId': 'banking-core-to-standards'}],
        'ontologyReferences': [{'bundleId': 'china-banking-ontology'}],
        'workflows': [{'id': 'presign-review', 'nodes': [{'id': node, 'type': 'human'} for node in ('professional-review', 'rectification', 'presign-decision')]}],
    }
    settings = {'releaseMode': 'strict', 'environmentId': 'bank-fixture-mock'}
    assert driver.validate_deployment(app, package, settings, '1.1.0', 'bank-fixture-mock')['workflowId'] == 'presign-review'
    package['assemblyManifest']['compilerVersion'] = 'legacy'
    with pytest.raises(ValueError):
        driver.validate_deployment(app, package, settings, '1.1.0', 'bank-fixture-mock')


def test_fixture_objects_are_unique_and_existing_rows_are_not_replaced():
    case = {'setup': {'replaceTypes': ['ContractDraft'], 'objects': [
        {'type': 'BankingCase', 'id': 'case-1', 'values': {}},
        {'type': 'ReviewFinding', 'id': 'finding-1', 'values': {'draftId': 'draft-1'}},
        {'type': 'ContractDraft', 'id': 'draft-1', 'values': {}},
    ]}}
    package = {'objectTypes': [{'id': 'ReviewFinding', 'fields': [{'name': 'draftId', 'refType': 'ContractDraft'}]}, {'id': 'ContractDraft', 'fields': []}, {'id': 'BankingCase', 'fields': []}]}
    actual = driver.isolated_fixture(case, 'run-1', package)
    assert actual['setup']['replaceTypes'] == []
    objects = actual['setup']['objects']
    assert len({item['id'] for item in objects}) == 3
    review = next(item for item in objects if item['type'] == 'ReviewFinding')
    draft = next(item for item in objects if item['type'] == 'ContractDraft')
    assert review['values']['draftId'] == draft['id']
