"""Run one bounded generic Agent against an explicitly configured compatible model service."""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit

from agent_smoke import PROJECT, checked_runtime, digest, fixture_services, write_json

CLASSIFICATION = 'CONFIGURED_PROVIDER_SYNTHETIC_TOOL'
GENERATED_DIRECTORIES = {'.git', '__pycache__', '.pytest_cache', 'node_modules', 'target', 'dist', '.venv'}


def source_snapshot():
    """Digest of the current product source (same walk and exclusions as verify_source).

    The product source has moved on from the 2026-11-03 import baseline through recorded revisions, so this runner
    only proves the source was not changed while it ran; it does not compare against SOURCE-MANIFEST.json."""
    root = PROJECT / 'platform'
    files = []
    for directory, names, filenames in os.walk(root, followlinks=False):
        names[:] = sorted(n for n in names if n not in GENERATED_DIRECTORIES)
        for name in sorted(filenames):
            if name.endswith(('.pyc', '.tsbuildinfo')):
                continue
            path = Path(directory) / name
            if path.is_symlink():
                raise ValueError('linked source input')
            files.append((path.relative_to(root).as_posix(), hashlib.sha256(path.read_bytes()).hexdigest()))
    aggregate = hashlib.sha256()
    for relative, sha256 in sorted(files):
        aggregate.update(relative.encode('utf-8') + b'\0' + sha256.encode('ascii') + b'\n')
    return {'recordedAt': datetime.now(timezone.utc).isoformat(), 'sourceRoot': str(root), 'fileCount': len(files),
            'sourceSha256': aggregate.hexdigest()}


def plain_file(path):
    if not path.is_absolute():
        raise ValueError('Model configuration and key files must use explicit absolute paths')
    if not path.is_file():
        raise ValueError('The designated model configuration or key file does not exist')
    for item in [path, *path.parents]:
        if item.is_symlink() or getattr(item.lstat(), 'st_file_attributes', 0) & 0x400:
            raise ValueError('Linked model configuration or key paths are not supported')
    if path.stat().st_size > 64 * 1024:
        raise ValueError('The designated model configuration or key file is too large')
    return path


def load_config(path):
    try:
        config = json.loads(plain_file(path).read_text(encoding='utf-8-sig'))
    except (ValueError, UnicodeError) as exc:
        raise ValueError('The model configuration must be readable UTF-8 JSON') from exc
    allowed = {'protocol', 'baseUrl', 'model', 'apiKeyFile', 'parameters'}
    if not isinstance(config, dict) or set(config) - allowed:
        raise ValueError('Use protocol, baseUrl, model, apiKeyFile and parameters; do not embed a key in JSON')
    if config.get('protocol', 'chat-completions') != 'chat-completions':
        raise ValueError('The existing adapter requires the chat-completions protocol')
    if not isinstance(config.get('baseUrl'), str):
        raise ValueError('Configure an explicit model API base URL')
    url = urlsplit(config['baseUrl'])
    try:
        port = url.port
    except ValueError:
        raise ValueError('The model API port is invalid') from None
    if (url.scheme not in {'https', 'http'} or not url.hostname or
            any((url.username, url.password, url.query, url.fragment)) or
            (port is not None and not 1 <= port <= 65535)):
        raise ValueError('Use an HTTP(S) API base URL without credentials, query or fragment')
    if url.scheme == 'http' and url.hostname not in {'localhost', '127.0.0.1', '::1'}:
        raise ValueError('Remote model services require HTTPS')
    if 'YOUR_' in config['baseUrl'] or url.hostname.endswith(('.invalid', '.example')):
        raise ValueError('Replace the example model service address before running')
    model = config.get('model')
    if not isinstance(model, str) or not model.strip() or 'YOUR_' in model:
        raise ValueError('Configure the exact model name supplied by your service')
    parameters = config.get('parameters', {})
    if not isinstance(parameters, dict):
        raise ValueError('Model parameters must be a JSON object')
    from integration_mvp.resource_limits import validate_execution_config
    if not validate_execution_config('model', {'protocol': 'chat-completions', 'parameters': parameters})['supported']:
        raise ValueError('The configured model parameters are not supported by the existing adapter')
    key_path = config.get('apiKeyFile')
    if not isinstance(key_path, str) or not key_path:
        raise ValueError('Configure the absolute path of this project model key file')
    key_path = plain_file(Path(key_path))
    if key_path.resolve().is_relative_to(PROJECT):
        raise ValueError('Keep the model key outside the project source directory')
    secret = key_path.read_text(encoding='utf-8-sig').strip()
    if not secret or len(secret) > 8192 or any(char.isspace() for char in secret):
        raise ValueError('The designated key file must contain one nonempty API key')
    return {'protocol': 'chat-completions', 'baseUrl': config['baseUrl'].rstrip('/'), 'model': model,
            'parameters': parameters, '_secret': secret}


