"""Core-authenticated workbench context; never authenticate browser supplied identity headers."""
from __future__ import annotations

from contextvars import ContextVar
import re
from urllib.parse import quote

from starlette.responses import JSONResponse
from .store import MVPError, Store

_identity = ContextVar('workbench_identity', default=None)


def current_identity():
    value = _identity.get()
    if not value:
        raise MVPError('UNAUTHORIZED', '请使用平台账户登录。', 401)
    return value


def owner_for(identity):
    return 'uap:' + quote(identity['tenant'], safe='') + '/' + quote(identity['subject'], safe='')


def current_owner():
    return owner_for(current_identity())


def visible_run(run, identity):
    if 'ADMIN' in identity['roles']:
        return run.get('owner') != 'administrator' or identity.get('legacy', False)
    return run.get('owner') == owner_for(identity)


class TenantStore(Store):
    """Record Core ownership even for older helper functions using the old admin literal."""
    def _audit(self, db, action, data):
        identity = _identity.get()
        if identity:
            data = {**data, 'platformActor': {'tenantId': identity['tenant'],
                'subject': identity['subject'], 'roles': sorted(identity['roles'])}}
        return super()._audit(db, action, data)

    def create_run(self, request, binding, owner, *args, **kwargs):
        identity = _identity.get()
        if identity and owner == 'administrator':
            owner = owner_for(identity)
        if identity and owner == owner_for(identity):
            request = {**request, 'platformIdentity': {
                'tenantId': identity['tenant'], 'subject': identity['subject']}}
        return super().create_run(request, binding, owner, *args, **kwargs)


class CoreAuthorization:
    """ASGI guard applied before every admin route, including plugin-installed routes."""
    def __init__(self, app, store):
        self.app, self.store = app, store

    def _run(self, run_id, identity):
        run = self.store.get_run(run_id)
        if not visible_run(run, identity):
            raise MVPError('NOT_FOUND', '找不到这次运行。', 404)

    def authorize(self, scope, identity):
        path = scope.get('path', '')
        roles = set(identity.get('roles', ()))
        method = scope.get('method', 'GET')
        if not roles.intersection({'ADMIN', 'BUILDER', 'REVIEWER'}):
            raise MVPError('FORBIDDEN', '当前账户没有工作台权限。', 403)
        if method not in {'GET', 'HEAD'} and not roles.intersection({'ADMIN', 'BUILDER'}):
            raise MVPError('FORBIDDEN', '当前账户只有查看权限。', 403)
        suffix = path.removeprefix('/api/admin/')
        sensitive = suffix.split('/', 1)[0] in {'credentials', 'callers', 'policies', 'archives', 'open-logs'} or suffix.startswith('design/') and method not in {'GET','HEAD'}
        if suffix == 'policies/model' and method in {'GET', 'HEAD'}:
            sensitive = False
        if re.fullmatch(r'runs/[^/]+/archives?', suffix):
            sensitive = True
        if sensitive and 'ADMIN' not in roles:
            raise MVPError('FORBIDDEN', '此操作需要平台管理员权限。', 403)
        if suffix.startswith('assets/skill') and method not in {'GET', 'HEAD'} and 'ADMIN' not in roles:
            raise MVPError('FORBIDDEN', '脚本技能的登记和修改需要平台管理员权限。', 403)
        if suffix.startswith('design/runs/'):
            self._run(suffix.split('/')[2],identity)
        if suffix.startswith('design/artifacts/'):
            self._run(self.store.artifact_record(suffix.split('/')[2])['runId'],identity)
        match = re.match(r'^runs/([^/]+)(?:/|$)', suffix)
        if match:
            self._run(match[1], identity)
        if suffix.startswith('artifacts/'):
            artifact = self.store.artifact_record(suffix.split('/', 1)[1])
            self._run(artifact['runId'], identity)
        if suffix == 'compare':
            from urllib.parse import parse_qs
            query = parse_qs(scope.get('query_string', b'').decode('ascii', 'strict'))
            for field in ('left', 'right'):
                if len(query.get(field, [])) != 1:
                    raise MVPError('REQUEST_INVALID', '请选择两次运行。', 400)
                self._run(query[field][0], identity)

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or not scope.get('path', '').startswith('/api/admin/'):
            return await self.app(scope, receive, send)
        identity = scope.get('state', {}).get('trusted_workbench_identity')
        try:
            if not identity:
                raise MVPError('UNAUTHORIZED', '请使用平台账户登录。', 401)
            self.authorize(scope, identity)
        except MVPError as exc:
            return await JSONResponse({'code': exc.code, 'message': exc.message}, status_code=exc.status)(scope, receive, send)
        token = _identity.set(identity)
        try:
            await self.app(scope, receive, send)
        finally:
            _identity.reset(token)
