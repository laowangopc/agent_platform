"""Trusted Core-to-Worker connection execution; never accepts connector specs from a model."""
from __future__ import annotations

import os
from copy import deepcopy
from urllib.parse import urlsplit

from .authorization import reauthorize
from .capabilities import call, _file
from .common import WorkerError, private_execution, digest
from .mcp import interact


def specification(connection: dict, operation: str, context: dict) -> dict:
    if operation not in {'read', 'write'}:
        raise WorkerError('CONNECTION_OPERATION_INVALID', 'Connection operation must be read or write', 422)
    config = deepcopy(connection.get('config', {}))
    adapter = connection.get('adapter')
    if adapter not in {'csv', 'sqlite', 'postgresql', 'mysql', 'http', 'mcp'}:
        raise WorkerError('CONNECTION_ADAPTER_INVALID', 'Unsupported connection adapter', 422)
    if not connection.get('id'):
        raise WorkerError('CONNECTION_ID_REQUIRED', 'A persistent Core connection ID is required', 422)
    if config.get('effect', operation) != operation:
        raise WorkerError('CONNECTION_EFFECT_DENIED', 'Requested operation conflicts with the registered effect', 403)
    config.update(id=connection['id'], adapter=adapter, effect=operation, _secrets=connection.get('secrets', {}))
    if not config.get('tenants') or context.get('tenantId') not in config['tenants']:
        raise WorkerError('CONNECTION_SCOPE_REQUIRED', 'Core connection must carry its explicit tenant grant', 403)
    if config.get('subjects') and context.get('subject') not in config['subjects']:
        raise WorkerError('CONNECTION_SCOPE_DENIED', 'Connection is not granted to this subject', 403)
    if adapter in {'http', 'mcp'}:
        host = urlsplit(config.get('url', '')).hostname
        server_hosts = {x.strip().lower() for x in os.getenv('UAP_CONNECTION_ALLOWED_HOSTS', os.getenv('UAP_MCP_ALLOWED_HOSTS', '')).split(',') if x.strip()}
        if not host or host.lower() not in server_hosts or host not in config.get('allowedHosts', []):
            raise WorkerError('CONNECTION_HOST_DENIED', 'Connection host must be present in both administrator and connection allowlists', 403)
    if adapter in {'postgresql', 'mysql'}:
        dsn = connection.get('secrets', {}).get('dsn') or os.getenv(config.get('dsnEnv', ''), '')
        if not dsn:
            raise WorkerError('CONNECTION_DSN_REQUIRED', 'Database connection requires a server-provided DSN', 422)
        if adapter == 'postgresql':
            from psycopg.conninfo import conninfo_to_dict
            try:
                parts = conninfo_to_dict(dsn)
                if any(parts.get(key) for key in ('hostaddr', 'service', 'options', 'passfile')):
                    raise ValueError('DSN routing overrides are not allowed')
                host = parts.get('host', '')
            except Exception as exc:
                raise WorkerError('CONNECTION_DSN_INVALID', 'PostgreSQL DSN is invalid', 422) from exc
        else:
            host = urlsplit(dsn).hostname or ''
        server_hosts = {x.strip().lower() for x in os.getenv('UAP_CONNECTION_ALLOWED_HOSTS', '').split(',') if x.strip()}
        if not host or ',' in host or '/' in host or host.lower() not in server_hosts or host not in config.get('allowedHosts', []):
            raise WorkerError('CONNECTION_HOST_DENIED', 'Database host must be present in administrator and connection allowlists', 403)
    if adapter in {'csv', 'sqlite'}:
        from pathlib import Path
        approved = [Path(x).resolve(strict=True) for x in os.getenv('UAP_CONNECTION_FILE_ROOTS', '').split(os.pathsep) if x]
        root = Path(config.get('root', '')).resolve(strict=True)
        if not any(root == item or root.is_relative_to(item) for item in approved):
            raise WorkerError('CONNECTION_PATH_DENIED', 'Connection files must be under administrator-approved roots', 403)
        _file(config, 'path' if adapter == 'csv' else 'database')
    return config


