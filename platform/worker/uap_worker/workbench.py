"""Tenant-isolated integrated runtime behind the authenticated Core service boundary.

No browser identity/header is accepted here without the deployment's service token.
The old administrator code and standalone HTML entry are disabled for these apps.
"""
from __future__ import annotations

import asyncio
import atexit
import base64
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import threading
from urllib.parse import urlsplit

from starlette.responses import JSONResponse

_tenant = ContextVar('core_workbench_tenant', default=None)
_manager = None
_manager_lock = threading.RLock()
KEY = re.compile(r'[0-9a-f]{64}')
# Core /api/v1 channel calls into the product-studio engine (integration_mvp.channel_routes).
CHANNEL = re.compile(r'agents|conversations(?:/[A-Za-z0-9_.-]{1,128}(?:/turns(?:/[A-Za-z0-9_.-]{1,128})?)?)?|runs/[A-Za-z0-9_.-]{1,128}(?:/events)?|files/[A-Za-z0-9_.-]{1,255}')
OPEN = re.compile(r'(?:/(?:api/)?open/v1/(?:design/(?:capabilities(?:/execute)?|openapi[.]json|assets(?:/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/[1-9][0-9]*(?:/previews|/files/[A-Za-z0-9_.-]+)?)?|bindings/validate|workflows/execute|runs/[A-Za-z0-9_.-]+(?:/cancel)?|artifacts/[A-Za-z0-9_.-]+)|me|agent/chat(?:/stream)?|agent/runs/[A-Za-z0-9_.-]+|report/download|mcp/agent)|/api/reports/download|/a2a/(?:[A-Za-z0-9_.:@-]|%3[Aa]|%40)+(?:/\.well-known/agent\.json)?)')


@contextmanager
def tenant_context(tenant):
    token = _tenant.set(tenant)
    try:
        yield
    finally:
        _tenant.reset(token)


def current_tenant():
    return _tenant.get()


def tenant_key(tenant):
    return hashlib.sha256(tenant.encode('utf-8')).hexdigest()


def _decoded(value):
    if not value or len(value) > 2048 or not re.fullmatch(r'[A-Za-z0-9_-]+', value):
        raise ValueError('Invalid identity encoding')
    result = base64.urlsafe_b64decode(value + '=' * (-len(value) % 4)).decode('utf-8')
    if not result or len(result) > 512 or any(ord(c) < 32 for c in result):
        raise ValueError('Invalid identity')
    return result


def _safe_directory(path):
    # Never follow a caller-controlled junction/symlink into another evidence root.
    for item in (path, *path.parents):
        if item.exists() and (item.is_symlink() or getattr(item, 'is_junction', lambda: False)()):
            raise ValueError('Linked runtime directory is not allowed')
    return path