def seed(store, config, services):
    store.put_credential('generic-model-key', {'purpose': 'model', 'allowedTarget': config['baseUrl'],
        'scope': 'generic-agent-test', 'environment': 'LOCAL_INTEGRATION_TEST', 'expiryKnown': False}, config['_secret'])
    store.put_credential('generic-tool-key', {'purpose': 'business', 'allowedTarget': services['toolUrl'],
        'businessSystemId': 'generic-test', 'environment': 'TEST_ONLY', 'scope': 'TEST_ONLY-read',
        'expiryKnown': False}, services['toolToken'])
    assets = [
        ('model', 'generic-model', {key: config[key] for key in ('protocol', 'baseUrl', 'model', 'parameters')} |
            {'credentialRef': {'id': 'generic-model-key', 'version': '1'}}),
        ('connection', 'generic-data', {'baseUrl': services['toolUrl'],
            'credentialRef': {'id': 'generic-tool-key', 'version': '1'},
            'businessSystemId': 'generic-test', 'environment': 'TEST_ONLY', 'allowedPaths': ['/fixtures']}),
        ('tool', 'generic-read', {'name': 'lookup_fixture', 'description': 'Read the designated synthetic record by ID',
            'connection': {'id': 'generic-data', 'version': '1'}, 'method': 'GET', 'path': '/fixtures/{fixtureId}',
            'readOnly': True, 'inputSchema': {'type': 'object', 'properties': {'fixtureId': {'type': 'string'}},
                                           'required': ['fixtureId'], 'additionalProperties': False}}),
        ('agent', 'generic-agent', {'model': {'id': 'generic-model', 'version': '1'}, 'skills': [],
            'tools': [{'id': 'generic-read', 'version': '1'}],
            'systemPrompt': '这是通用智能体联调，数据均为合成测试数据。必须实际调用 lookup_fixture 读取用户指定记录，再根据返回回答；不得猜测数据。工具出错时说明缺口。',
            'completionPolicy': {'requiredTools': ['generic-read']},
            'limits': {'maxRounds': 3, 'maxToolCalls': 3, 'maxTotalTokens': 16000, 'callTimeout': 30, 'totalSeconds': 90}}),
    ]
    for kind, asset_id, asset in assets:
        store.put_asset(kind, asset_id, asset)
        store.set_asset_status(kind, asset_id, '1', 'AVAILABLE')


