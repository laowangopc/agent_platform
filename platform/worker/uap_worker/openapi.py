"""Bounded OpenAPI discovery for reviewed HTTP connections; never registers or calls operations."""
from __future__ import annotations

import asyncio
import json
import os
from urllib.parse import unquote, urlsplit

import httpx
import yaml
from yaml.events import AliasEvent

from .common import WorkerError, digest, scrub_values
from .mcp import _pin_endpoint

MAX_BYTES, MAX_DEPTH, MAX_NODES, MAX_OPERATIONS = 2_000_000, 64, 100000, 1000
MAX_DISCOVERY_BYTES = 8_000_000
METHODS = {'get', 'put', 'post', 'delete', 'options', 'head', 'patch', 'trace'}
SCHEMA_MAPS = {'properties', 'patternProperties', 'dependentSchemas', '$defs', 'definitions'}
SCHEMA_LISTS = {'allOf', 'anyOf', 'oneOf', 'prefixItems'}
SCHEMA_VALUES = {'additionalProperties', 'unevaluatedProperties', 'propertyNames', 'items', 'contains', 'additionalItems', 'unevaluatedItems', 'not', 'if', 'then', 'else', 'contentSchema'}


def error(code, message, status=422):
    return WorkerError('OPENAPI_' + code, message, status)


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if not isinstance(key, str) or key in result:
            raise error('DOCUMENT_INVALID', 'OpenAPI keys must be unique strings')
        result[key] = value
    return result


class _Loader(yaml.SafeLoader):
    pass


_Loader.yaml_implicit_resolvers = {key: [(tag, expression) for tag, expression in values if tag != 'tag:yaml.org,2002:timestamp'] for key, values in yaml.SafeLoader.yaml_implicit_resolvers.items()}


def _mapping(loader, node):
    return _pairs((loader.construct_object(key, deep=True), loader.construct_object(value, deep=True)) for key, value in node.value)


_Loader.add_constructor('tag:yaml.org,2002:map', _mapping)


def _document(raw: bytes) -> dict:
    if not raw or len(raw) > MAX_BYTES:
        raise error('SIZE_LIMIT', 'OpenAPI specification must contain 1 byte to 2 MB', 413)
    try:
        source = raw.decode('utf-8-sig')
        if source.lstrip().startswith(('{', '[')):
            document = json.loads(source, object_pairs_hook=_pairs, parse_constant=lambda _: (_ for _ in ()).throw(error('DOCUMENT_INVALID', 'Non-finite JSON values are unsupported')))
        else:
            depth, count = 0, 0
            for event in yaml.parse(source, Loader=_Loader):
                count += 1
                if isinstance(event, AliasEvent) or getattr(event, 'anchor', None):
                    raise error('YAML_ALIAS_DENIED', 'OpenAPI YAML anchors and aliases are unsupported')
                if isinstance(event, (yaml.events.MappingStartEvent, yaml.events.SequenceStartEvent)):
                    depth += 1
                if isinstance(event, (yaml.events.MappingEndEvent, yaml.events.SequenceEndEvent)):
                    depth -= 1
                if depth > MAX_DEPTH or count > MAX_NODES:
                    raise error('COMPLEXITY_LIMIT', 'OpenAPI document exceeds its parsing budget', 413)
            document = yaml.load(source, Loader=_Loader)
    except WorkerError:
        raise
    except (UnicodeError, ValueError, TypeError, RecursionError, yaml.YAMLError) as exc:
        raise error('DOCUMENT_INVALID', 'OpenAPI specification must be bounded UTF-8 JSON or YAML') from exc
    count = 0
    def walk(value, depth=0):
        nonlocal count
        count += 1
        if depth > MAX_DEPTH or count > MAX_NODES:
            raise error('COMPLEXITY_LIMIT', 'OpenAPI document exceeds its object budget', 413)
        if isinstance(value, dict):
            for key, item in value.items():
                if not isinstance(key, str):
                    raise error('DOCUMENT_INVALID', 'OpenAPI keys must be strings')
                if key in {'$ref', '$dynamicRef', '$recursiveRef'} and (not isinstance(item, str) or not (item == '#' or item.startswith('#/'))):
                    raise error('REMOTE_REFERENCE_DENIED', 'OpenAPI references must be local JSON Pointer fragments')
                if key == '$id' and item:
                    raise error('BASE_URI_DENIED', 'OpenAPI schemas cannot change the reference base URI')
                walk(item, depth + 1)
        elif isinstance(value, list):
            for item in value:
                walk(item, depth + 1)
        elif value is not None and not isinstance(value, (str, bool, int, float)):
            raise error('DOCUMENT_INVALID', 'OpenAPI contains unsupported scalar values')
    walk(document)
    if not isinstance(document, dict) or not isinstance(document.get('openapi'), str) or not document['openapi'].startswith(('3.0.', '3.1.')) or not isinstance(document.get('paths'), dict):
        raise error('VERSION_UNSUPPORTED', 'Only OpenAPI 3.0 and 3.1 documents with paths are supported')
    if not isinstance(document.get('info', {}), dict):
        raise error('DOCUMENT_INVALID', 'OpenAPI info must be an object')
    try:
        digest(document)
    except (TypeError, ValueError, RecursionError) as exc:
        raise error('DOCUMENT_INVALID', 'OpenAPI values are not finite JSON data') from exc
    return document