class TenantRuntimes:
    def __init__(self):
        self.apps = {}
        self.catalogs = {}
        self.catalog_files = {}
        self.lock = threading.RLock()

    def settings(self):
        primary = os.getenv('UAP_WORKBENCH_LEGACY_TENANT', '')
        legacy = os.getenv('UAP_WORKBENCH_LEGACY_ROOT', '')
        root = os.getenv('UAP_WORKBENCH_DATA_ROOT', '')
        origin = os.getenv('UAP_WORKBENCH_PUBLIC_ORIGIN', '').rstrip('/')
        address = urlsplit(origin)
        if (not primary or not legacy or not root or not Path(legacy).is_absolute() or not Path(root).is_absolute()
                or address.scheme not in {'http', 'https'} or not address.hostname or address.username
                or address.password or address.path not in {'', '/'} or address.query or address.fragment):
            raise ValueError('Workbench deployment configuration is incomplete')
        return primary, _safe_directory(Path(legacy)), _safe_directory(Path(root)), origin

    def model_root(self, tenant):
        """Resolve a configured root without opening SQLite, making directories or recovering runs."""
        if not isinstance(tenant, str) or not tenant or len(tenant) > 512:
            raise ValueError('Invalid tenant')
        primary, legacy, root, _ = self.settings()
        key = tenant_key(tenant)
        directory = _safe_directory(legacy if tenant == primary else root / key)
        from integration_mvp.postgres_state import state_exists
        if state_exists(directory) and tenant != primary:
            marker = directory / 'platform-tenant.json'
            _safe_directory(marker)
            if (not marker.is_file() or marker.stat().st_size > 4096
                    or json.loads(marker.read_text('utf-8')) != {'tenantId': tenant, 'tenantKey': key}):
                raise ValueError('Tenant mapping is inconsistent')
        return directory

    def model_catalog(self, tenant):
        """Independent readers must never enter the API runtime/Store recovery factory."""
        with self.lock:
            directory = self.model_root(tenant)
            from integration_mvp import postgres_state
            database = _safe_directory(directory / 'state.sqlite3')
            if postgres_state.enabled():
                # PostgreSQL: the schema marker identifies the tenant's state (the SQLite file may remain after import).
                database = _safe_directory(directory / 'private' / postgres_state.SCHEMA_FILE)
            if not database.is_file():
                previous = self.catalogs.pop(tenant, None)
                self.catalog_files.pop(tenant, None)
                if previous is not None:
                    previous.close()
                return None
            key_file = _safe_directory(directory / 'private' / 'credential-key.bin')
            db_info = database.stat()
            try:
                key_info = key_file.stat()
            except OSError as exc:
                previous = self.catalogs.pop(tenant, None)
                self.catalog_files.pop(tenant, None)
                if previous is not None:
                    previous.close()
                from integration_mvp.store import MVPError
                raise MVPError('SECRET_KEY_UNAVAILABLE', '已有凭据密钥不可读取，未生成或替换密钥。', 503) from exc
            signature = (db_info.st_dev, db_info.st_ino, key_info.st_dev, key_info.st_ino,
                         key_info.st_size, key_info.st_mtime_ns)
            cached = self.catalogs.get(tenant)
            if cached is not None and not cached._closed and self.catalog_files.get(tenant) == signature:
                return cached
            if cached is not None:
                cached.close()
                self.catalogs.pop(tenant, None)
                self.catalog_files.pop(tenant, None)
            from integration_mvp.model_catalog import ModelCatalog
            catalog = ModelCatalog(directory)
            self.catalogs[tenant], self.catalog_files[tenant] = catalog, signature
            return catalog

    def close_catalogs(self):
        with self.lock:
            for catalog in self.catalogs.values():
                catalog.close()
            self.catalogs.clear()
            self.catalog_files.clear()

    def app(self, tenant, *, create=False):
        if not isinstance(tenant, str) or not tenant or len(tenant) > 512:
            raise ValueError('Invalid tenant')
        with self.lock:
            if tenant in self.apps:
                return self.apps[tenant]
            primary, legacy, root, _ = self.settings()
            key = tenant_key(tenant)
            directory = legacy if tenant == primary else root / key
            _safe_directory(directory)
            if tenant != primary and create:
                from integration_mvp.store import _protect_runtime_root
                root.mkdir(parents=True, exist_ok=True)
                _protect_runtime_root(root)
            from integration_mvp.postgres_state import state_exists
            if not create and (not directory.is_dir() or not state_exists(directory)):
                raise KeyError('Unknown tenant')
            from integration_mvp.app import create_app
            runtime = create_app(directory, integrated=True)
            # Public routing can only reopen a tenant admitted by authenticated Core.
            if tenant != primary:
                marker = directory / 'platform-tenant.json'
                if marker.exists():
                    if marker.is_symlink() or marker.stat().st_size > 4096 or json.loads(marker.read_text('utf-8')) != {'tenantId': tenant, 'tenantKey': key}:
                        runtime.state.store.close()
                        raise ValueError('Tenant mapping is inconsistent')
                else:
                    with marker.open('x', encoding='utf-8') as stream:
                        json.dump({'tenantId': tenant, 'tenantKey': key}, stream, ensure_ascii=False)
            self.apps[tenant] = runtime
            return runtime

    def by_key(self, key):
        if not KEY.fullmatch(key):
            raise KeyError('Unknown tenant')
        primary, _, root, _ = self.settings()
        if key == tenant_key(primary):
            return primary, self.app(primary)
        marker = _safe_directory(root / key) / 'platform-tenant.json'
        if not marker.is_file() or marker.is_symlink() or marker.stat().st_size > 4096:
            raise KeyError('Unknown tenant')
        value = json.loads(marker.read_text('utf-8'))
        tenant = value.get('tenantId')
        if not isinstance(tenant, str) or tenant_key(tenant) != key or value.get('tenantKey') != key:
            raise KeyError('Unknown tenant')
        return tenant, self.app(tenant)

    async def shutdown(self):
        self.close_catalogs()
        for runtime in tuple(self.apps.values()):
            async with runtime.router.lifespan_context(runtime):
                pass
            runtime.state.store.close()
        self.apps.clear()


