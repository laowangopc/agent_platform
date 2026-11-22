from __future__ import annotations

from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
import os
from pathlib import Path
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'platform/worker'))
from integration_mvp.app import create_app
from integration_mvp.store import MVPError


def read_secret(path):
    value = Path(path).read_text(encoding='utf-8-sig').strip()
    if not value or any(char.isspace() for char in value):
        raise ValueError('A configured secret file is empty or malformed')
    return value


def fixture_server(port, fixture, tool_token, model_token):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def send_json(self, status, body):
            raw = json.dumps(body, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def authorized(self, value):
            return hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + value)

        def do_GET(self):
            if not self.authorized(tool_token):
                return self.send_json(401, {'code': 'UNAUTHORIZED'})
            if self.path != '/fixtures/' + fixture['fixtureId']:
                return self.send_json(404, {'code': 'NOT_FOUND'})
            self.send_json(200, fixture)

        def do_POST(self):
            if self.path != '/v1/chat/completions' or not self.authorized(model_token):
                return self.send_json(401, {'code': 'UNAUTHORIZED'})
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 1_000_000:
                    return self.send_json(400, {'code': 'BAD_REQUEST'})
                request = json.loads(self.rfile.read(length))
                feedback = [item for item in request['messages'] if item.get('role') == 'tool']
                if feedback:
                    observed = json.loads(feedback[-1]['content'])
                    if isinstance(observed.get('content'), dict) and 'value' in observed['content']:
                        text = 'TEST_ONLY 模拟模型：实际工具返回 value=' + str(observed['content']['value']) + '。数据为合成测试数据。'
                    elif observed.get('status') in {'SUCCEEDED', 'PARTIAL'}:
                        text = 'TEST_ONLY 模拟模型：已取得脚本实际输出，状态为 ' + observed['status'] + '。报告文件由运行器登记；存在未满足检查或缺失事实时，不代表完整通过或银行批准。'
                    else:
                        text = 'TEST_ONLY：工具失败，未取得可用数据。'
                    message, reason = {'role': 'assistant', 'content': text}, 'stop'
                else:
                    definitions = {entry['function']['name'] for entry in request.get('tools', [])}
                    if 'bank_acceptance_review' in definitions:
                        import re
                        question = '\n'.join(item.get('content', '') or '' for item in request['messages'] if item.get('role') == 'user')
                        params = {}
                        for field, label in [('customerId', '客户ID'), ('applicationId', '申请ID'), ('revision', '业务修订号')]:
                            match = re.search(label + r'\s*[:：]\s*([^；;\s。]+)', question)
                            if match: params[field] = int(match[1]) if field == 'revision' else match[1]
                        name = 'bank_acceptance_review'
                    else:
                        name, params = 'lookup_fixture', {'fixtureId': fixture['fixtureId']}
                    message = {'role': 'assistant', 'content': None, 'tool_calls': [{
                        'id': 'TEST_ONLY-fixture-call', 'type': 'function', 'function': {
                            'name': name, 'arguments': json.dumps(params)}}]}
                    if name == 'bank_acceptance_review' and 'inspect_application' in definitions:
                        message['tool_calls'].insert(0, {'id': 'TEST_ONLY-read-call', 'type': 'function', 'function': {
                            'name': 'inspect_application', 'arguments': json.dumps(params)}})
                    reason = 'tool_calls'
                self.send_json(200, {'id': 'TEST_ONLY-server-fixture', 'model': 'TEST_ONLY-local-fixture',
                    'choices': [{'index': 0, 'message': message, 'finish_reason': reason}],
                    'usage': {'prompt_tokens': 20, 'completion_tokens': 10, 'total_tokens': 30}})
            except (ValueError, KeyError, TypeError):
                self.send_json(400, {'code': 'BAD_REQUEST'})

    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