def _pointer(document, reference):
    value = document
    try:
        for token in unquote(reference[2:]).split('/') if reference != '#' else []:
            token = token.replace('~1', '/').replace('~0', '~')
            value = value[int(token)] if isinstance(value, list) else value[token]
    except (KeyError, IndexError, ValueError, TypeError) as exc:
        raise error('REFERENCE_INVALID', 'OpenAPI contains an unresolved local reference') from exc
    return value


def _resolve(document, value):
    seen = set()
    while isinstance(value, dict) and '$ref' in value:
        reference = value['$ref']
        if reference in seen or len(seen) >= MAX_DEPTH:
            raise error('REFERENCE_CYCLE', 'OpenAPI structural reference is recursive')
        seen.add(reference)
        value = _pointer(document, reference)
    if not isinstance(value, dict):
        raise error('DOCUMENT_INVALID', 'OpenAPI structural definitions must be objects')
    return value


def _schema(document, schema):
    """Extract a self-contained review schema, retaining local recursive references in $defs."""
    definitions, pending = {}, []
    def convert(value, depth=0):
        if depth > MAX_DEPTH:
            raise error('COMPLEXITY_LIMIT', 'OpenAPI schema exceeds its expansion depth')
        if not isinstance(value, dict):
            return value
        result = {}
        for key, item in value.items():
            if key in {'$ref', '$dynamicRef', '$recursiveRef'}:
                name = 'ref_' + digest(item)[:24]
                if name not in definitions:
                    if len(definitions) >= 1000:
                        raise error('COMPLEXITY_LIMIT', 'OpenAPI schema has too many local references')
                    definitions[name] = {}
                    pending.append((name, item))
                result['$ref'] = '#/$defs/' + name
            elif key in {'$defs', 'definitions'}:
                # Referenced definitions are copied lazily into this result's $defs.
                continue
            elif key == 'nullable' and document['openapi'].startswith('3.0.'):
                continue
            elif key in SCHEMA_MAPS and isinstance(item, dict):
                # These keys name user properties, not schema keywords.
                result[key] = {name: convert(child, depth + 1) for name, child in item.items()}
            elif key in SCHEMA_LISTS and isinstance(item, list):
                result[key] = [convert(child, depth + 1) for child in item]
            elif key in SCHEMA_VALUES:
                result[key] = ([convert(child, depth + 1) for child in item]
                               if isinstance(item, list) else convert(item, depth + 1))
            elif key == 'dependencies' and isinstance(item, dict):
                result[key] = {name: child if isinstance(child, list) else convert(child, depth + 1) for name, child in item.items()}
            else:
                # Annotations and literal instances (enum/default/const/examples)
                # must retain their data, including keyword-like property names.
                result[key] = item
        if document['openapi'].startswith('3.0.'):
            for lower, exclusive in (('minimum', 'exclusiveMinimum'), ('maximum', 'exclusiveMaximum')):
                if isinstance(result.get(exclusive), bool):
                    enabled = result.pop(exclusive)
                    if enabled and lower in result:
                        result[exclusive] = result.pop(lower)
            if value.get('nullable') is True:
                result = {'anyOf': [result, {'type': 'null'}]}
        return result
    if not isinstance(schema, (dict, bool)):
        raise error('SCHEMA_INVALID', 'OpenAPI schemas must be objects or booleans')
    result = convert(schema)
    for name, reference in pending:
        target = _pointer(document, reference)
        if not isinstance(target, (dict, bool)):
            raise error('SCHEMA_INVALID', 'OpenAPI schema reference targets a non-schema value')
        definitions[name] = convert(target)
    if definitions:
        result = {**result, '$defs': definitions} if isinstance(result, dict) else {'allOf': [result], '$defs': definitions}
    # These are review contracts, not executable grants; structural schema errors remain explicit.
    from .schemas import check_schema
    check_schema(result, 'Discovered OpenAPI schema')
    return result