async def run_configured(runtime, config, *, provider_nature='user-designated-service'):
    from integration_mvp.runtime import Engine
    from integration_mvp.store import Store

    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    batch = runtime / 'evidence' / ('configured-agent-' + stamp)
    batch.mkdir(parents=True, exist_ok=False)
    report = {'recordedAt': datetime.now(timezone.utc).isoformat(), 'status': 'FAIL', 'classification': CLASSIFICATION,
        'providerNature': provider_nature, 'modelNameConfigured': config['model'], 'evidenceRoot': str(batch),
        'realModelQualityEvaluated': False, 'bankServiceInvoked': False, 'fullPlatformStarted': False,
        'checks': [], 'formalArchive': 'NOT_PERFORMED_BY_TEST_RUNNER'}
    store = None

    def check(name, condition):
        report['checks'].append({'name': name, 'passed': bool(condition)})
        if not condition:
            raise AssertionError(name)

    try:
        before = source_snapshot()
        write_json(batch / 'source-before.json', before)
        report['productSourceSha256'] = before['sourceSha256']
        fixture_path = PROJECT / 'examples/generic-test-agent/input.json'
        fixture = json.loads(fixture_path.read_text(encoding='utf-8'))
        check('only synthetic tool data is used', fixture.get('classification') == 'SYNTHETIC_TEST_ONLY')
        write_json(batch / 'input.json', fixture)
        with fixture_services(fixture, 'success') as services:
            root = runtime / 'data' / batch.name
            store = Store(root)
            seed(store, config, services)
            engine = Engine(store)
            run = store.create_run({'agent': 'generic-agent', 'question': '请调用工具读取合成记录 ' + fixture['fixtureId'] +
                '，返回该记录的实际 value，并说明数据是合成测试数据。', 'environment': 'LOCAL_INTEGRATION_TEST'},
                engine.resolve_binding('generic-agent'), 'generic-local-user', mode='test')
            report['runId'], report['taskId'] = run['runId'], run['taskId']
            finished = await engine.execute(run['runId'])
            events = store.events(run['runId'])
            report.update(runStatus=finished['status'], toolHttpCallCount=len(services['state']['toolRequests']),
                providerRequestsDispatched=sum(e['eventType'] == 'MODEL_REQUEST_DISPATCHED' for e in events),
                providerResponsesReceived=sum(e['eventType'] == 'PROVIDER_RESPONSE' for e in events),
                resourceUsage=finished.get('resourceUsage'), error=finished.get('error'))
            check('shareable records contain no model or tool credential', all(secret not in json.dumps(
                {'run': finished, 'events': events}, ensure_ascii=False) for secret in (config['_secret'], services['toolToken'])))
            write_json(batch / 'run.json', finished)
            write_json(batch / 'events.json', events)
            write_json(batch / 'fixture-http.json', services['state'])
            store.close()
            store = Store(root)
            check('run and events persist across database reopen', store.get_run(run['runId']) == finished and store.events(run['runId']) == events)
            check('configured provider returned model responses', report['providerResponsesReceived'] >= 2)
            check('model selected and observed the real HTTP tool', report['toolHttpCallCount'] >= 1 and any(
                e['eventType'] == 'TOOL_RESULT_FEEDBACK' for e in events))
            check('execution and completion condition succeeded', finished['status'] == 'SUCCEEDED' and finished['completion']['complete'])
            after = source_snapshot()
            write_json(batch / 'source-after.json', after)
            check('product source was unchanged', after['sourceSha256'] == before['sourceSha256'])
            report['status'] = 'PASS'
    except Exception as exc:
        # User/provider values are not included in the console or error summary.
        report['failureType'] = type(exc).__name__
        if isinstance(exc, AssertionError):
            report['failedCheck'] = str(exc)
    finally:
        if store is not None:
            store.close()
        write_json(batch / 'summary.json', report)
        (batch / 'REPORT.md').write_text('# 通用 Agent 配置服务联调\n\n状态：' + report['status'] + '\n\n' +
            '分类：' + CLASSIFICATION + '；模型来源：' + provider_nature + '。\n\n' +
            '只验证配置服务、只读合成工具与运行记录的链路，不评价真实业务质量。\n\n' +
            '运行状态：' + str(report.get('runStatus', 'NOT_RUN')) + '。详情见 summary.json、run.json 和 events.json。\n', encoding='utf-8')
        write_json(batch / 'manifest.json', {'files': [
            {'path': path.relative_to(batch).as_posix(), 'sha256': digest(path), 'bytes': path.stat().st_size}
            for path in sorted(batch.rglob('*')) if path.is_file()],
            'python': sys.version, 'uvLockSha256': digest(PROJECT / 'platform/worker/uv.lock')})
    return report


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime-root', type=Path, default=Path('D:/CodexRuntime/yitong-universal-agent-platform'))
    parser.add_argument('--model-config', type=Path, required=True)
    args = parser.parse_args()
    runtime = checked_runtime(args.runtime_root)
    try:
        config = load_config(args.model_config)
    except (OSError, ValueError, UnicodeError):
        print(json.dumps({'status': 'NOT_RUN', 'code': 'MODEL_CONFIGURATION_REQUIRED',
            'message': 'Provide a valid API base URL, exact model name and an existing API key file; no provider request was made.'}))
        return 2
    report = await run_configured(runtime, config)
    print(json.dumps({key: report.get(key) for key in ('status', 'runId', 'runStatus', 'evidenceRoot', 'failedCheck')}, ensure_ascii=False))
    return 0 if report['status'] == 'PASS' else 1


if __name__ == '__main__':
    raise SystemExit(asyncio.run(main()))
