"""Local-only JSON Schema validation. Schema references never fetch a remote URL."""
from __future__ import annotations

from jsonschema import Draft202012Validator, exceptions, validators
from .common import WorkerError
import json
from decimal import Decimal


def _business_integer(checker, value):
    if isinstance(value, bool):
        return False
    if isinstance(value, Decimal):
        return value.is_finite() and value == value.to_integral_value()
    return Draft202012Validator.TYPE_CHECKER.is_type(value, 'integer')


_BusinessValidator = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine('integer', _business_integer),
)


def parse_business_decimal(text: str) -> Decimal | int:
    value = Decimal(text)
    # JSON Schema integers include 2.0. Keep ordinary integral literals compatible
    # with the meta-schema without rounding fractional values or expanding huge exponents.
    if value.is_finite() and value.adjusted() <= 1000 and value == value.to_integral_value():
        return int(value)
    return value


def check_schema(schema: object, label: str = 'Schema') -> None:
    def walk(value, depth=0):
        if depth > 80:
            raise WorkerError('SCHEMA_DEPTH_LIMIT', f'{label} exceeds the schema depth limit', 422)
        if isinstance(value, dict):
            for key, item in value.items():
                if key in {'$ref', '$dynamicRef', '$recursiveRef'} and (not isinstance(item, str) or not item.startswith('#')):
                    raise WorkerError('SCHEMA_REMOTE_REFERENCE_DENIED', f'{label} may reference only its own document fragments', 422)
                # A nested base URI can turn a fragment into a network lookup.
                if key == '$id' and item:
                    raise WorkerError('SCHEMA_BASE_URI_DENIED', f'{label} must not change the reference base URI', 422)
                walk(item, depth + 1)
        elif isinstance(value, list):
            for item in value:
                walk(item, depth + 1)
    walk(schema)
    try:
        Draft202012Validator.check_schema(schema)
    except exceptions.SchemaError as exc:
        raise WorkerError('SCHEMA_INVALID', f'{label} is not a valid Draft 2020-12 JSON Schema', 422) from exc


def validate_value(schema: dict, value: object, label: str) -> None:
    check_schema(schema, label)
    try:
        invalid = next(Draft202012Validator(schema).iter_errors(value), None)
    except Exception as exc:
        raise WorkerError('SCHEMA_REFERENCE_INVALID', f'{label} has an unresolved local reference', 422) from exc
    if invalid is not None:
        raise WorkerError('CAPABILITY_SCHEMA_INVALID', f'{label} did not match the registered JSON Schema', 422)


def check_business_form_schema(schema: dict, label: str = 'Business form') -> None:
    if not isinstance(schema, dict):
        raise WorkerError('BUSINESS_FORM_SCHEMA_INVALID', 'Business forms require an object schema', 422)
    check_schema(schema, label)


def validate_business_inputs(schema: dict | bool, value: dict) -> None:
    """Validate published forms with the same bounded, local-only schema engine as Skills.

    Never include submitted values, schema patterns or upstream diagnostics in errors.
    Date and other standard formats are enforced here as well as structural constraints.
    """
    if not isinstance(schema, (dict, bool)) or not isinstance(value, dict):
        raise WorkerError('BUSINESS_INPUT_INVALID', 'Business inputs and schema must be objects', 422)
    if len(json.dumps(value, ensure_ascii=False, default=str)) > 200000:
        raise WorkerError('BUSINESS_INPUT_INVALID', 'Business inputs exceed the size limit', 422)
    check_schema(schema, 'Business form')
    try:
        invalid = next(_BusinessValidator(
            schema, format_checker=Draft202012Validator.FORMAT_CHECKER,
        ).iter_errors(value), None)
    except Exception as exc:
        raise WorkerError('SCHEMA_REFERENCE_INVALID', 'Business form has an unresolved local reference', 422) from exc
    if invalid is not None:
        raise WorkerError('BUSINESS_INPUT_INVALID', 'Business inputs do not match the published form; review required fields and allowed values', 422)