def _content(document, value):
    if not isinstance(value, dict) or len(value) > 32:
        raise error('CONTENT_INVALID', 'OpenAPI content must be a bounded media-type map')
    items = []
    for media, entry in sorted(value.items()):
        if not isinstance(entry, dict):
            raise error('CONTENT_INVALID', 'OpenAPI media definitions must be objects')
        items.append({'contentType': media, 'schema': _schema(document, entry.get('schema', {}))})
    return items


def operations(raw: bytes) -> dict:
    document = _document(raw)
    result, identifiers, result_size = [], set(), 0
    for path, raw_item in sorted(document['paths'].items()):
        if path.startswith('x-'):
            continue
        if not isinstance(path, str) or not path.startswith('/'):
            raise error('PATH_INVALID', 'OpenAPI paths must begin with a slash')
        item = _resolve(document, raw_item)
        for method in sorted(METHODS.intersection(item)):
            operation = _resolve(document, item[method])
            identifier = operation.get('operationId') or method + ':' + path
            if not isinstance(identifier, str) or len(identifier) > 1000 or identifier in identifiers:
                raise error('OPERATION_ID_INVALID', 'OpenAPI operation identifiers must be unique bounded strings')
            identifiers.add(identifier)
            if len(identifiers) > MAX_OPERATIONS:
                raise error('OPERATION_LIMIT', 'OpenAPI exceeds 1000 operations', 413)
            parameters = {}
            for owner in (item, operation):
                entries = owner.get('parameters', [])
                if not isinstance(entries, list) or len(entries) > 256:
                    raise error('PARAMETERS_INVALID', 'OpenAPI parameters must be a bounded list')
                for raw_parameter in entries:
                    parameter = _resolve(document, raw_parameter)
                    name, location = parameter.get('name'), parameter.get('in')
                    if not isinstance(name, str) or not name or location not in {'path', 'query', 'header', 'cookie'}:
                        raise error('PARAMETERS_INVALID', 'OpenAPI parameters require a name and supported location')
                    parameters[(location, name)] = parameter
            properties, required, metadata = {}, [], []
            for (location, name), parameter in parameters.items():
                group = properties.setdefault(location, {'type': 'object', 'properties': {}, 'required': [], 'additionalProperties': False})
                if 'schema' in parameter:
                    schema = _schema(document, parameter['schema'])
                else:
                    contents = _content(document, parameter.get('content', {}))
                    if len(contents) != 1:
                        raise error('PARAMETERS_INVALID', 'OpenAPI parameter requires one schema or content media type')
                    schema = contents[0]['schema']
                # Nesting a self-contained schema changes local-reference scope; relocate its fragments.
                group['properties'][name] = schema
                if parameter.get('required') is True or location == 'path':
                    group['required'].append(name)
                    if location not in required:
                        required.append(location)
                metadata.append({key: parameter[key] for key in ('name', 'in', 'required', 'style', 'explode', 'allowReserved', 'description') if key in parameter})
            request_bodies = []
            if 'requestBody' in operation:
                request = _resolve(document, operation['requestBody'])
                request_bodies = _content(document, request.get('content', {}))
                properties['body'] = {'anyOf': [entry['schema'] for entry in request_bodies]} if request_bodies else {}
                if request.get('required') is True:
                    required.append('body')
            responses = operation.get('responses', {})
            if not isinstance(responses, dict) or not responses or len(responses) > 100:
                raise error('RESPONSES_INVALID', 'OpenAPI operation requires a bounded response map')
            response_schemas = []
            for status, raw_response in sorted(responses.items()):
                if status.startswith('x-'):
                    continue
                response = _resolve(document, raw_response)
                content = _content(document, response.get('content', {}))
                response_schemas.extend({'statusCode': status, **entry} for entry in content)
                if not content:
                    response_schemas.append({'statusCode': status, 'contentType': None, 'schema': {'type': 'null'}})
            if not response_schemas:
                raise error('RESPONSES_INVALID', 'OpenAPI operation requires at least one response')
            input_schema = {'type': 'object', 'properties': properties, 'required': required, 'additionalProperties': False}
            result.append({'operationId': identifier, 'method': method.upper(), 'path': path, 'summary': str(operation.get('summary', ''))[:4000], 'effect': 'UNCLASSIFIED', 'requiresAdministratorReview': True, 'parameters': metadata, 'inputSchema': _relocate_nested(input_schema), 'requestBodies': request_bodies, 'responses': response_schemas, 'outputSchema': _relocate_nested({'type': 'object', 'required': ['statusCode', 'body'], 'properties': {'statusCode': {'type': 'integer', 'minimum': 100, 'maximum': 599}, 'body': {'anyOf': [entry['schema'] for entry in response_schemas]}}, 'additionalProperties': False})})
            result_size += len(json.dumps(result[-1], ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8'))
            if result_size > MAX_DISCOVERY_BYTES:
                raise error('EXPANSION_LIMIT', 'Discovered OpenAPI operations exceed the 8 MB output budget', 413)
    return {'openapiVersion': document['openapi'], 'title': str(document.get('info', {}).get('title', ''))[:4000], 'sourceDigest': digest(raw), 'schemaDigest': digest(result), 'operations': result, 'discoveryOnly': True, 'limitations': ['Operations and schemas are for administrator review; no capability, effect or permission was registered.', 'Document servers, callbacks, webhooks and security schemes do not change the registered connection or grant credentials.', 'Inputs are grouped by location; media serialization and response status selection require a reviewed adapter.']}


def _relocate_nested(schema):
    """Local refs in a nested extracted schema still point to that subtree's $defs."""
    def walk(value, path='', base=''):
        if isinstance(value, dict):
            if '$defs' in value:
                base = path
            result = {}
            for key, item in value.items():
                location = path + '/' + key.replace('~', '~0').replace('/', '~1')
                if key == '$ref' and isinstance(item, str) and item.startswith('#/'):
                    result[key] = '#' + base + item[1:]
                elif key in SCHEMA_MAPS and isinstance(item, dict):
                    result[key] = {name: walk(child, location + '/' + name.replace('~', '~0').replace('/', '~1'), base) for name, child in item.items()}
                elif key in SCHEMA_LISTS and isinstance(item, list):
                    result[key] = [walk(child, location + '/' + str(index), base) for index, child in enumerate(item)]
                elif key in SCHEMA_VALUES:
                    result[key] = ([walk(child, location + '/' + str(index), base) for index, child in enumerate(item)]
                                   if isinstance(item, list) else walk(item, location, base))
                elif key == 'dependencies' and isinstance(item, dict):
                    result[key] = {name: child if isinstance(child, list) else walk(child, location + '/' + name.replace('~', '~0').replace('/', '~1'), base) for name, child in item.items()}
                else:
                    result[key] = item
            return result
        return value
    return walk(schema)


def endpoint(config):
    try:
        base, spec = urlsplit(config.get('url', '')), urlsplit(config.get('openapiUrl', ''))
        if any(p.scheme not in {'http', 'https'} or not p.hostname or p.username or p.password or p.fragment or p.query for p in (base, spec)):
            raise ValueError()
        def origin(value):
            return value.scheme, value.hostname.lower(), value.port or (443 if value.scheme == 'https' else 80)
        if origin(base) != origin(spec):
            raise error('ORIGIN_DENIED', 'OpenAPI URL must share the registered HTTP connection origin', 403)
        server = {v.strip().lower() for v in os.getenv('UAP_CONNECTION_ALLOWED_HOSTS', os.getenv('UAP_MCP_ALLOWED_HOSTS', '')).split(',') if v.strip()}
        allowed = config.get('allowedHosts', [])
        if not isinstance(allowed, list) or any(not isinstance(v, str) for v in allowed) or spec.hostname.lower() not in server or spec.hostname.lower() not in {v.lower() for v in allowed}:
            raise error('HOST_DENIED', 'OpenAPI host requires administrator and connection allowlists', 403)
        return config['openapiUrl']
    except (ValueError, TypeError, AttributeError) as exc:
        raise error('URL_INVALID', 'OpenAPI URL must be absolute HTTP(S) without credentials, query or fragment') from exc


async def discover(config):
    url = endpoint(config)
    try:
        pinned, host, extensions = _pin_endpoint(url)
    except WorkerError:
        raise
    except (OSError, IndexError, ValueError) as exc:
        raise error('DNS_FAILED', 'OpenAPI host could not be safely pinned', 502) from exc
    headers, secrets = {'Host': host, 'Accept': 'application/json, application/yaml, text/yaml'}, []
    values = dict(config.get('_secrets', {}).get('headers', {}))
    for name, environment in config.get('secretHeaders', {}).items():
        value = os.getenv(environment, '')
        if not value:
            raise error('CREDENTIAL_MISSING', 'OpenAPI credential environment is not configured', 503)
        values[name] = value
    for name, value in values.items():
        if str(name).lower() in {'host', 'connection', 'content-length', 'transfer-encoding', 'proxy-authorization', 'accept-encoding'}:
            raise error('HEADERS_INVALID', 'OpenAPI transport headers cannot be overridden')
        headers[str(name)] = str(value)
        secrets.append(str(value))
    try:
        async with asyncio.timeout(30):
            async with httpx.AsyncClient(timeout=httpx.Timeout(15), follow_redirects=False, trust_env=False) as client:
                async with client.stream('GET', pinned, headers=headers, extensions=extensions) as response:
                    if response.is_redirect:
                        raise error('REDIRECT_DENIED', 'OpenAPI redirects are prohibited', 403)
                    response.raise_for_status()
                    chunks, size = [], 0
                    async for chunk in response.aiter_bytes():
                        size += len(chunk)
                        if size > MAX_BYTES:
                            raise error('SIZE_LIMIT', 'OpenAPI specification exceeds 2 MB', 413)
                        chunks.append(chunk)
        result = operations(b''.join(chunks))
        return scrub_values({**result, 'specificationUrl': url, 'registeredOriginOnly': True}, secrets)
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise error('TIMEOUT', 'OpenAPI discovery exceeded its request budget', 504) from exc
    except httpx.HTTPError as exc:
        raise error('UNAVAILABLE', 'OpenAPI specification request failed', 502) from exc
