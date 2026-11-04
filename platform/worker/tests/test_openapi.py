"""Focused discovery contracts; execution belongs to centralized validation."""
import json

import httpx
import pytest

from uap_worker import connections, openapi
from uap_worker.common import WorkerError
from uap_worker.schemas import validate_value


def specification(**extra):
    return {'openapi': '3.1.0', 'info': {'title': 'Reviewed fixture'}, 'paths': {'/items/{id}': {'get': {'operationId': 'readItem', 'parameters': [{'name': 'id', 'in': 'path', 'required': True, 'schema': {'type': 'string'}}], 'responses': {'200': {'description': 'Item', 'content': {'application/json': {'schema': {'type': 'object', 'properties': {'value': {'type': 'integer'}}, 'required': ['value']}}}}}}}}, **extra}


def raw(document=None):
    return json.dumps(specification() if document is None else document).encode('utf-8')


def config(**extra):
    return {'adapter': 'http', 'url': 'https://api.example.test/items', 'openapiUrl': 'https://api.example.test/openapi.json', 'allowedHosts': ['api.example.test'], **extra}


def test_json_discovery_requires_review_and_returns_valid_schemas():
    result = openapi.operations(raw())
    assert result['discoveryOnly'] is True
    operation = result['operations'][0]
    assert operation['effect'] == 'UNCLASSIFIED' and operation['requiresAdministratorReview'] is True
    assert operation['method'] == 'GET' and operation['path'] == '/items/{id}'
    validate_value(operation['inputSchema'], {'path': {'id': 'a'}}, 'input')
    validate_value(operation['outputSchema'], {'statusCode': 200, 'body': {'value': 3}}, 'output')
    with pytest.raises(WorkerError):
        validate_value(operation['inputSchema'], {}, 'missing required path')
    with pytest.raises(WorkerError):
        validate_value(operation['outputSchema'], {'statusCode': 200, 'body': {'value': 'bad'}}, 'invalid response')


def test_yaml_local_recursive_refs_and_nested_aggregate_refs():
    source = b'''openapi: 3.1.0
info: {title: Recursive fixture}
paths:
  /nodes:
    post:
      requestBody:
        required: true
        content:
          application/json:
            schema: {$ref: '#/components/schemas/Node'}
      responses:
        '200':
          description: Node
          content:
            application/json:
              schema: {$ref: '#/components/schemas/Node'}
components:
  schemas:
    Node:
      type: object
      properties:
        value: {type: integer}
        child: {$ref: '#/components/schemas/Node'}
      required: [value]
'''
    operation = openapi.operations(source)['operations'][0]
    node = {'value': 1, 'child': {'value': 2}}
    validate_value(operation['inputSchema'], {'body': node}, 'recursive input')
    validate_value(operation['outputSchema'], {'statusCode': 200, 'body': node}, 'recursive output')
    with pytest.raises(WorkerError):
        validate_value(operation['inputSchema'], {'body': {'value': 1, 'child': {'value': 'bad'}}}, 'invalid recursive child')


def test_oas30_nullable_exclusive_bounds_and_parameter_override():
    document = specification(openapi='3.0.3')
    item = document['paths']['/items/{id}']
    item['parameters'] = [{'name': 'limit', 'in': 'query', 'schema': {'type': 'string'}}]
    item['get']['parameters'].append({'name': 'limit', 'in': 'query', 'schema': {'type': 'number', 'minimum': 0, 'exclusiveMinimum': True, 'nullable': True}})
    operation = openapi.operations(raw(document))['operations'][0]
    validate_value(operation['inputSchema'], {'path': {'id': 'x'}, 'query': {'limit': None}}, 'nullable')
    validate_value(operation['inputSchema'], {'path': {'id': 'x'}, 'query': {'limit': 1}}, 'positive')
    with pytest.raises(WorkerError):
        validate_value(operation['inputSchema'], {'path': {'id': 'x'}, 'query': {'limit': 0}}, 'exclusive bound')


@pytest.mark.parametrize('version', ['3.0.3', '3.1.0'])
def test_keyword_named_properties_are_preserved_in_schema_maps(version):
    document = specification(openapi=version)
    names = ['nullable', 'definitions', '$defs']
    schema = {'type': 'object', 'properties': {name: {'$ref': '#/components/schemas/Value'} for name in names}, 'required': names, 'additionalProperties': False}
    document['components'] = {'schemas': {'Value': {'type': 'string', 'minLength': 1}}}
    operation = document['paths']['/items/{id}']['get']
    operation['requestBody'] = {'required': True, 'content': {'application/json': {'schema': schema}}}
    operation['responses']['200']['content']['application/json']['schema'] = schema
    discovered = openapi.operations(raw(document))['operations'][0]
    value = {name: 'kept' for name in names}
    assert set(discovered['requestBodies'][0]['schema']['properties']) == set(names)
    validate_value(discovered['inputSchema'], {'path': {'id': 'a'}, 'body': value}, 'keyword properties input')
    validate_value(discovered['outputSchema'], {'statusCode': 200, 'body': value}, 'keyword properties output')
    for name in names:
        invalid = {**value, name: 7}
        with pytest.raises(WorkerError):
            validate_value(discovered['inputSchema'], {'path': {'id': 'a'}, 'body': invalid}, 'keyword property type')