def bootstrap(store, settings, tool_token, fixture_model_token):
    model_key = read_secret(settings['modelApiKeyFile'])
    fixture_base = 'http://127.0.0.1:' + str(settings['fixturePort'])
    credentials = [
        ('generic-model-key', 'model', settings['modelBaseUrl'], model_key, 'INTEGRATION_TEST'),
        ('generic-tool-key', 'business', fixture_base, tool_token, 'TEST_ONLY'),
        ('fixture-model-key', 'model', fixture_base, fixture_model_token, 'TEST_ONLY'),
    ]
    for credential_id, purpose, target, secret, environment in credentials:
        if any(item['id'] == credential_id for item in store.list_credentials()):
            continue
        store.put_credential(credential_id, {'purpose': purpose, 'allowedTarget': target,
            'environment': environment, 'businessSystemId': 'generic-test', 'expiryKnown': False}, secret)
    assets = [
        ('model', 'generic-model', {'baseUrl': settings['modelBaseUrl'], 'model': settings['model'],
            'protocol': 'chat-completions', 'parameters': settings.get('modelParameters', {}),
            'credentialRef': {'id': 'generic-model-key', 'version': '1'}}),
        ('model', 'fixture-model', {'baseUrl': fixture_base + '/v1', 'model': 'TEST_ONLY-local-fixture',
            'protocol': 'chat-completions', 'testOnly': True,
            'credentialRef': {'id': 'fixture-model-key', 'version': '1'}}),
        ('connection', 'generic-data', {'baseUrl': fixture_base, 'allowedPaths': ['/fixtures'],
            'credentialRef': {'id': 'generic-tool-key', 'version': '1'},
            'businessSystemId': 'generic-test', 'environment': 'TEST_ONLY'}),
        ('tool', 'generic-read', {'name': 'lookup_fixture', 'description': 'Read an explicitly identified synthetic test record',
            'connection': {'id': 'generic-data', 'version': '1'}, 'method': 'GET', 'path': '/fixtures/{fixtureId}',
            'readOnly': True, 'inputSchema': {'type': 'object', 'properties': {'fixtureId': {'type': 'string'}},
                                           'required': ['fixtureId'], 'additionalProperties': False}}),
    ]
    for aid, mid, classification in [('generic-agent', 'generic-model', 'REAL_PROVIDER_SYNTHETIC_TOOL'),
                                     ('generic-self-test', 'fixture-model', 'SYNTHETIC_TEST_ONLY')]:
        assets.append(('agent', aid, {'model': {'id': mid, 'version': '1'},
            'tools': [{'id': 'generic-read', 'version': '1'}], 'skills': [], 'classification': classification,
            'systemPrompt': '通用智能体联调。必须调用 lookup_fixture 读取本次指定记录，根据实际返回回答，并说明数据是合成测试数据。工具失败时说明缺口。',
            'completionPolicy': {'requiredTools': ['generic-read']},
            'limits': {'maxRounds': 3, 'maxToolCalls': 3, 'maxTotalTokens': 16000, 'callTimeout': 12, 'totalSeconds': 50}}))
    for kind, aid, config in assets:
        try:
            store.get_asset(kind, aid)
        except MVPError as exc:
            if exc.code != 'ASSET_NOT_FOUND':
                raise
            store.put_asset(kind, aid, config)
            store.set_asset_status(kind, aid, '1', 'AVAILABLE')


def application(settings):
    if settings.get('sourceSha256'):
        os.environ['UAP_RELEASE_SOURCE_SHA256'] = settings['sourceSha256']
    admin = read_secret(settings['adminTokenFile'])
    tool_token = read_secret(settings['toolTokenFile'])
    model_token = read_secret(settings['fixtureModelTokenFile'])
    app = create_app(Path(settings['dataRoot']), admin, allowed_hosts=settings['allowedHosts'])
    app.state.public_origin = settings.get('publicOrigin', '')
    bootstrap(app.state.store, settings, tool_token, model_token)
    if settings.get('mvpAssets'):
        from .mvp_bootstrap import install_mvp_assets
        install_mvp_assets(app.state.store, settings)
    fixture = json.loads((ROOT / 'examples/generic-test-agent/input.json').read_text(encoding='utf-8'))
    if fixture.get('classification') != 'SYNTHETIC_TEST_ONLY':
        raise ValueError('The built-in fixture must remain synthetic')
    original = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(value):
        server = fixture_server(settings['fixturePort'], fixture, tool_token, model_token)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            async with original(value):
                yield
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)
            app.state.store.close()

    app.router.lifespan_context = lifespan

    @app.get('/readyz')
    def ready():
        app.state.engine.resolve_binding('generic-agent')
        return {'status': 'UP', 'service': 'yitong-agent-api', 'profile': 'integration-test',
                'release': settings['release'], 'modelConfigured': settings['model'],
                'cloudConnectivity': 'validated separately; configuration is not connectivity proof',
                'fullStudioDeployed': False, 'pcWorkbenchAvailable': True}

    from .workbench import install_workbench_routes
    access_code = read_secret(settings['adminAccessCodeFile']) if settings.get('adminAccessCodeFile') else None
    install_workbench_routes(app, access_code=access_code, admin_token=admin)

    from .bank_external import install as install_bank_external
    install_bank_external(app)

    return app


def main():
    import uvicorn
    path = Path(os.environ.get('YITONG_UAP_SETTINGS', '/opt/yitong-uap/shared/private/settings.json'))
    settings = json.loads(path.read_text(encoding='utf-8'))
    if settings.get('behindGateway'):
        uvicorn.run(application(settings), host='127.0.0.1', port=settings['port'], proxy_headers=True,
                    forwarded_allow_ips='127.0.0.1', access_log=False)
    else:
        uvicorn.run(application(settings), host='0.0.0.0', port=settings['port'], proxy_headers=False,
                    ssl_keyfile=settings['tlsKeyFile'], ssl_certfile=settings['tlsCertFile'], access_log=False)


if __name__ == '__main__':
    main()
