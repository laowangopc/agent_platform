"""Source evidence is assigned by registered adapters, never by model output."""
from __future__ import annotations

from datetime import datetime, timezone
import os

from .common import WorkerError, digest

MODES = {'mock', 'live', 'mixed', 'unknown'}


def mode(value: object) -> str:
    return value if isinstance(value, str) and value in MODES else 'unknown'


def aggregate(sources: list[dict]) -> str:
    modes = {mode(source.get('sourceMode')) for source in sources}
    if not modes or 'unknown' in modes:
        return 'unknown'
    return next(iter(modes)) if len(modes) == 1 else 'mixed'


def record(config: dict, result: object, context: dict) -> dict:
    derived = config.get('adapter') in {'semantic', 'ontology', 'decision', 'document'}
    metadata = result if isinstance(result, dict) and not derived else {}
    response_source = metadata.get('source') if isinstance(metadata.get('source'), dict) else {}
    data_version = metadata.get('dataVersion', metadata.get('sourceWatermark', config.get('dataVersion', 'unknown')))
    as_of = metadata.get('businessAsOf', metadata.get('asOf', metadata.get('sourceAsOf', config.get('asOf'))))
    output = {'sourceMode': mode(context.get('sourceMode') if derived else config.get('sourceMode')), 'provider': config.get('provider', config['id']),
            'capabilityId': config['id'], 'connectionId': config.get('connectionId', ''),
            'connectionRevision': config.get('connectionRevision'),
            'dataVersion': str(data_version) if data_version is not None else 'unknown',
            'retrievedAt': datetime.now(timezone.utc).isoformat(), 'asOf': as_of,
            'sourceDigest': digest(result), 'environmentId': context.get('environmentId', ''),
            **({'snapshotId': context.get('snapshotId'), 'sourceReferences': [s.get('sourceDigest') for s in context.get('sources', [])]} if derived else {})}
    # A Mock adapter may replay public organization facts and synthetic bank
    # fields in one response. Preserve the row-independent origin summary in
    # the execution evidence; sourceMode remains the transport/runtime mode.
    data_origin = metadata.get('dataOrigin', response_source.get('dataOrigin'))
    data_origins = metadata.get('dataOrigins', response_source.get('dataOrigins'))
    if data_origin is not None:
        output['dataOrigin'] = data_origin
    if isinstance(data_origins, dict):
        output['dataOrigins'] = data_origins
    return output


def require_write_source(config: dict, context: dict) -> None:
    if os.getenv('UAP_EXTERNAL_WRITES_FROZEN', 'false').lower() == 'true':
        raise WorkerError('EXTERNAL_WRITES_FROZEN', 'Recovery freeze prohibits external writes; use read-only source effect queries', 403)
    environment_mode = os.getenv('UAP_DATA_MODE', 'unknown')
    target_mode = mode(config.get('sourceMode'))
    if os.getenv('UAP_RELEASE_MODE') == 'strict' and environment_mode not in {'mock', 'live'}:
        raise WorkerError('WRITE_SOURCE_MODE_REQUIRED', 'Strict runtime requires an explicit Mock or live data mode', 403)
    if environment_mode in {'mock', 'live'} and target_mode not in {'mock', 'live'}:
        raise WorkerError('WRITE_SOURCE_MODE_REQUIRED', 'Unknown or mixed target modes cannot execute a business write', 403)
    if environment_mode == 'mock' and mode(context.get('sourceMode')) != 'mock':
        raise WorkerError('MOCK_SOURCE_REQUIRED', 'Mock write requires a complete Mock input snapshot', 403)
    if environment_mode == 'mock' and target_mode != 'mock':
        raise WorkerError('MOCK_ENVIRONMENT_WRITE_DENIED', 'Mock runtime cannot execute a non-Mock external write', 403)
    if environment_mode == 'live' or target_mode == 'live':
        if environment_mode != 'live' or target_mode != 'live' or mode(context.get('sourceMode')) != 'live':
            raise WorkerError('LIVE_SOURCE_REQUIRED', 'Live write requires live runtime, target and complete verified live input provenance', 403)
        guarantees = config.get('writeGuarantees', {})
        if not all(guarantees.get(name) is True for name in ('atomicVersionCheck', 'idempotency', 'effectQuery')):
            raise WorkerError('LIVE_WRITE_GUARANTEES_REQUIRED', 'Live connector must declare atomic conditional update, idempotency and effect lookup', 403)
    if config.get('requiresChangeControl') and not context.get('changeRequestVerified'):
        raise WorkerError('CHANGE_CONTROL_REQUIRED', 'Customer mutation requires a current persisted change approval', 403)


def public_result(result: dict, context: dict, extra: list[dict] | None = None,
                  objects: list[dict] | None = None) -> dict:
    sources = [dict(source) for source in context.get('sources', [])]
    # Keep the original object/revision evidence contract alongside adapter
    # provenance. Object values or a claimed mode cannot certify their origin.
    for obj in objects or []:
        key = f"{obj.get('type', '')}/{obj.get('id', '')}"
        revision = obj.get('revision')
        source = next((item for item in sources
                       if item.get('objectKey', f"{item.get('type', '')}/{item.get('id', '')}") == key
                       and item.get('objectRevision', item.get('revision')) == revision), None)
        if source is None:
            source = {'sourceMode': 'unknown', 'kind': 'source_object',
                      'sourceDigest': digest({'objectKey': key, 'revision': revision, 'values': obj.get('values', {})})}
            sources.append(source)
        source['sourceMode'] = mode(source.get('sourceMode'))
        for name, value in {'id': obj.get('id'), 'type': obj.get('type'), 'revision': revision,
                            'objectKey': key, 'objectRevision': revision, 'snapshotId': context.get('snapshotId')}.items():
            source.setdefault(name, value)
    sources.extend(extra or [])
    result['sourceMode'] = aggregate(sources) if sources else mode(context.get('sourceMode'))
    result['sources'] = sources
    return result