def runtimes():
    global _manager
    with _manager_lock:
        if _manager is None:
            _manager = TenantRuntimes()
        return _manager


def get_tenant_store(tenant):
    """API runtime writer accessor; model/Temporal execution must use get_model_catalog."""
    return runtimes().app(tenant, create=True).state.store


def get_model_catalog(tenant):
    return runtimes().model_catalog(tenant)


def get_model_store_root(tenant):
    return runtimes().model_root(tenant)


def close_model_catalogs():
    if _manager is not None:
        _manager.close_catalogs()


atexit.register(close_model_catalogs)


def _links(value, *, management, prefix, origin):
    if isinstance(value, list):
        return [_links(item, management=management, prefix=prefix, origin=origin) for item in value]
    if not isinstance(value, dict):
        return value
    result = {}
    for key, item in value.items():
        if isinstance(item, str) and (key.lower().endswith('url') or key == 'url'):
            path = item.removeprefix(origin) if item.startswith(origin + '/') else item
            if management and path.startswith('/api/admin/'):
                item = '/api/workbench/' + path[len('/api/admin/'):]
            elif prefix and OPEN.fullmatch(path.split('?', 1)[0]):
                item = (origin if item.startswith(origin + '/') else '') + prefix + path
        result[key] = _links(item, management=management, prefix=prefix, origin=origin)
    return result


