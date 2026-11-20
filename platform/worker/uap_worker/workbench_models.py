"""Tenant model bridge. Secrets stay in the Worker's vault, never in Core or snapshots."""
from contextvars import ContextVar
from functools import wraps
import hashlib
import json
import os
from urllib.parse import urlsplit
from .common import WorkerError, digest
from . import state_db
from pathlib import Path


def _binding_files():
    """Per-tenant SQLite files of earlier releases, imported once when PostgreSQL is in use."""
    roots = [Path(value) for value in (os.getenv('UAP_WORKBENCH_LEGACY_ROOT'),) if value]
    data = os.getenv('UAP_WORKBENCH_DATA_ROOT')
    if data and Path(data).is_dir():
        roots += [child for child in Path(data).iterdir() if child.is_dir()]
    return [root / 'private' / 'core-model-bindings.sqlite3' for root in roots]


_BINDINGS = 'CREATE TABLE IF NOT EXISTS bindings (id TEXT PRIMARY KEY, policy TEXT NOT NULL)'
# SQLite: one file per tenant root. PostgreSQL: one table; the binding id already hashes the tenant and run.
STORE = state_db.Store('model-bindings', 'core-model-bindings.sqlite3', [_BINDINGS], [_BINDINGS], ['bindings'],
                       sqlite_path=lambda path: path, import_sources=_binding_files)

_store_resolver = None
_binding = ContextVar('workbench_model_binding', default=None)


def register_store_resolver(resolver):
    global _store_resolver
    _store_resolver = resolver


def enabled():
    return os.getenv('UAP_WORKBENCH_ENABLED', 'false').lower() == 'true'


def _store(tenant):
    if not tenant:
        raise WorkerError('MODEL_CONTEXT_REQUIRED', 'Shared model selection requires an authenticated tenant context', 503)
    if _store_resolver:
        return _store_resolver(tenant)
    # Temporal runs in a separate process and does not import the ASGI app.
    # Its catalog must never initialize/recover a second execution engine.
    from .workbench import get_model_catalog
    return get_model_catalog(tenant)


def _pin(context):
    from integration_mvp.model_policy import model_policy
    store = _store(context.get('tenantId'))
    run_id = context.get('runId')
    if not run_id:
        raise WorkerError('MODEL_CONTEXT_REQUIRED', 'Shared model binding requires a run identifier', 422)
    if store is not None:
        root = store.root
    else:
        from .workbench import get_model_store_root
        from integration_mvp.store import _protect_runtime_root
        root = get_model_store_root(context['tenantId'])
        root.mkdir(parents=True, exist_ok=True)
        _protect_runtime_root(root)
        (root / 'private').mkdir(exist_ok=True)
    private = root / 'private'
    if private.is_symlink() or getattr(private, 'is_junction', lambda: False)() or private.resolve().parent != root.resolve():
        raise WorkerError('MODEL_BINDING_INVALID', 'Unsafe shared model binding directory', 503)
    path = private / 'core-model-bindings.sqlite3'
    if path.is_symlink() or path.resolve().parent != private.resolve():
        raise WorkerError('MODEL_BINDING_INVALID', 'Unsafe shared model binding storage', 503)
    identity = hashlib.sha256(json.dumps([context['tenantId'], run_id]).encode()).hexdigest()
    with state_db.transaction(STORE, lock=identity, path_args=(path,)) as db:  # first pin wins
        row = db.execute('SELECT policy FROM bindings WHERE id=?', (identity,)).fetchone()
        if row:
            policy = json.loads(row[0])
        else:
            policy = model_policy(store) if store is not None else model_policy(None, {})
            if policy['modelRef']:
                ref = policy['modelRef']
                asset = store.get_asset('model', ref['id'], ref['version'])
                policy['modelDigest'] = asset['digest']
                policy['credentialRef'] = asset['config'].get('credentialRef')
            db.execute('INSERT INTO bindings (id,policy) VALUES (?,?)', (identity, json.dumps(policy, sort_keys=True)))
    return {'tenant': context['tenantId'], 'runId': run_id, 'policy': policy}


