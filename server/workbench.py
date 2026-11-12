"""Assemble the existing lexical workbench controller without runtime evaluation."""
from __future__ import annotations

import json
import hmac
from pathlib import Path
import re

SOURCE = Path(__file__).resolve().parents[1] / 'platform/worker/integration_mvp/web'
PARTS = ('mount-prelude.js', 'help.js', 'providers.js', 'app.js', 'experience.js', 'checks.js', 'forms.js',
         'runs.js', 'diagnostics.js', 'platform-model.js', 'mount-entry.js')


def module_source():
    styles = (SOURCE / 'styles.css').read_text(encoding='utf-8').replace(':root', ':host')
    styles += '\n' + (SOURCE / 'mount.css').read_text(encoding='utf-8')
    styles += '\n' + (Path(__file__).with_name('web') / 'workbench.css').read_text(encoding='utf-8')
    return ('export function mountWorkbench(host,bridge){\nconst workbenchStyles=' +
            json.dumps(styles, ensure_ascii=False) + ';\n' +
            '\n\n'.join((SOURCE / name).read_text(encoding='utf-8') for name in PARTS) + '\n}\n')


class AdminAccessCode:
    """Translate an explicitly configured management code only on admin routes."""
    def __init__(self, app, access_code, admin_token):
        self.app = app
        self.access_code = access_code.encode('utf-8')
        self.admin_token = ('Bearer ' + admin_token).encode('utf-8')

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'http' and scope.get('path', '').startswith('/api/admin/'):
            headers = scope.get('headers', [])
            authorization = [value for name, value in headers if name.lower() == b'authorization']
            match = re.fullmatch(rb'Bearer[ \t]+([^\s]+)', authorization[0], re.I) if len(authorization) == 1 else None
            if match and hmac.compare_digest(match[1], self.access_code):
                scope = {**scope, 'headers': [(name, self.admin_token if name.lower() == b'authorization' else value)
                                             for name, value in headers]}
        await self.app(scope, receive, send)


def install_workbench_routes(app, *, access_code=None, admin_token=None):
    from fastapi.responses import HTMLResponse, Response
    from fastapi import Request

    if access_code is not None:
        if (not isinstance(access_code, str) or not access_code or any(char.isspace() for char in access_code)
                or not isinstance(admin_token, str) or len(admin_token) < 32):
            raise ValueError('A separate nonempty access code and valid administrator API token are required')
        app.add_middleware(AdminAccessCode, access_code=access_code, admin_token=admin_token)

    shell = Path(__file__).with_name('web')

    def home():
        return HTMLResponse((shell / 'index.html').read_text(encoding='utf-8'))

    for route in list(app.router.routes):
        if getattr(route, 'path', None) == '/' and 'GET' in getattr(route, 'methods', set()):
            app.router.routes.remove(route)
    app.add_api_route('/', home, methods=['GET'], response_class=HTMLResponse, include_in_schema=False)

    @app.get('/workbench/module.js', include_in_schema=False)
    def workbench_module():
        return Response(module_source(), media_type='text/javascript', headers={'Cache-Control': 'no-store'})

    @app.get('/workbench/shell.js', include_in_schema=False)
    def workbench_shell():
        return Response((shell / 'shell.js').read_text(encoding='utf-8'), media_type='text/javascript')

    @app.get('/workbench/shell.css', include_in_schema=False)
    def workbench_style():
        return Response((shell / 'shell.css').read_text(encoding='utf-8'), media_type='text/css')