class WorkbenchBridge:
    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return
        sent_started = False
        try:
            headers = {key.decode('latin1').lower(): value.decode('latin1') for key, value in scope.get('headers', [])}
            configured = os.getenv('UAP_SERVICE_TOKEN', '')
            supplied = headers.get('x-uap-service-token', '')
            if not configured or not hmac.compare_digest(configured.encode(), supplied.encode()):
                return await JSONResponse({'code': 'SERVICE_UNAUTHENTICATED', 'message': 'A valid Core service identity is required'}, status_code=401)(scope, receive, send)
            path = scope.get('path', '')
            root_path = scope.get('root_path', '')
            if root_path and path.startswith(root_path):
                path = path[len(root_path):]
            management = headers.get('x-uap-workbench-mode') == 'management'
            channel = headers.get('x-uap-workbench-mode') == 'channel'
            manager = runtimes()
            primary, _, _, origin = manager.settings()
            if management:
                if not path.startswith('/manage/'):
                    raise KeyError('Unknown route')
                tenant, subject = _decoded(headers.get('x-uap-tenant')), _decoded(headers.get('x-uap-subject'))
                roles = set(headers.get('x-uap-roles', '').split(',')) & {'ADMIN', 'BUILDER', 'REVIEWER', 'OPERATOR', 'BUSINESS_USER', 'READER'}
                runtime = manager.app(tenant, create=True)
                inner = '/api/admin/' + path[len('/manage/'):]
                prefix = ''
                identity = {'tenant': tenant, 'subject': subject, 'roles': sorted(roles), 'legacy': tenant == primary,
                            'tenantKey': tenant_key(tenant), 'publicOrigin': origin,
                            'publicPrefix': '' if tenant == primary else '/t/' + tenant_key(tenant)}
            elif channel:
                # Core already authenticated the channel principal; the tenant must already exist here.
                if not path.startswith('/channel/') or not CHANNEL.fullmatch(path[len('/channel/'):]):
                    raise KeyError('Unknown route')
                tenant = _decoded(headers.get('x-uap-tenant'))
                runtime = manager.app(tenant)
                inner, prefix = '/api/channel/v1/' + path[len('/channel/'):], ''
                identity = {'channel': _decoded(headers.get('x-uap-channel')), 'tenant': tenant}
            else:
                match = re.fullmatch(r'/public/([0-9a-f]{64}|legacy)(/.*)', path)
                if not match or not OPEN.fullmatch(match[2]):
                    raise KeyError('Unknown route')
                if match[1] == 'legacy':
                    tenant, runtime, prefix = primary, manager.app(primary), ''
                else:
                    tenant, runtime = manager.by_key(match[1])
                    prefix = '/t/' + match[1]
                inner, identity = match[2], None
            parsed = urlsplit(origin)
            child = dict(scope, path=inner, raw_path=inner.encode('ascii'), root_path='',
                         scheme=parsed.scheme, server=(parsed.hostname, parsed.port or (443 if parsed.scheme == 'https' else 80)))
            child['state'] = dict(scope.get('state', {}))
            child['state']['trusted_workbench_identity'] = identity
            child['headers'] = [(key, value) for key, value in scope.get('headers', [])
                                if not key.lower().startswith(b'x-uap-') and key.lower() != b'host'
                                and not ((management or channel) and key.lower() == b'authorization')]
            child['headers'].append((b'host', parsed.netloc.encode('ascii')))
            child.pop('app_root_path', None)
            content_type, buffered, started = '', bytearray(), None

            async def adapted(message):
                nonlocal content_type, started, sent_started
                if message['type'] == 'http.response.start':
                    content_type = dict(message.get('headers', [])).get(b'content-type', b'').decode('latin1')
                    if channel or b'attachment' in dict(message.get('headers', [])).get(b'content-disposition', b'').lower():
                        content_type = ''  # file bytes (sealed, digest-checked) and channel replies are passed through unchanged
                    started = message
                    if 'application/json' not in content_type:
                        sent_started = True
                        await send(message)
                    return
                if message['type'] != 'http.response.body':
                    return await send(message)
                if 'text/event-stream' in content_type:
                    buffered.extend(message.get('body', b''))
                    if len(buffered) > 16_000_000:
                        raise ValueError('Stream metadata exceeds limit')
                    lines = []
                    while b'\n' in buffered:
                        line, _, rest = buffered.partition(b'\n')
                        buffered[:] = rest
                        if line.startswith(b'data:'):
                            try:
                                value = _links(json.loads(line[5:].strip()), management=management, prefix=prefix, origin=origin)
                                line = b'data: ' + json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
                            except (ValueError, UnicodeError):
                                pass
                        lines.append(bytes(line) + b'\n')
                    if not message.get('more_body'):
                        lines.append(bytes(buffered))
                        buffered.clear()
                    return await send({**message, 'body': b''.join(lines)})
                if 'application/json' not in content_type:
                    return await send(message)
                buffered.extend(message.get('body', b''))
                if len(buffered) > 16_000_000:
                    raise ValueError('Response metadata exceeds limit')
                if not message.get('more_body'):
                    value = _links(json.loads(buffered), management=management, prefix=prefix, origin=origin)
                    raw = json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
                    started['headers'] = [(k, v) for k, v in started.get('headers', []) if k.lower() != b'content-length'] + [(b'content-length', str(len(raw)).encode())]
                    sent_started = True
                    await send(started)
                    await send({**message, 'body': raw})

            with tenant_context(tenant):
                await runtime(child, receive, adapted)
        except KeyError:
            if sent_started:
                raise
            await JSONResponse({'code': 'NOT_FOUND', 'message': '找不到此工作区或接口。'}, status_code=404)(scope, receive, send)
        except Exception:
            if sent_started:
                raise
            await JSONResponse({'code': 'WORKBENCH_UNAVAILABLE', 'message': '工作台配置暂时不可用，请联系管理员。'}, status_code=503)(scope, receive, send)


def install_workbench(app):
    from .workbench_models import register_store_resolver
    register_store_resolver(get_model_catalog)
    app.mount('/internal/workbench', WorkbenchBridge(), name='integrated-workbench')
    previous = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application):
        async with previous(application):
            try:
                yield
            finally:
                await runtimes().shutdown()
    app.router.lifespan_context = lifespan
