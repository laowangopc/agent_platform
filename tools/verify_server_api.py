"""Verify the deployed HTTPS API without invoking a commercial model."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import ssl

import httpx

from issue_token import issue

PROJECT = Path(__file__).resolve().parents[1]
RUNTIME = Path('D:/CodexRuntime/yitong-universal-agent-platform')


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--after-restart', action='store_true')
    args = parser.parse_args()
    folder = RUNTIME / 'evidence/server-api-acceptance-r2'
    folder.mkdir(exist_ok=True)
    private = RUNTIME / 'private'
    token = (private / 'api-business-token.txt').read_text(encoding='utf-8').strip()
    admin = (private / 'api-admin-token.txt').read_text(encoding='utf-8').strip()
    model_key = (private / 'model-api-key.txt').read_text(encoding='utf-8').strip()
    context = ssl.create_default_context(cafile=str(PROJECT / 'legacy/certs/192.168.0.76-ca.pem'))
    result = {'recordedAt': datetime.now(timezone.utc).isoformat(), 'status': 'FAIL',
              'scope': 'SERVER_HTTPS_API_WITH_SYNTHETIC_MODEL', 'realModelInvoked': False, 'checks': []}

    def check(name, condition):
        result['checks'].append({'name': name, 'passed': bool(condition)})
        if not condition:
            raise AssertionError(name)

    phase = 'after-restart' if args.after_restart else 'before-restart'
    try:
        with httpx.Client(base_url='https://192.168.0.76:8443', verify=context, trust_env=False, timeout=35) as client:
            auth, management = {'Authorization': 'Bearer ' + token}, {'Authorization': 'Bearer ' + admin}
            health = client.get('/health')
            check('HTTPS CA and host verification plus health', health.status_code == 200)
            ready = client.get('/readyz')
            check('fixed deployed release responds', ready.status_code == 200 and ready.json()['release'] ==
                  (RUNTIME / 'deployment-tools/current-release.txt').read_text(encoding='utf-8').strip())
            me = client.get('/api/open/v1/me', headers=auth)
            check('issued caller token authenticates', me.status_code == 200 and me.json()['id'] == 'demo-integration')
            if args.after_restart:
                before = json.loads((folder / 'before-restart.json').read_text(encoding='utf-8'))
                run_id = before['runId']
                run = client.get('/api/admin/runs/' + run_id, headers=management).json()
                check('completed run persists through restart', run['status'] == 'SUCCEEDED')
                check('all original events persist unchanged', fingerprint(run['events']) == before['eventsDigest'])
                revoked = (private / 'acceptance-revoked-token.txt').read_text(encoding='utf-8').strip()
                check('revocation survives restart', client.get('/api/open/v1/me', headers={'Authorization': 'Bearer ' + revoked}).status_code == 401)
                check('caller can query its original run', client.get('/api/open/v1/agent/runs/' + run_id, headers=auth).status_code == 200)
                result['runId'] = run_id
            else:
                check('missing token is refused', client.get('/api/open/v1/me').status_code == 401)
                check('business token cannot administer', client.get('/api/admin/overview', headers=auth).status_code == 401)
                check('unlisted agent is refused', client.post('/api/open/v1/agent/chat', headers=auth,
                      json={'agent': 'unlisted-employee', 'question': 'TEST_ONLY'}).status_code == 403)
                check('undeclared body fields are refused', client.post('/api/open/v1/agent/chat', headers=auth,
                      json={'agent': 'generic-self-test', 'question': 'TEST_ONLY', 'inventedIdentity': 'administrator'}).status_code == 400)
                request = {'agent': 'generic-self-test', 'question': '本次请求编号：DEPLOY-ACCEPTANCE-R2；请读取合成记录 GENERIC-001，返回实际 value。'}
                response = client.post('/api/open/v1/agent/chat', headers=auth, json=request)
                check('real HTTPS chat request completes', response.status_code == 200 and response.json().get('status') == 'SUCCEEDED')
                body = response.json()
                run_id = body['runId']
                check('answer is explicitly synthetic and reads value seven', 'TEST_ONLY' in body['answer'] and 'value=7' in body['answer'])
                detail = client.get('/api/admin/runs/' + run_id, headers=management).json()
                providers = [event for event in detail['events'] if event['eventType'] == 'PROVIDER_RESPONSE']
                reads = [event for event in detail['events'] if event['eventType'] == 'HTTP_RESPONSE']
                check('two fixture-model calls and one actual HTTP tool are recorded', len(providers) == 2 and len(reads) == 1)
                check('fixture model is not labeled as DeepSeek', all(event['data']['response']['model'] == 'TEST_ONLY-local-fixture' for event in providers))
                another = issue(client, admin, 'acceptance-other-r2', ['generic-self-test'])
                other_auth = {'Authorization': 'Bearer ' + another['token']}
                check('cross-caller run access is refused', client.get('/api/open/v1/agent/runs/' + run_id, headers=other_auth).status_code == 404)
                disabled = client.post('/api/admin/callers/acceptance-other-r2/disable', headers=management)
                check('token can be revoked', disabled.status_code == 200 and client.get('/api/open/v1/me', headers=other_auth).status_code == 401)
                (private / 'acceptance-revoked-token.txt').write_text(another['token'], encoding='utf-8')
                stream = client.post('/api/open/v1/agent/chat/stream', headers=auth,
                                     json={'agent': 'generic-self-test', 'question': '本次请求编号：DEPLOY-SSE-R2；读取 GENERIC-001。'})
                check('SSE reports actual status answer and completion', stream.status_code == 200 and
                      all('event: ' + name in stream.text for name in ('status', 'answer', 'done')))
                serialized = json.dumps({'response': body, 'detail': detail}, ensure_ascii=False) + stream.text
                check('no real credentials in response or trace', all(value not in serialized for value in (token, admin, model_key, another['token'])))
                write(folder / 'chat-response.json', body)
                write(folder / 'run-detail.json', detail)
                (folder / 'events.sse').write_text(stream.text, encoding='utf-8')
                result.update(runId=run_id, eventsDigest=fingerprint(detail['events']), eventCount=len(detail['events']),
                              modelHttpCalls=2, toolHttpCalls=1, answer=body['answer'])
            result['status'] = 'PASS'
    except Exception as exc:
        result['failureType'] = type(exc).__name__
        if isinstance(exc, AssertionError):
            result['failedCheck'] = str(exc)
    write(folder / (phase + '.json'), result)
    print(json.dumps({'phase': phase, 'status': result['status'], 'runId': result.get('runId'),
                      'checks': len(result['checks']), 'failedCheck': result.get('failedCheck'), 'evidence': str(folder)}, ensure_ascii=False))
    return 0 if result['status'] == 'PASS' else 1


if __name__ == '__main__':
    raise SystemExit(main())
