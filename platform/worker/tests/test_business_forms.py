"""Deferred validation cases for published business form boundaries; no live services."""
from decimal import Decimal

import pytest

from uap_worker.common import WorkerError
from uap_worker.schemas import check_business_form_schema, parse_business_decimal, validate_business_inputs


FORM = {
    'type': 'object', 'additionalProperties': False, 'required': ['details', 'items'],
    'properties': {
        'details': {'type': 'object', 'additionalProperties': False, 'required': ['date', 'amount'],
                    'properties': {'date': {'type': 'string', 'format': 'date'},
                                   'amount': {'type': 'number', 'minimum': 0, 'maximum': Decimal('10.000000000000000001')}}},
        'items': {'type': 'array', 'minItems': 1, 'maxItems': 2, 'uniqueItems': True,
                  'items': {'type': 'string', 'minLength': 2, 'maxLength': 4, 'pattern': '^[A-Z]+$'}},
    },
}


def good():
    return {'details': {'date': '2028-02-29', 'amount': Decimal('10.000000000000000001')}, 'items': ['AB']}


def test_nested_form_and_exact_decimal_boundary():
    validate_business_inputs(FORM, good())
    value = good()
    value['details']['amount'] = Decimal('10.000000000000000002')
    with pytest.raises(WorkerError) as error:
        validate_business_inputs(FORM, value)
    assert error.value.code == 'BUSINESS_INPUT_INVALID'


@pytest.mark.parametrize('value', [
    {'details': {'date': '2027-02-29', 'amount': 1}, 'items': ['AB']},
    {'details': {'date': '2028-02-29'}, 'items': ['AB']},
    {'details': {'date': '2028-02-29', 'amount': -1}, 'items': ['AB']},
    {'details': {'date': '2028-02-29', 'amount': 1, 'extra': True}, 'items': ['AB']},
    {'details': {'date': '2028-02-29', 'amount': True}, 'items': ['AB']},
    {'details': {'date': '2028-02-29', 'amount': 1}, 'items': []},
    {'details': {'date': '2028-02-29', 'amount': 1}, 'items': ['AB', 'AB']},
    {'details': {'date': '2028-02-29', 'amount': 1}, 'items': ['lowercase']},
])
def test_invalid_nested_values_are_rejected_without_echoing_input(value):
    with pytest.raises(WorkerError) as error:
        validate_business_inputs(FORM, value)
    assert error.value.code == 'BUSINESS_INPUT_INVALID'
    assert 'lowercase' not in error.value.message


def test_local_references_nullable_types_and_integral_decimals():
    schema = {'type': 'object', '$defs': {'count': {'type': ['integer', 'null']}},
              'required': ['count'], 'properties': {'count': {'$ref': '#/$defs/count'}}}
    for value in [None, Decimal('2.0')]:
        validate_business_inputs(schema, {'count': value})
    with pytest.raises(WorkerError):
        validate_business_inputs(schema, {'count': Decimal('2.1')})
    with pytest.raises(WorkerError):
        validate_business_inputs(schema, {})


def test_remote_references_remain_forbidden():
    with pytest.raises(WorkerError) as error:
        validate_business_inputs({'$ref': 'https://example.invalid/schema'}, {})
    assert error.value.code == 'SCHEMA_REMOTE_REFERENCE_DENIED'


@pytest.mark.parametrize('schema', [False, True, [], 'not-a-schema'])
def test_business_application_form_definition_requires_a_schema_object(schema):
    with pytest.raises(WorkerError) as error:
        check_business_form_schema(schema)
    assert error.value.code == 'BUSINESS_FORM_SCHEMA_INVALID'


def test_boolean_operation_and_human_schemas_keep_their_json_schema_meaning():
    validate_business_inputs(True, {'value': 'allowed'})
    with pytest.raises(WorkerError) as error:
        validate_business_inputs(False, {})
    assert error.value.code == 'BUSINESS_INPUT_INVALID'


def test_integral_schema_keywords_remain_valid_without_rounding_decimal_inputs():
    import json
    body = json.loads('{"schema":{"type":"object","properties":{"text":{"type":"string","minLength":2.0},"amount":{"type":"number","maximum":10.000000000000000001}}},"inputs":{"text":"AB","amount":10.000000000000000001}}', parse_float=parse_business_decimal)
    validate_business_inputs(body['schema'], body['inputs'])
    assert body['inputs']['amount'] == Decimal('10.000000000000000001')
    assert isinstance(parse_business_decimal('1e100000'), Decimal)


@pytest.mark.asyncio
async def test_human_approval_checks_format_before_recording_decision(monkeypatch):
    from uap_worker import workflow_engine
    from temporalio.exceptions import ApplicationError

    async def allowed(context):
        return {'authorized': True}

    monkeypatch.setattr(workflow_engine, 'reauthorize', allowed)
    payload = {'context': {'tenantId': 'synthetic', 'subject': 'reviewer'}, 'decision': 'approve',
               'inputSchema': {'type': 'object', 'required': ['date'], 'properties': {'date': {'type': 'string', 'format': 'date'}}},
               'formData': {'date': '2027-02-29'}}
    with pytest.raises(ApplicationError) as error:
        await workflow_engine.authorize_node(payload)
    assert error.value.type == 'BUSINESS_INPUT_INVALID'
    payload['formData']['date'] = '2028-02-29'
    assert await workflow_engine.authorize_node(payload) == {'authorized': True}
