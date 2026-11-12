#!/usr/bin/env python3
"""Validate a JSON Schema and optional positive/negative JSON fixtures, without fetching refs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True


def load(path):
    def unique(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError('Duplicate JSON key: ' + key)
            obj[key] = value
        return obj
    return json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=unique)


def no_external_refs(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {'$ref', '$dynamicRef', '$recursiveRef'} and (not isinstance(item, str) or not item.startswith('#')):
                raise ValueError('Bundle references into local $defs; external fetching is disabled: ' + str(item))
            no_external_refs(item)
    elif isinstance(value, list):
        for item in value:
            no_external_refs(item)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('schema', type=Path)
    parser.add_argument('--valid', action='append', default=[], type=Path, help='A payload expected to conform; repeatable')
    parser.add_argument('--invalid', action='append', default=[], type=Path, help='A payload expected to be rejected; repeatable')
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    try:
        import jsonschema
        from referencing import Registry
        from referencing.exceptions import NoSuchResource
    except ImportError:
        print('INPUT_ERROR: jsonschema/referencing missing; install jsonschema in the task environment.', file=sys.stderr)
        return 2
    try:
        schema = load(args.schema)
        if not isinstance(schema, dict) or not isinstance(schema.get('$schema'), str):
            raise ValueError('A standalone schema object with an explicit supported $schema dialect is required')
        cls = jsonschema.validators.validator_for(schema, default=None)
        if cls is None:
            raise ValueError('Unsupported $schema dialect: ' + schema['$schema'])
        cls.check_schema(schema)
        no_external_refs(schema)

        def reject(uri):
            raise NoSuchResource(ref=uri)

        validator = cls(schema, registry=Registry(retrieve=reject), format_checker=cls.FORMAT_CHECKER)
        cases = []
        for expected, paths in [(True, args.valid), (False, args.invalid)]:
            for path in paths:
                errors = list(validator.iter_errors(load(path)))
                actual = not errors
                cases.append({'path': str(path), 'expected_valid': expected, 'actual_valid': actual, 'passed': actual == expected,
                              'errors': [{'instance_path': '/' + '/'.join(map(str, e.absolute_path)), 'message': e.message} for e in errors]})
        result = {'result': 'PASS' if all(c['passed'] for c in cases) else 'FAIL',
                  'scope': 'json_schema_and_fixtures' if cases else 'json_schema_structure_only',
                  'schema': str(args.schema), 'dialect': schema['$schema'], 'fixtures': cases,
                  'network_used': False, 'limitations': 'Does not validate a whole OpenAPI document, authorization enforcement, live API behavior or untested inputs. Formats depend on available jsonschema format checkers.'}
        if args.report:
            protected = {p.resolve() for p in [args.schema, *args.valid, *args.invalid]}
            if args.report.resolve() in protected:
                raise ValueError('Report must not overwrite an input')
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result['result'] == 'PASS' else 1
    except Exception as exc:
        print(json.dumps({'result': 'INPUT_ERROR', 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
