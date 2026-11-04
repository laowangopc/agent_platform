"""Assemble the existing lexical workbench controller without runtime evaluation."""
from __future__ import annotations

import json
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'platform/worker/integration_mvp/web'
PARTS = ('mount-prelude.js', 'help.js', 'providers.js', 'app.js', 'checks.js', 'forms.js',
         'runs.js', 'diagnostics.js', 'platform-model.js', 'mount-entry.js')


def module_source():
    styles = (SOURCE / 'styles.css').read_text(encoding='utf-8').replace(':root', ':host')
    styles += '\n' + (SOURCE / 'mount.css').read_text(encoding='utf-8')
    return ('export function mountWorkbench(host,bridge){\nconst workbenchStyles=' +
            json.dumps(styles, ensure_ascii=False) + ';\n' +
            '\n\n'.join((SOURCE / name).read_text(encoding='utf-8') for name in PARTS) + '\n}\n')


def install_workbench_routes(app):
    from fastapi.responses import HTMLResponse, Response
    from fastapi import Request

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
