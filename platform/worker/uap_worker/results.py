"""Full business-result contract shared by every report renderer."""
from __future__ import annotations
from copy import deepcopy
from .common import digest
from .schemas import check_schema, validate_value

DEFAULT_RESULT_SCHEMA = {
    'type': 'object', 'required': ['summary', 'facts', 'decisions', 'citations', 'limitations', 'modelUsed'],
    'properties': {
        'summary': {'type': 'string', 'minLength': 1, 'maxLength': 16000},
        'facts': {'type': 'array', 'maxItems': 100000, 'items': {'type': 'object', 'required': ['id', 'type'], 'properties': {'id': {'type': 'string'}, 'type': {'type': 'string'}, 'values': {'type': ['object', 'array', 'string', 'number', 'boolean', 'null']}, 'revision': {'type': 'integer', 'minimum': 1}, 'citationId': {'type': 'string'}, 'kind': {'type': 'string'}}}},
        'decisions': {'type': 'array', 'maxItems': 10000, 'items': {'type': 'object', 'required': ['id', 'status'], 'properties': {'id': {'type': 'string'}, 'status': {'enum': ['pass', 'fail', 'unknown', 'not_applicable']}, 'reason': {'type': ['string', 'null']}}}},
        'citations': {'type': 'array', 'maxItems': 100000, 'items': {'type': 'object', 'required': ['id'], 'properties': {'id': {'type': 'string', 'minLength': 1}, 'kind': {'type': 'string'}}}},
        'limitations': {'type': 'array', 'maxItems': 1000, 'items': {'type': 'string', 'maxLength': 4000}},
        'modelUsed': {'type': 'boolean'},
        'skills': {'type': 'array', 'items': {'type': 'object', 'required': ['skillId', 'status', 'output'], 'properties': {'skillId': {'type': 'string'}, 'status': {'enum': ['COMPLETED']}}}},
        'nodes': {'type': 'object', 'additionalProperties': {'type': 'object'}},
    },
}


def result_schema(custom: dict | None = None) -> dict:
    if custom is None:
        return deepcopy(DEFAULT_RESULT_SCHEMA)
    if not isinstance(custom, dict):
        from .common import WorkerError
        raise WorkerError('REPORT_SCHEMA_INVALID', 'report.resultSchema must be a JSON Schema object', 422)
    check_schema(custom, 'report.resultSchema')
    # Preserve the imported schema's local-document references after embedding it.
    def relocate(value):
        if isinstance(value, dict):
            return {k: ('#/allOf/1' + v[1:] if k in {'$ref', '$dynamicRef', '$recursiveRef'} and isinstance(v, str) and (v == '#' or v.startswith('#/')) else relocate(v)) for k, v in value.items()}
        if isinstance(value, list):
            return [relocate(v) for v in value]
        return value
    effective = {'allOf': [deepcopy(DEFAULT_RESULT_SCHEMA), relocate(custom)]}
    check_schema(effective, 'effective report result schema')
    return effective


def validate_result(result: object, custom: dict | None = None) -> dict:
    effective = result_schema(custom)
    validate_value(effective, result, 'Complete report result')
    return {'resultSchemaDigest': digest(effective), 'resultDigest': digest(result)}