def with_workspace_model(fn):
    @wraps(fn)
    async def wrapped(body, *args, **kwargs):
        if not enabled():
            return await fn(body, *args, **kwargs)
        context = body.get('context', {})
        from .authorization import reauthorize
        await reauthorize(context)
        previous = _binding.get()
        # Nested agents inherit the fixed binding; a different tenant never does.
        selected = previous if previous and previous['tenant'] == context.get('tenantId') and previous['runId'] == context.get('runId') else _pin(context)
        marker = _binding.set(selected)
        try:
            return await fn(body, *args, **kwargs)
        finally:
            _binding.reset(marker)
    return wrapped


def configured():
    bound = _binding.get()
    return bool(bound and bound['policy'].get('modelRef'))


def configuration():
    bound = _binding.get()
    if not bound or not bound['policy'].get('modelRef'):
        raise WorkerError('MODEL_NOT_CONFIGURED', 'Select a fixed platform default model in the shared model settings', 503)
    store, policy = _store(bound['tenant']), bound['policy']
    if store is None:
        raise WorkerError('MODEL_CONFIG_INVALID', 'The fixed model catalog is unavailable', 503)
    ref = policy['modelRef']
    try:
        asset = store.get_asset('model', ref['id'], ref['version'])
        if asset['status'] != 'AVAILABLE' or asset['digest'] != policy['modelDigest'] or asset['config'].get('credentialRef') != policy['credentialRef']:
            raise WorkerError('MODEL_BINDING_CHANGED', 'The fixed model configuration is unavailable or has changed', 503)
        cfg = asset['config']
        from integration_mvp.runtime import SAFE_MODEL_PARAMETERS
        parameters = cfg.get('parameters', {})
        if not isinstance(parameters, dict) or set(parameters) - SAFE_MODEL_PARAMETERS:
            raise WorkerError('MODEL_CONFIG_INVALID', 'The selected model parameters are unsupported', 503)
        output_fields = [key for key in ('max_tokens', 'max_completion_tokens') if key in parameters]
        if len(output_fields) > 1:
            raise WorkerError('MODEL_CONFIG_INVALID', 'Select one model output token parameter', 503)
        output_limit = parameters[output_fields[0]] if output_fields else policy['maxOutputTokens']
        if isinstance(output_limit, bool) or not isinstance(output_limit, int) or output_limit < 1:
            raise WorkerError('MODEL_CONFIG_INVALID', 'The selected model output limit is invalid', 503)
        if cfg.get('protocol', 'chat-completions') != 'chat-completions':
            raise WorkerError('MODEL_CONFIG_INVALID', 'The fixed model protocol is unsupported', 503)
        base = cfg['baseUrl'].rstrip('/')
        address = urlsplit(base)
        if (address.scheme not in {'https', 'http'} or not address.hostname or address.username is not None
                or address.password is not None or address.query or address.fragment):
            raise WorkerError('MODEL_CONFIG_INVALID', 'The fixed model service URL is invalid', 503)
        if base.endswith('/chat/completions'):
            base = base[:-len('/chat/completions')]
        return {'baseUrl': base, 'model': cfg['model'], 'provider': cfg.get('provider', 'custom'),
                'modelVersion': str(ref['version']), 'routeId': ref['id'],
                'responseFormat': policy['responseFormat'], 'thinkingMode': policy['thinkingMode'],
                'maxOutputTokens': min(policy['maxOutputTokens'], output_limit), 'parameters': dict(parameters),
                'workbenchBindingDigest': digest({'tenant': bound['tenant'], 'policy': policy})}
    except WorkerError:
        raise
    except Exception:
        raise WorkerError('MODEL_CONFIG_INVALID', 'The fixed shared model configuration is unavailable', 503) from None


def secret():
    bound = _binding.get()
    configuration()  # Recheck status and immutable digest before resolving a key.
    store, policy = _store(bound['tenant']), bound['policy']
    model = store.get_asset('model', policy['modelRef']['id'], policy['modelRef']['version'])
    try:
        return store.resolve_credential(policy['credentialRef'], model['config']['baseUrl'], 'model')
    except Exception:
        raise WorkerError('MODEL_CREDENTIAL_UNAVAILABLE', 'The fixed model credential is unavailable, expired or does not match the service', 503) from None
