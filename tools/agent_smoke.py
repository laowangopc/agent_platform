"""Exercise the existing Agent engine over real loopback HTTP; all inputs are TEST_ONLY."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import sys
import threading
import traceback
from urllib.parse import urlsplit

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'platform' / 'worker'))
from verify_source import verify

SCENARIOS = ('success', 'tool-error', 'unbound-tool')
CLASSIFICATION = 'SYNTHETIC_TEST_ONLY'


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def checked_runtime(path):
    path = path.absolute()
    expected = Path('D:/CodexRuntime').resolve(strict=True)
    if not path.resolve().is_relative_to(expected) or path.resolve() == expected:
        raise ValueError('The test runtime must be a dedicated child of D:/CodexRuntime')
    for item in [path, *path.parents]:
        if item.exists() and (item.is_symlink() or getattr(item.lstat(), 'st_file_attributes', 0) & 0x400):
            raise ValueError('Linked runtime paths are not supported: ' + str(item))
        if item == expected:
            break
    return path


@contextmanager
def fixture_services(fixture, scenario):
    """The fixture implements only two explicit localhost endpoints and never forwards requests."""
    model_token = 'TEST_ONLY-' + secrets.token_urlsafe(32)
    tool_token = 'TEST_ONLY-' + secrets.token_urlsafe(32)
    state = {'modelRequests': [], 'toolRequests': [], 'handlerErrors': []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def respond(self, status, body):
            raw = json.dumps(body, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def authorized(self, token):
            return hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + token)

        def do_GET(self):
            state['toolRequests'].append({'method': 'GET', 'path': self.path,
                                          'authenticated': self.authorized(tool_token)})
            if not self.authorized(tool_token):
                return self.respond(401, {'code': 'TEST_ONLY_UNAUTHORIZED'})
            if urlsplit(self.path).path != '/fixtures/' + fixture['fixtureId']:
                return self.respond(404, {'code': 'TEST_ONLY_NOT_FOUND'})
            if scenario == 'tool-error':
                return self.respond(503, {'code': 'TEST_ONLY_TOOL_FAILURE', 'classification': CLASSIFICATION})
            return self.respond(200, fixture)

        def do_POST(self):
            if self.path != '/v1/chat/completions' or not self.authorized(model_token):
                return self.respond(401, {'code': 'TEST_ONLY_UNAUTHORIZED'})
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 1_000_000:
                    return self.respond(400, {'code': 'TEST_ONLY_INVALID_LENGTH'})
                request = json.loads(self.rfile.read(length))
                state['modelRequests'].append(request)
                available = {tool['function']['name'] for tool in request.get('tools', [])}
                if 'lookup_fixture' not in available:
                    raise ValueError('The real engine did not expose the configured tool')
                feedback = [item for item in request['messages'] if item['role'] == 'tool']
                if not feedback:
                    name = 'unbound_fixture_tool' if scenario == 'unbound-tool' else 'lookup_fixture'
                    message = {'role': 'assistant', 'content': None, 'tool_calls': [{
                        'id': 'TEST_ONLY-call-1', 'type': 'function', 'function': {
                            'name': name, 'arguments': json.dumps({'fixtureId': fixture['fixtureId']})}}]}
                    finish = 'tool_calls'
                else:
                    observed = json.loads(feedback[-1]['content'])
                    if observed.get('status') == 'SUCCEEDED':
                        answer = '(TEST_ONLY) 工具实际返回的 value 为 ' + str(observed['content']['value']) + '。'
                    else:
                        answer = '(TEST_ONLY) 工具执行未成功，未取得可用数据。'
                    message, finish = {'role': 'assistant', 'content': answer}, 'stop'
                self.respond(200, {'id': 'TEST_ONLY-provider-' + str(len(state['modelRequests'])),
                    'model': 'TEST_ONLY-local-fixture', 'choices': [{'index': 0, 'finish_reason': finish, 'message': message}],
                    'usage': {'prompt_tokens': 20, 'completion_tokens': 10, 'total_tokens': 30}})
            except Exception as exc:
                state['handlerErrors'].append(str(exc))
                self.respond(500, {'code': 'TEST_ONLY_HANDLER_FAILURE'})

    servers, threads = [], []
    try:
        for _ in range(2):
            server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            servers.append(server)
            threads.append(thread)
            thread.start()
        yield {'modelUrl': 'http://127.0.0.1:' + str(servers[0].server_port),
               'toolUrl': 'http://127.0.0.1:' + str(servers[1].server_port),
               'modelToken': model_token, 'toolToken': tool_token, 'state': state}
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
        for thread in threads:
            thread.join(timeout=3)


def configure(store, services):
    for purpose, url, token in [('model', services['modelUrl'], services['modelToken']),
                                ('business', services['toolUrl'], services['toolToken'])]:
        store.put_credential('TEST_ONLY-' + purpose, {'purpose': purpose, 'allowedTarget': url,
            'businessSystemId': 'generic-test', 'environment': 'TEST_ONLY', 'scope': 'TEST_ONLY-read',
            'expiryKnown': False}, token)
    configs = [
        ('model', 'TEST_ONLY-model', {'baseUrl': services['modelUrl'] + '/v1', 'model': 'TEST_ONLY-local-fixture',
            'credentialRef': {'id': 'TEST_ONLY-model', 'version': '1'}, 'protocol': 'chat-completions', 'testOnly': True}),
        ('connection', 'TEST_ONLY-data', {'baseUrl': services['toolUrl'],
            'credentialRef': {'id': 'TEST_ONLY-business', 'version': '1'}, 'businessSystemId': 'generic-test',
            'environment': 'TEST_ONLY', 'allowedPaths': ['/fixtures']}),
        ('tool', 'TEST_ONLY-lookup', {'name': 'lookup_fixture', 'description': 'Read one synthetic fixture by its explicit ID',
            'connection': {'id': 'TEST_ONLY-data', 'version': '1'}, 'method': 'GET', 'path': '/fixtures/{fixtureId}',
            'readOnly': True, 'inputSchema': {'type': 'object', 'properties': {'fixtureId': {'type': 'string'}},
                                           'required': ['fixtureId'], 'additionalProperties': False}}),
        ('agent', 'TEST_ONLY-agent', {'model': {'id': 'TEST_ONLY-model', 'version': '1'}, 'skills': [],
            'tools': [{'id': 'TEST_ONLY-lookup', 'version': '1'}], 'limits': {'maxRounds': 3},
            'systemPrompt': 'TEST_ONLY 通用测试助手。调用 lookup_fixture 读取指定输入，根据实际返回回答；工具失败时说明缺口。',
            'completionPolicy': {'requiredTools': ['TEST_ONLY-lookup']}}),
    ]
    for kind, asset_id, config in configs:
        store.put_asset(kind, asset_id, config)
        store.set_asset_status(kind, asset_id, '1', 'AVAILABLE')


async def exercise(runtime, batch, scenario, fixture):
    from integration_mvp.runtime import Engine
    from integration_mvp.store import Store

    folder = batch / scenario
    folder.mkdir()
    root = runtime / 'data' / batch.name / scenario
    checks = []
    record = {'scenario': scenario, 'classification': CLASSIFICATION, 'status': 'FAIL', 'checks': checks}
    store = None

    def check(name, condition):
        checks.append({'name': name, 'passed': bool(condition)})
        if not condition:
            raise AssertionError(name)

    try:
        with fixture_services(fixture, scenario) as services:
            store = Store(root)
            configure(store, services)
            engine = Engine(store)
            request = {'agent': 'TEST_ONLY-agent', 'question': '请读取合成记录 ' + fixture['fixtureId'] + '，返回实际 value。',
                       'testOnly': True, 'businessSystemId': 'generic-test', 'environment': 'TEST_ONLY'}
            run = store.create_run(request, engine.resolve_binding('TEST_ONLY-agent'), 'TEST_ONLY-local-user', mode='TEST_ONLY')
            record['runId'], record['taskId'] = run['runId'], run['taskId']
            finished = await engine.execute(run['runId'])
            events = store.events(run['runId'])
            write_json(folder / 'run.json', finished)
            write_json(folder / 'events.json', events)
            write_json(folder / 'fixture-http.json', services['state'])
            expected = 'SUCCEEDED' if scenario == 'success' else 'PARTIAL'
            record.update(runStatus=finished['status'], expectedRunStatus=expected,
                          modelCallCount=len(services['state']['modelRequests']),
                          toolHttpCallCount=len(services['state']['toolRequests']))
            check('expected execution state is retained', finished['status'] == expected)
            check('two actual model HTTP requests', record['modelCallCount'] == 2)
            check('actual tool HTTP calls match scenario', record['toolHttpCallCount'] == (0 if scenario == 'unbound-tool' else 1))
            check('tool feedback reaches the second model request', any(
                item.get('role') == 'tool' and item.get('tool_call_id') == 'TEST_ONLY-call-1'
                for item in services['state']['modelRequests'][1]['messages']))
            check('model request and response events persisted', any(e['eventType'] == 'PROVIDER_RESPONSE' for e in events)
                  and any(e['eventType'] == 'TOOL_RESULT_FEEDBACK' for e in events))
            if scenario == 'success':
                check('the model sees the real tool value', any(e.get('data', {}).get('response', {}).get('value') == fixture['value']
                      for e in events if e.get('eventType') == 'HTTP_RESPONSE'))
                check('configured completion condition is satisfied', finished['completion']['complete'] is True)
            elif scenario == 'tool-error':
                check('original HTTP failure preserved', any(e.get('eventType') == 'HTTP_RESPONSE' and
                      e.get('data', {}).get('httpStatus') == 503 for e in events))
                check('tool failure is not reported as complete', finished['completion']['complete'] is False)
            else:
                check('unbound tool rejection preserved', 'TOOL_NOT_BOUND' in json.dumps(events))
                check('unbound call cannot complete the run', finished['completion']['complete'] is False)
            serialized = json.dumps({'run': finished, 'events': events, 'http': services['state']}, ensure_ascii=False)
            check('credentials are absent from shareable evidence', all(services[name] not in serialized for name in ('modelToken', 'toolToken')))
            check('fixture handlers completed normally', not services['state']['handlerErrors'])
            store.close()
            store = Store(root)
            check('run survives database close and reopen', store.get_run(run['runId']) == finished)
            check('all events survive database close and reopen', store.events(run['runId']) == events)
            record['eventCount'] = len(events)
            record['status'] = 'PASS'
    except Exception:
        record['error'] = traceback.format_exc()
        if store is not None and record.get('runId'):
            try:
                write_json(folder / 'run.json', store.get_run(record['runId']))
                write_json(folder / 'events.json', store.events(record['runId']))
            except Exception:
                pass
    finally:
        if store is not None:
            store.close()
        write_json(folder / 'result.json', record)
    return record


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime-root', type=Path, default=Path('D:/CodexRuntime/yitong-universal-agent-platform'))
    parser.add_argument('--scenario', choices=('all', *SCENARIOS), default='all')
    args = parser.parse_args()
    runtime = checked_runtime(args.runtime_root)
    runtime.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault('PYTHONDONTWRITEBYTECODE', '1')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    batch = runtime / 'evidence' / ('agent-smoke-' + stamp)
    batch.mkdir(parents=True, exist_ok=False)
    before = verify()
    write_json(batch / 'source-before.json', before)
    if before['status'] != 'PASS':
        print(json.dumps({'status': 'FAIL', 'reason': 'Imported source baseline changed', 'report': str(batch)}))
        return 1
    fixture_path = PROJECT / 'examples' / 'generic-test-agent' / 'input.json'
    fixture = json.loads(fixture_path.read_text(encoding='utf-8'))
    if fixture.get('classification') != CLASSIFICATION:
        raise ValueError('The fixture must be labeled SYNTHETIC_TEST_ONLY')
    write_json(batch / 'input.json', fixture)
    scenarios = SCENARIOS if args.scenario == 'all' else (args.scenario,)
    results = [await exercise(runtime, batch, scenario, fixture) for scenario in scenarios]
    after = verify()
    write_json(batch / 'source-after.json', after)
    passed = all(item['status'] == 'PASS' for item in results) and after['status'] == 'PASS'
    summary = {'recordedAt': datetime.now(timezone.utc).isoformat(), 'status': 'PASS' if passed else 'FAIL',
        'classification': CLASSIFICATION, 'projectRoot': str(PROJECT), 'evidenceRoot': str(batch),
        'productSourceSha256': before['sourceSha256'], 'productSourceUnchanged': after['status'] == 'PASS',
        'realModelInvoked': False, 'bankServiceInvoked': False, 'fullPlatformStarted': False,
        'runtimeRoot': str(runtime), 'formalArchive': {'status': 'NOT_PERFORMED_BY_TEST_RUNNER'},
        'results': results}
    write_json(batch / 'summary.json', summary)
    lines = ['# 通用测试 Agent 实测结果', '', '状态：' + summary['status'] + '；分类：SYNTHETIC_TEST_ONLY。', '',
        '复用现有 integration_mvp 执行引擎，真实访问本机 HTTP 模拟模型和只读工具；未调用真实模型或银行服务。', '',
        '| 场景 | 验证结果 | 运行状态 | 模型 HTTP 次数 | 工具 HTTP 次数 | 持久事件数 |', '| --- | --- | --- | --- | --- | --- |']
    for item in results:
        lines.append('| ' + ' | '.join(str(item.get(key, '')) for key in
            ('scenario', 'status', 'runStatus', 'modelCallCount', 'toolHttpCallCount', 'eventCount')) + ' |')
    lines.extend(['', '工具故障和越权选择场景预期保留 PARTIAL；验证通过表示错误被正确记录，不表示工具执行成功。', '',
        '每个场景保留 run.json、events.json、fixture-http.json 和 result.json；运行记录已关闭数据库并重新打开核对。', '',
        '完整平台启动、真实身份登录、真实模型推理和业务验收尚未验证。正式归档状态以项目交付回执为准。', ''])
    (batch / 'REPORT.md').write_text('\n'.join(lines), encoding='utf-8')
    files = [{'path': path.relative_to(batch).as_posix(), 'bytes': path.stat().st_size, 'sha256': digest(path)}
             for path in sorted(batch.rglob('*')) if path.is_file()]
    write_json(batch / 'manifest.json', {'classification': CLASSIFICATION, 'files': files,
        'inputs': [{'path': str(fixture_path), 'sha256': digest(fixture_path)},
                   {'path': str(PROJECT / 'platform' / 'worker' / 'uv.lock'),
                    'sha256': digest(PROJECT / 'platform' / 'worker' / 'uv.lock')}],
        'python': sys.version, 'executable': sys.executable})
    print(json.dumps({'status': summary['status'], 'scenarios': len(results), 'report': str(batch / 'REPORT.md'),
                      'summary': str(batch / 'summary.json')}, ensure_ascii=False))
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(asyncio.run(main()))
