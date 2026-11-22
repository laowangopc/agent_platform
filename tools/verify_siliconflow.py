"""Real SiliconFlow acceptance through the deployed platform business API."""
import asyncio
import base64
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import ssl
from urllib.parse import quote

import httpx
from PIL import Image

ROOT = Path('D:/CodexRuntime/yitong-universal-agent-platform')
PROJECT = Path(__file__).resolve().parents[1]
ORIGIN = 'https://124.221.210.78:9443'
WORK = ROOT / 'siliconflow/platform-real-20261104'


async def main():
    WORK.mkdir(parents=True, exist_ok=True)
    context = ssl.create_default_context(cafile=str(PROJECT / 'legacy/certs/124.221.210.78-product-ca.pem'))
    business = (ROOT / 'private/product-studio/business-token.txt').read_text().strip()
    admin = (ROOT / 'private/shared-host-12422121078/admin-token.txt').read_text().strip()
    result = {'verifiedAt': datetime.now(timezone.utc).isoformat(), 'status': 'PARTIAL',
              'environment': 'deployed cloud UAP; office client; strict TLS',
              'testData': 'synthetic image prompt and locally synthesized Mandarin TTS; no customer recording',
              'runs': {}, 'checks': []}
    def check(name, condition):
        result['checks'].append({'name': name, 'passed': bool(condition)})
        if not condition:
            raise AssertionError(name)
    def save():
        (WORK / 'ACCEPTANCE.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    headers = {'Authorization': 'Bearer ' + business}
    async with httpx.AsyncClient(verify=context, trust_env=False, follow_redirects=False, timeout=30) as client:
        for path in ['/health', '/readyz', '/api/open/v1/me', '/api/open/v1/media/capabilities']:
            response = await client.get(ORIGIN + path, headers=headers)
            check(path + ' accessible with strict TLS', response.status_code == 200)
            result[path.rsplit('/', 1)[-1]] = response.json()
        check('both media bindings configured', result['capabilities']['imageConfigured'] and result['capabilities']['audioConfigured'])
        check('independent product token has explicit media grants', set(result['me']['mediaCapabilities']) >= {'images:generate', 'audio:transcribe'})
        for kind in ['image', 'audio']:
            request_id = 'YPS_SF_' + kind + '_20261104_A1'
            path = '/images/generations' if kind == 'image' else '/audio/transcriptions'
            if kind == 'image':
                body = {'requestId': request_id, 'prompt': 'A clean flat illustration of blue folders and a green leaf on a white background, no text, product onboarding visual', 'imageSize': '512x512'}
            else:
                raw = (ROOT / 'siliconflow/real-20261104/synthetic-test-zh.wav').read_bytes()
                result['audioInput'] = {'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw), 'source': 'local synthetic Mandarin TTS'}
                body = {'requestId': request_id, 'fileName': 'synthetic-test-zh.wav', 'contentBase64': base64.b64encode(raw).decode('ascii')}
            submitted = await client.post(ORIGIN + '/api/open/v1' + path, headers=headers, json=body)
            initial = submitted.json()
            check(kind + ' created once with a real run id', submitted.status_code in {200, 202} and bool(initial.get('runId')))
            rid = initial['runId']
            result['runs'][kind] = {'runId': rid, 'initialHttpStatus': submitted.status_code,
                                    'initialStatus': initial['status'], 'requestId': request_id}
            save()
            for _ in range(500):
                queried = await client.get(ORIGIN + '/api/open/v1/agent/runs/' + rid, headers=headers)
                final = queried.json()
                if final.get('status') not in {'CREATED', 'RUNNING'}:
                    break
                await asyncio.sleep(.5)
            (WORK / (kind + '-response.json')).write_text(json.dumps(final, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            result['runs'][kind].update({'finalHttpStatus': queried.status_code, 'status': final.get('status'),
                                        'taskId': final.get('taskId'), 'conversationId': final.get('conversationId')})
            save()
            check(kind + ' completed successfully', final.get('status') == 'SUCCEEDED')
            check(kind + ' answer is valid JSON', isinstance(json.loads(final['answer']), dict))
            files = []
            for item in final.get('reportFiles') or []:
                check(kind + ' file belongs to the original run', item['runId'] == rid)
                downloaded = await client.get(ORIGIN + '/api/open/v1/report/download?file=' + quote(item['file'], safe=''), headers=headers)
                raw = downloaded.content
                check(kind + ' actual bytes and SHA256 match descriptor', downloaded.status_code == 200 and len(raw) == item['bytes'] and hashlib.sha256(raw).hexdigest() == item['sha256'])
                output = WORK / kind / item['fileName']
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(raw)
                if kind == 'image':
                    with Image.open(io.BytesIO(raw)) as image:
                        check('image actual pixels match requested dimensions', image.size == (512, 512))
                        image.verify()
                files.append({**item, 'localPath': str(output)})
            check(kind + ' actual artifacts downloaded', bool(files))
            repeated = await client.post(ORIGIN + '/api/open/v1' + path, headers=headers, json=body)
            check(kind + ' stable requestId returns the original run', repeated.json().get('runId') == rid)
            by_request = await client.get(ORIGIN + '/api/open/v1/media/requests/' + request_id, headers=headers)
            check(kind + ' original request query returns same run', by_request.json().get('runId') == rid)
            detail = await client.get(ORIGIN + '/api/admin/runs/' + rid, headers={'Authorization': 'Bearer ' + admin})
            trace = detail.json()
            (WORK / (kind + '-detail.json')).write_text(json.dumps(trace, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            events = trace.get('events', [])
            observed = [row for row in events if row.get('eventType') == 'PROVIDER_RESPONSE']
            check(kind + ' has one actual provider response with model name', len(observed) == 1 and bool(observed[0]['data'].get('actualModel')))
            routes = [row['data'] for row in events if row.get('eventType') == 'ROUTE_SELECTED']
            check(kind + ' direct route was explicitly authorized without fallback', len(routes) == 1 and routes[0].get('routeMode') == 'DIRECT_EXTERNAL_AUTHORIZED' and routes[0].get('directFallback') is False)
            denied = await client.get(ORIGIN + '/api/open/v1/report/download?file=' + quote(files[0]['file'], safe=''))
            check(kind + ' unauthenticated artifact download denied', denied.status_code == 401)
            result['runs'][kind].update({'reportFiles': files, 'actualModel': observed[0]['data']['actualModel'],
                                        'providerResponseCount': len(observed), 'route': routes[0]})
            if kind == 'audio':
                text = json.loads(final['answer'])['text']
                check('Mandarin transcription contains requested business terms', '搜索' in text and '状态筛选' in text and '演示' in text)
                result['runs'][kind]['actualTranscript'] = text
            save()
        result['status'] = 'PASS'
        save()
    print(json.dumps({'status': result['status'], 'checks': len(result['checks']),
                      'runs': {kind: {'runId': row['runId'], 'status': row['status'], 'model': row['actualModel']} for kind, row in result['runs'].items()},
                      'evidence': str(WORK / 'ACCEPTANCE.json')}, ensure_ascii=False))


if __name__ == '__main__':
    asyncio.run(main())
