import copy
import pytest
from uap_worker.common import WorkerError, digest
from uap_worker.jsonld_contexts import validate_contexts


def locked(context):
    return {'id': 'customer', 'version': '1.0.0', 'digest': digest(context), 'context': context}


def test_optional_local_context_preserves_legacy_packages():
    validate_contexts({})
    validate_contexts({'jsonLdContexts': [locked({'id': '@id', 'type': '@type', 'name': 'urn:customer:name'})]})


@pytest.mark.parametrize('context', [
    {'@import': 'https://example.invalid/context'},
    {'@base': 'file:///private/'},
    {'name': {'@id': 'urn:customer:name', '@context': {'local': 'urn:local'}}},
    {'name': {'@id': 'urn:customer:name', '@container': '@list'}},
])
def test_context_options_cannot_load_external_or_dynamic_documents(context):
    with pytest.raises(WorkerError) as rejected:
        validate_contexts({'jsonLdContexts': [locked(context)]})
    assert rejected.value.code == 'JSONLD_CONTEXT_UNSAFE'


def test_digest_change_duplicate_and_wrong_version_are_rejected():
    original = locked({'name': 'urn:customer:name'})
    for contexts in [[{**original, 'digest': '0' * 64}], [original, copy.deepcopy(original)], [{**original, 'version': '01.0.0'}]]:
        with pytest.raises(WorkerError):
            validate_contexts({'jsonLdContexts': contexts})