async def discover(body: dict) -> dict:
    context, connection = body.get('context', {}), body.get('connection', {})
    await reauthorize(context)
    config = specification(connection, 'read', context)
    if config['adapter'] == 'http' and config.get('openapiUrl'):
        from .openapi import discover as discover_openapi
        result = await discover_openapi(config)
        return {'connectionId': connection['id'], 'adapter': 'http', 'discovery': result}
    if config['adapter'] == 'mcp':
        headers = dict(config.get('_secrets', {}).get('headers', {}))
        result = await interact({'url': config['url'], 'allowedHosts': config.get('allowedHosts', []), 'headers': headers, 'acceptSchemaDrift': bool(config.get('acceptSchemaDrift', False))})
        return {'connectionId': connection['id'], 'adapter': 'mcp', 'discovery': result}
    return {'connectionId': connection['id'], 'adapter': config['adapter'], 'effect': config['effect'], 'inputSchema': config.get('inputSchema', {'type': 'object'}), 'outputSchema': config.get('outputSchema', {}), 'configDigest': digest({k: v for k, v in config.items() if k != '_secrets'}), 'discovery': 'Configured schema only; use read to verify source access'}


async def execute_connection(body: dict) -> dict:
    if body.get('operation') == 'discover':
        return await discover(body)
    context, connection = body.get('context', {}), body.get('connection', {})
    config = specification(connection, body.get('operation', 'read'), context)
    arguments = dict(body.get('arguments', {}))
    if config['adapter'] == 'mcp' and not config.get('toolName') and arguments.get('name'):
        config['toolName'] = arguments.pop('name')
    result = await call(connection['id'], arguments, context, body.get('idempotencyKey'), trusted_config=config)
    data = result.get('result')
    if config['effect'] == 'read' and isinstance(data, dict) and 'rows' in data:
        return {**result, 'rows': data['rows'], 'sourceProvenance': result.get('sourceProvenance', {}), 'sourceWatermark': data.get('sourceWatermark') or data.get('sourceDigest'), 'complete': data.get('complete') is True}
    return result


@private_execution
async def execute_action(body: dict) -> dict:
    package, context = body.get('package', {}), body.get('context', {})
    authorization = await reauthorize(context)
    action = next((x for x in package.get('actions', []) if x.get('id') == body.get('actionId')), None)
    if not action or not action.get('toolId'):
        raise WorkerError('ACTION_NOT_FOUND', 'Action and registered tool are required', 422)
    if body.get('expectedPackageVersion') and str(body['expectedPackageVersion']) != str(package.get('version')):
        raise WorkerError('ACTION_VERSION_STALE', 'Action is bound to a different package version', 409)
    arguments = dict(body.get('inputs', {}))
    target = body.get('target', {})
    expected_revision = target.get('expectedRevision', body.get('expectedVersion'))
    if expected_revision is not None:
        if isinstance(expected_revision, bool) or not isinstance(expected_revision, int) or expected_revision < 1 or not target.get('id') or not target.get('type'):
            raise WorkerError('ACTION_TARGET_INVALID', 'Target concurrency requires id, type and a positive integer expectedRevision', 422)
        if 'expectedRevision' in arguments and arguments['expectedRevision'] != expected_revision:
            raise WorkerError('ACTION_REVISION_CONFLICT', 'Bound arguments conflict with target revision', 409)
        arguments['expectedRevision'] = expected_revision
    from .capabilities import resolve
    config = await resolve(action['toolId'], context)
    if not config or config.get('effect') != action.get('effect'):
        raise WorkerError('ACTION_CAPABILITY_MISMATCH', 'Action effect must match an administrator-registered capability', 403)
    from .action_policy import validate_policy, evaluate
    policy = validate_policy(action.get('policy', {}))
    human = action.get('requiresApproval') is True or (config.get('effect') == 'write' and config.get('approvalPolicy', 'human') == 'human')
    if human and context.get('approvalState') != 'APPROVED':
        return {'status': 'WAITING_APPROVAL', 'actionId': action['id'], 'effect': action['effect'], 'evidence': {'packageDigest': digest(package), 'snapshotId': context.get('snapshotId'), 'inputsDigest': digest(arguments), 'target': target}}
    preconditions = await evaluate(policy, arguments, target, context)
    result = await call(action['toolId'], arguments, context, body.get('idempotencyKey'))
    return {'status': result['status'], 'actionId': action['id'], 'result': result, 'evidence': {'sourceMode': result.get('sourceMode', 'unknown'), 'sources': list(context.get('sources', [])) + [result.get('sourceProvenance', {})],'packageDigest': digest(package), 'snapshotId': context.get('snapshotId'), 'inputsDigest': digest(arguments), 'target': target, 'policyRevision': authorization.get('policyRevision'), 'preconditions': preconditions}}