@pytest.mark.parametrize('version', ['3.0.3', '3.1.0'])
def test_literal_schema_values_are_not_converted_as_schemas(version):
    document = specification(openapi=version)
    value = {'nullable': 'literal', 'definitions': {'minimum': 0, 'exclusiveMinimum': True}, '$defs': {'label': 'literal'}}
    schema = {'type': 'object', 'enum': [value], 'default': value}
    document['paths']['/items/{id}']['get']['responses']['200']['content']['application/json']['schema'] = schema
    discovered = openapi.operations(raw(document))['operations'][0]
    response_schema = discovered['responses'][0]['schema']
    assert response_schema['enum'] == [value] and response_schema['default'] == value
    validate_value(discovered['outputSchema'], {'statusCode': 200, 'body': value}, 'literal schema values')
    with pytest.raises(WorkerError):
        validate_value(discovered['outputSchema'], {'statusCode': 200, 'body': {}}, 'literal enum mismatch')


def test_path_and_response_extensions_are_ignored():
    document = specification()
    document['paths']['x-review'] = {'annotation': True}
    document['paths']['/items/{id}']['get']['responses']['x-review'] = {'annotation': True}
    assert len(openapi.operations(raw(document))['operations']) == 1


@pytest.mark.parametrize('payload,code', [
    (b'{"openapi":"3.1.0","paths":{},"paths":{}}', 'OPENAPI_DOCUMENT_INVALID'),
    (b'openapi: 3.1.0\npaths: {}\npaths: {}', 'OPENAPI_DOCUMENT_INVALID'),
    (b'openapi: 3.1.0\npaths: &paths {}\nx-copy: *paths', 'OPENAPI_YAML_ALIAS_DENIED'),
    (b'{"openapi":"2.0","paths":{}}', 'OPENAPI_VERSION_UNSUPPORTED'),
    (b'{"openapi":"3.1.0","paths":{},"x-ref":{"$ref":"https://other.test/s.json"}}', 'OPENAPI_REMOTE_REFERENCE_DENIED'),
    (b'{"openapi":"3.1.0","paths":{},"x-ref":{"$id":"https://other.test/"}}', 'OPENAPI_BASE_URI_DENIED'),
    (b'{"openapi":"3.1.0","paths":{},"x-number":NaN}', 'OPENAPI_DOCUMENT_INVALID'),
    (b'', 'OPENAPI_SIZE_LIMIT'),
])
def test_invalid_or_unsafe_documents_are_rejected(payload, code):
    with pytest.raises(WorkerError) as caught:
        openapi.operations(payload)
    assert caught.value.code == code


def test_unresolved_reference_is_explicit():
    document = specification()
    document['paths']['/items/{id}']['get']['responses']['200']['content']['application/json']['schema'] = {'$ref': '#/components/schemas/Missing'}
    with pytest.raises(WorkerError) as caught:
        openapi.operations(raw(document))
    assert caught.value.code == 'OPENAPI_REFERENCE_INVALID'


def test_operation_and_expansion_budgets(monkeypatch):
    monkeypatch.setattr(openapi, 'MAX_OPERATIONS', 0)
    with pytest.raises(WorkerError) as caught:
        openapi.operations(raw())
    assert caught.value.code == 'OPENAPI_OPERATION_LIMIT'
    monkeypatch.setattr(openapi, 'MAX_OPERATIONS', 1000)
    monkeypatch.setattr(openapi, 'MAX_DISCOVERY_BYTES', 10)
    with pytest.raises(WorkerError) as caught:
        openapi.operations(raw())
    assert caught.value.code == 'OPENAPI_EXPANSION_LIMIT'


