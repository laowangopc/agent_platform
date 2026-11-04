"""Domain publication validates real local JSON Schemas, without host execution."""
from copy import deepcopy

import pytest

from uap_worker.domain_contracts import validate_domain_profile


def profile(schema):
    return {'definition': {'operations': [{'id': 'read', 'inputSchema': schema, 'outputSchema': True}]}}


def test_valid_local_references_and_business_field_named_script():
    schema = {'type': 'object', '$defs': {'value': {'type': 'string'}},
              'properties': {'script': {'$ref': '#/$defs/value'}}}
    assert validate_domain_profile(profile(schema)) == {'valid': True, 'issues': []}


@pytest.mark.parametrize('schema,code', [
    ({'type': 'bogus'}, 'SCHEMA_INVALID'),
    ({'$ref': 'https://example.test/schema'}, 'SCHEMA_REMOTE_REFERENCE_DENIED'),
    ({'$id': 'https://example.test/base', 'type': 'string'}, 'SCHEMA_BASE_URI_DENIED'),
    ({'$ref': '#/$defs/missing'}, 'SCHEMA_REFERENCE_INVALID'),
    ({'$ref': '#missing'}, 'SCHEMA_REFERENCE_INVALID'),
    ({'type': 'object', 'x-validator': 'eval(inputs)'}, 'SCHEMA_EXECUTION_EXTENSION_DENIED'),
    ({'type': 'object', 'function': 'host.run'}, 'SCHEMA_EXECUTION_EXTENSION_DENIED'),
])
def test_invalid_schema_cannot_qualify_domain_asset(schema, code):
    result = validate_domain_profile(profile(schema))
    assert result['valid'] is False
    assert result['issues'][0]['code'] == code and result['issues'][0]['path'] == 'operations.0.inputSchema'


def test_boolean_schemas_and_escaped_local_pointer_are_supported():
    assert validate_domain_profile(profile(False))['valid']
    assert validate_domain_profile(profile({'$defs': {'a/b': {'type': 'number'}}, '$ref': '#/$defs/a~1b'}))['valid']


def test_every_operation_schema_is_checked_without_mutating_definition():
    body = profile({'type': 'object'})
    body['definition']['operations'].append({'id': 'second', 'inputSchema': True, 'outputSchema': {'type': 'broken'}})
    original = deepcopy(body)
    result = validate_domain_profile(body)
    assert body == original and not result['valid']
    assert result['issues'][0]['path'] == 'operations.1.outputSchema'
