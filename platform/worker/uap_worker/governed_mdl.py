"""Wren MDL for governed queries, built from the domain package's object model and the administrator's connection
declaration (refactor phase 4, slice 4, item 5). No WrenAI import: this module only builds and checks data.

Meaning comes from the package (object types, labels, first-class relationships); exposure comes from the
administrator (which object types map to which tables and columns, and the tenant column). A package author can
therefore not expose a table the administrator did not register. Every model carries the platform's tenant rule;
nothing in the package or the request can remove or change it.
"""
from __future__ import annotations

import base64
import json
import re

from .common import WorkerError, digest

IDENT = re.compile(r'[a-z_][a-z0-9_]{0,62}')
TYPES = {'string': 'varchar', 'number': 'decimal', 'integer': 'integer', 'boolean': 'boolean', 'date': 'date'}
TENANT_PROPERTY = 'session_tenant'
TENANT_VALUE = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:@-]{0,179}')


def _ident(value, what):
    if not isinstance(value, str) or not IDENT.fullmatch(value):
        raise WorkerError('GOVERNED_QUERY_CONFIG_INVALID', f'{what} must be a lower-case SQL identifier', 422)
    return value


def validate_config(config: dict) -> dict:
    """The connection's `governedQuery` block: {tenantColumn, schema?, tables: {ObjectTypeId: {table, primaryKey, columns?}}}."""
    if not isinstance(config, dict) or set(config) - {'tenantColumn', 'schema', 'tables'}:
        raise WorkerError('GOVERNED_QUERY_CONFIG_INVALID', 'governedQuery supports tenantColumn, schema and tables only', 422)
    tables = config.get('tables')
    if not isinstance(tables, dict) or not tables or len(tables) > 200:
        raise WorkerError('GOVERNED_QUERY_CONFIG_INVALID', 'governedQuery.tables must name at least one object type', 422)
    out = {'tenantColumn': _ident(config.get('tenantColumn'), 'tenantColumn'), 'schema': _ident(config.get('schema', 'public'), 'schema'), 'tables': {}}
    seen = set()
    for type_id, spec in tables.items():
        if not isinstance(spec, dict) or set(spec) - {'table', 'primaryKey', 'columns'}:
            raise WorkerError('GOVERNED_QUERY_CONFIG_INVALID', 'Each table entry supports table, primaryKey and columns', 422)
        table = _ident(spec.get('table'), 'table')
        if table in seen:
            raise WorkerError('GOVERNED_QUERY_CONFIG_INVALID', 'A table can back only one object type', 422)
        seen.add(table)
        columns = spec.get('columns', {})
        if not isinstance(columns, dict):
            raise WorkerError('GOVERNED_QUERY_CONFIG_INVALID', 'columns maps field names to column names', 422)
        out['tables'][type_id] = {'table': table, 'primaryKey': _ident(spec.get('primaryKey'), 'primaryKey'),
                                  'columns': {str(k): _ident(v, 'column') for k, v in columns.items()}}
    return out


def tenant_literal(tenant) -> str:
    """The tenant is supplied by the platform, never by the agent, as a quoted SQL literal with no quotes inside."""
    if not isinstance(tenant, str) or not TENANT_VALUE.fullmatch(tenant):
        raise WorkerError('GOVERNED_QUERY_TENANT_INVALID', 'The run tenant cannot be used as a governed-query scope', 403)
    return "'" + tenant + "'"


def relationships(object_model: dict) -> list[dict]:
    """Declared first-class relationships plus a default many-to-one one for every other reference field (as in item 1)."""
    declared = [r for r in object_model.get('relationships') or [] if isinstance(r, dict)]
    covered = {(r.get('source'), r.get('sourceField')) for r in declared}
    out = [{'source': r['source'], 'target': r['target'], 'sourceField': r['sourceField'], 'cardinality': r.get('cardinality', 'many'), 'id': r['id']}
           for r in declared if {'id', 'source', 'target', 'sourceField'} <= set(r)]
    for t in object_model.get('objectTypes') or []:
        for f in t.get('fields') or []:
            if f.get('refType') and (t.get('id'), f.get('name')) not in covered:
                out.append({'source': t['id'], 'target': f['refType'], 'sourceField': f['name'], 'cardinality': 'many', 'id': f.get('propertyId') or f['name']})
    return out


def build(object_model: dict, governed: dict, data_source: str = 'postgres') -> dict:
    config = validate_config(governed)
    types = {t.get('id'): t for t in object_model.get('objectTypes') or [] if isinstance(t, dict)}
    tenant_column = config['tenantColumn']
    models, column_of = [], {}
    for type_id, spec in config['tables'].items():
        t = types.get(type_id)
        if t is None:
            raise WorkerError('GOVERNED_QUERY_CONFIG_INVALID', f'governedQuery names an object type the package does not declare: {type_id}', 422)
        mapping = {f['name']: spec['columns'].get(f['name'], f['name']) for f in t.get('fields') or []}
        for column in mapping.values():
            _ident(column, 'column')
        column_of[type_id] = mapping
        columns = [{'name': tenant_column, 'type': 'varchar'}] if tenant_column not in mapping.values() else []
        for f in t.get('fields') or []:
            column = {'name': mapping[f['name']], 'type': TYPES.get(f.get('type', 'string'), 'varchar')}
            if f.get('label'):
                column['properties'] = {'description': f['label']}
            columns.append(column)
        if spec['primaryKey'] not in {c['name'] for c in columns}:
            raise WorkerError('GOVERNED_QUERY_CONFIG_INVALID', f'primaryKey of {type_id} must be one of its columns', 422)
        models.append({'name': spec['table'], 'tableReference': {'schema': config['schema'], 'table': spec['table']}, 'columns': columns,
                       'primaryKey': spec['primaryKey'], 'properties': {'description': t.get('name') or type_id},
                       # Platform tenant rule on every model; the value comes only from the run context.
                       'rowLevelAccessControls': [{'name': 'platform_tenant', 'requiredProperties': [{'name': TENANT_PROPERTY, 'required': True}],
                                                   'condition': f'{tenant_column} = @{TENANT_PROPERTY}'}]})
    rels = []
    for r in relationships(object_model):
        source, target = config['tables'].get(r['source']), config['tables'].get(r['target'])
        if not source or not target:
            continue  # an end the administrator did not expose stays unreachable
        a, b = source['table'], target['table']
        rels.append({'name': f"{a}_{r['id']}", 'models': [a, b], 'joinType': 'ONE_TO_ONE' if r['cardinality'] == 'one' else 'MANY_TO_ONE',
                     'condition': f"{a}.{column_of[r['source']][r['sourceField']]} = {b}.{target['primaryKey']} AND {a}.{tenant_column} = {b}.{tenant_column}"})
    return {'catalog': 'uap', 'schema': config['schema'], 'dataSource': data_source, 'models': models, 'relationships': rels}


def encode(manifest: dict) -> str:
    return base64.b64encode(json.dumps(manifest, sort_keys=True).encode()).decode()


def manifest_digest(manifest: dict) -> str:
    return digest(manifest)