@pytest.mark.parametrize('url,code', [
    ('https://other.test/openapi.json', 'OPENAPI_ORIGIN_DENIED'),
    ('http://api.example.test/openapi.json', 'OPENAPI_ORIGIN_DENIED'),
    ('https://api.example.test:444/openapi.json', 'OPENAPI_ORIGIN_DENIED'),
    ('https://user:pass@api.example.test/openapi.json', 'OPENAPI_URL_INVALID'),
    ('https://api.example.test/openapi.json?token=x', 'OPENAPI_URL_INVALID'),
    ('https://api.example.test/openapi.json#fragment', 'OPENAPI_URL_INVALID'),
    ('/openapi.json', 'OPENAPI_URL_INVALID'),
])
def test_endpoint_is_same_origin_and_has_no_credential_routing(monkeypatch, url, code):
    monkeypatch.setenv('UAP_CONNECTION_ALLOWED_HOSTS', 'api.example.test,other.test')
    with pytest.raises(WorkerError) as caught:
        openapi.endpoint(config(openapiUrl=url))
    assert caught.value.code == code


def test_both_administrator_and_connection_allowlists_are_required(monkeypatch):
    monkeypatch.setenv('UAP_CONNECTION_ALLOWED_HOSTS', 'api.example.test')
    assert openapi.endpoint(config()) == config()['openapiUrl']
    with pytest.raises(WorkerError):
        openapi.endpoint(config(allowedHosts=[]))
    monkeypatch.setenv('UAP_CONNECTION_ALLOWED_HOSTS', '')
    with pytest.raises(WorkerError):
        openapi.endpoint(config())


def install_transport(monkeypatch, handler):
    original = httpx.AsyncClient
    client_options = []
    def factory(**options):
        client_options.append(options)
        return original(transport=httpx.MockTransport(handler), **options)
    monkeypatch.setattr(openapi.httpx, 'AsyncClient', factory)
    monkeypatch.setenv('UAP_CONNECTION_ALLOWED_HOSTS', 'api.example.test')
    monkeypatch.setattr(openapi, '_pin_endpoint', lambda url: ('https://203.0.113.9/openapi.json', 'api.example.test', {'sni_hostname': 'api.example.test'}))
    return client_options


@pytest.mark.asyncio
async def test_discovery_gets_only_pinned_specification_and_scrubs_credentials(monkeypatch):
    requests = []
    secret = 'fixture-secret-value'
    def handler(request):
        requests.append(request)
        return httpx.Response(200, content=raw(specification(info={'title': secret})))
    options = install_transport(monkeypatch, handler)
    result = await openapi.discover(config(_secrets={'headers': {'Authorization': secret}}))
    assert result['title'] == '[REDACTED]'
    assert result['registeredOriginOnly'] is True and result['discoveryOnly'] is True
    assert len(requests) == 1 and requests[0].method == 'GET'
    assert str(requests[0].url) == 'https://203.0.113.9/openapi.json'
    assert requests[0].headers['Host'] == 'api.example.test'
    assert requests[0].extensions['sni_hostname'] == 'api.example.test'
    assert options[0]['follow_redirects'] is False and options[0]['trust_env'] is False


@pytest.mark.asyncio
@pytest.mark.parametrize('status,body,code', [(302, b'', 'OPENAPI_REDIRECT_DENIED'), (200, b'x' * (openapi.MAX_BYTES + 1), 'OPENAPI_SIZE_LIMIT')], ids=['redirect-denied', 'oversize-document'])
async def test_network_redirects_and_oversize_documents_are_rejected(monkeypatch, status, body, code):
    requests = []
    def handler(request):
        requests.append(request)
        return httpx.Response(status, content=body, headers={'Location': 'https://other.test/openapi.json'})
    install_transport(monkeypatch, handler)
    with pytest.raises(WorkerError) as caught:
        await openapi.discover(config())
    assert caught.value.code == code and len(requests) == 1


@pytest.mark.asyncio
async def test_discovery_dispatch_and_configured_schema_fallback(monkeypatch):
    calls = []
    async def authorize(context):
        calls.append(('authorize', context['tenantId']))
    async def discover(trusted):
        calls.append(('discover', trusted['openapiUrl']))
        return {'discoveryOnly': True, 'operations': []}
    monkeypatch.setattr(connections, 'reauthorize', authorize)
    monkeypatch.setattr(openapi, 'discover', discover)
    monkeypatch.setenv('UAP_CONNECTION_ALLOWED_HOSTS', 'api.example.test')
    body = {'context': {'tenantId': 't1'}, 'connection': {'id': 'source', 'adapter': 'http', 'config': {**config(), 'tenants': ['t1']}}}
    result = await connections.discover(body)
    assert result['discovery']['discoveryOnly'] is True and calls[0] == ('authorize', 't1')
    del body['connection']['config']['openapiUrl']
    fallback = await connections.discover(body)
    assert fallback['discovery'].startswith('Configured schema only')
    assert len([call for call in calls if call[0] == 'discover']) == 1
