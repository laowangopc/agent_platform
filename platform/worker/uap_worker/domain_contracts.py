"""Compile platform-owned domain schemas without network or executable hooks."""
from __future__ import annotations

from urllib.parse import unquote

from .common import WorkerError, canonical
from .schemas import check_schema


def check_domain_schema(schema: object, label: str) -> None:
    check_schema(schema, label)
    anchors, refs = {}, []
    forbidden = {'$data', 'script', 'function', 'validator', 'customValidator',
                 'x-script', 'x-function', 'x-validator', 'x-code', 'x-eval', 'x-python', 'x-java', 'x-javascript'}
    named_schemas = {'properties', 'patternProperties', '$defs', 'definitions', 'dependentSchemas'}

    def walk(value):
        if isinstance(value, dict):
            if set(value) & forbidden:
                raise WorkerError('SCHEMA_EXECUTION_EXTENSION_DENIED', 'Domain schemas cannot define host functions or executable validators', 422)
            for key in ('$anchor', '$dynamicAnchor'):
                if key in value:
                    anchor = value[key]
                    if anchor in anchors and anchors[anchor] is not value:
                        raise WorkerError('SCHEMA_REFERENCE_INVALID', 'Domain schema contains ambiguous local anchors', 422)
                    anchors[anchor] = value
            for key, item in value.items():
                if key in {'$ref', '$dynamicRef', '$recursiveRef'}: refs.append(item)
                elif key in named_schemas and isinstance(item, dict):
                    for child in item.values(): walk(child)
                elif key not in {'default', 'const', 'enum', 'examples'}: walk(item)
        elif isinstance(value, list):
            for child in value: walk(child)

    walk(schema)
    for ref in refs:
        fragment = unquote(ref[1:])
        if not fragment: continue
        if not fragment.startswith('/'):
            if fragment not in anchors:
                raise WorkerError('SCHEMA_REFERENCE_INVALID', 'Domain schema references an undefined local anchor', 422)
            continue
        current = schema
        try:
            for raw in fragment[1:].split('/'):
                segment = raw.replace('~1', '/').replace('~0', '~')
                if isinstance(current, dict): current = current[segment]
                elif isinstance(current, list) and segment.isdigit(): current = current[int(segment)]
                else: raise KeyError(segment)
            if not isinstance(current, (dict, bool)): raise KeyError(fragment)
        except (KeyError, IndexError, ValueError, TypeError) as exc:
            raise WorkerError('SCHEMA_REFERENCE_INVALID', 'Domain schema references an undefined local schema', 422) from exc


def validate_domain_profile(body: dict) -> dict:
    definition = body.get('definition')
    issues = []
    if not isinstance(definition, dict) or len(canonical(definition)) > 1_000_000:
        return {'valid': False, 'issues': [{'code': 'DOMAIN_PROFILE_INVALID', 'path': 'definition', 'message': 'A bounded domain profile definition is required'}]}
    operations = definition.get('operations')
    if not isinstance(operations, list) or not 1 <= len(operations) <= 1000:
        return {'valid': False, 'issues': [{'code': 'DOMAIN_PROFILE_INVALID', 'path': 'operations', 'message': 'A domain profile requires one to one thousand operations'}]}
    for index, operation in enumerate(operations):
        if not isinstance(operation, dict):
            issues.append({'code': 'DOMAIN_OPERATION_INVALID', 'path': f'operations.{index}', 'message': 'Operation must be an object'})
            continue
        for field in ('inputSchema', 'outputSchema'):
            path = f'operations.{index}.{field}'
            try:
                if not isinstance(operation.get(field), (dict, bool)):
                    raise WorkerError('SCHEMA_INVALID', 'Operation schemas must be explicit objects or booleans', 422)
                check_domain_schema(operation[field], path)
            except WorkerError as exc:
                issues.append({'code': exc.code, 'path': path, 'message': exc.message})
    return {'valid': not issues, 'issues': issues}
