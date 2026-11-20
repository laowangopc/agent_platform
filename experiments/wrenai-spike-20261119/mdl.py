"""Derive a Wren MDL manifest from a UAP domain package's object types (TEST_ONLY spike, not platform code)."""
import base64
import json

TYPES = {'string': 'varchar', 'number': 'decimal', 'integer': 'integer', 'boolean': 'boolean', 'date': 'date'}


def mdl_from_package(package, schema='public', tenant_property='session_tenant'):
    models, relationships = [], []
    tables = {t['id']: t for t in package['objectTypes']}
    for object_type in package['objectTypes']:
        columns = [{'name': f['name'], 'type': TYPES.get(f.get('type', 'string'), 'varchar'),
                    **({'properties': {'description': f['label']}} if f.get('label') else {})} for f in object_type['fields']]
        model = {'name': object_type['table'], 'tableReference': {'schema': schema, 'table': object_type['table']},
                 'columns': columns, 'properties': {'description': object_type.get('label', '')}}
        if object_type.get('primaryKey'):
            model['primaryKey'] = object_type['primaryKey']
        # Tenant isolation is a platform rule, applied to every model; the value comes from the platform, never the agent.
        model['rowLevelAccessControls'] = [{'name': 'platform_tenant', 'requiredProperties': [{'name': tenant_property, 'required': True}],
                                            'condition': 'tenant_id = @' + tenant_property}]
        models.append(model)
        for f in object_type['fields']:
            if f.get('refType'):
                target = tables[f['refType']]
                relationships.append({'name': object_type['table'] + '_' + target['table'], 'models': [object_type['table'], target['table']],
                                      'joinType': 'MANY_TO_ONE',
                                      'condition': '%s.%s = %s.%s AND %s.tenant_id = %s.tenant_id' % (object_type['table'], f['name'], target['table'], f['name'],
                                                                                                       object_type['table'], target['table'])})
    return {'catalog': 'uap', 'schema': schema, 'dataSource': 'postgres', 'models': models, 'relationships': relationships}


def encode(manifest):
    return base64.b64encode(json.dumps(manifest).encode()).decode()
