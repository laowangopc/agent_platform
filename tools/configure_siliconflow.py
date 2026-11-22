"""Register site-pinned SiliconFlow models through the authenticated platform API."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import ssl
from urllib.error import HTTPError
from urllib.request import Request, urlopen

PROJECT = Path(__file__).resolve().parents[1]
RUNTIME = Path('D:/CodexRuntime/yitong-universal-agent-platform')
ORIGIN = 'https://124.221.210.78:9443'


def main():
    token = (RUNTIME / 'private/shared-host-12422121078/admin-token.txt').read_text(encoding='utf-8').strip()
    context = ssl.create_default_context(cafile=str(PROJECT / 'legacy/certs/124.221.210.78-product-ca.pem'))

    def call(path, method='GET', body=None):
        request = Request(ORIGIN + path, method=method,
                          headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'},
                          data=json.dumps(body).encode('utf-8') if body is not None else None)
        with urlopen(request, context=context, timeout=30) as response:
            return json.load(response)

    def latest(kind, ident):
        path = '/api/admin/callers' if kind == 'caller' else '/api/admin/assets/' + kind
        rows = [row for row in call(path) if row['id'] == ident]
        return max(rows, key=lambda row: int(row['version'])) if rows else None

    def ensure(kind, ident, config):
        current = latest(kind, ident)
        if current is None or current['config'] != config:
            current = call('/api/admin/assets/' + kind, 'POST', {'id': ident, 'config': config})
        if current['status'] != 'AVAILABLE':
            current = call('/api/admin/assets/' + kind + '/' + ident + '/' + str(current['version']) + '/status',
                           'POST', {'status': 'AVAILABLE'})
        return current

    receipt = {'verifiedAt': datetime.now(timezone.utc).isoformat(), 'status': 'PARTIAL', 'models': {},
               'credentialValuesReported': False, 'configurationInterface': '/api/admin/product-studio/media'}
    refs = {}
    for site, purpose, base, filename, name, protocol, capability in [
        ('com', 'image', 'https://api.siliconflow.com/v1', 'siliconflow-api-key.txt',
         'Tongyi-MAI/Z-Image-Turbo', 'siliconflow-images', 'images:generate'),
        ('cn', 'audio', 'https://api.siliconflow.cn/v1', 'siliconflow-cn-api-key.txt',
         'FunAudioLLM/SenseVoiceSmall', 'siliconflow-audio', 'audio:transcribe'),
    ]:
        ident = 'siliconflow-' + purpose + '-' + site
        current = latest('model', ident)
        if current is None:
            secret = (RUNTIME / 'private' / filename).read_text(encoding='utf-8').strip()
            if not secret or any(character.isspace() for character in secret):
                raise ValueError('Missing or malformed task-scoped SiliconFlow credential file')
            credential = call('/api/admin/credentials', 'POST', {
                'id': 'siliconflow-' + purpose,
                'metadata': {'purpose': 'model', 'allowedTarget': base, 'issuer': 'SiliconFlow ' + site,
                             'environment': 'CLOUD', 'scope': {'capability': capability},
                             'expiryKnown': False, 'providerSite': site},
                'secret': secret,
            })
            secret = ''
            credential_ref = {'id': credential['id'], 'version': credential['version']}
        else:
            credential_ref = current['config']['credentialRef']
        network = ensure('network', 'siliconflow-' + site + '-network', {
            'displayName': 'SiliconFlow ' + site + ' ' + purpose + ' HTTPS direct',
            'internalOrigins': [], 'externalOrigins': [base.removesuffix('/v1')],
            'routePolicy': 'explicit-direct-allowlist',
            'directAuthorizationRef': 'user-20261104-cloud-direct-siliconflow',
            'differences': ['Separate site-pinned account; no automatic retries or cross-site fallback'],
        })
        config = {'baseUrl': base, 'model': name, 'protocol': protocol, 'credentialRef': credential_ref,
                  'networkProfileRef': {'id': network['id'], 'version': network['version']}, 'timeout': 180}
        if purpose == 'image':
            config.update(imageSize='512x512', downloadHosts=['s3.siliconflow.cn'])
        model = ensure('model', ident, config)
        refs['imageModelRef' if purpose == 'image' else 'audioModelRef'] = {'id': ident, 'version': model['version']}
        receipt['models'][purpose] = {'id': ident, 'version': model['version'], 'model': name, 'baseUrl': base,
                                      'networkProfileRef': config['networkProfileRef'], 'credentialRef': credential_ref,
                                      'digest': model['digest'], 'capability': capability}
    caller = latest('caller', 'product-studio')
    if caller is None:
        raise ValueError('The independent product-studio business caller must already exist')
    old = caller['config']
    updated = {**old, 'mediaCapabilities': sorted(set(old.get('mediaCapabilities', [])) | {'images:generate', 'audio:transcribe'}),
               'siliconflowModels': {kind: row['model'] for kind, row in receipt['models'].items()}}
    if updated != old:
        result = call('/api/admin/callers', 'POST', {'id': 'product-studio', 'config': updated})
        call('/api/admin/assets/caller/product-studio/' + str(caller['version']) + '/status', 'POST', {'status': 'DISABLED'})
        caller = result
    binding = call('/api/admin/product-studio/media', 'PUT', refs)
    credential = next(row for row in call('/api/admin/credentials') if row['id'] == caller['config']['credentialRef']['id'] and
                      str(row['version']) == str(caller['config']['credentialRef']['version']))
    receipt.update(status='CONFIGURED_REQUIRES_REAL_ACCEPTANCE', references=refs, binding=binding,
                   caller={'id': 'product-studio', 'version': caller['version'],
                           'capabilities': caller['config']['capabilities'], 'agents': caller['config']['agents'],
                           'mediaCapabilities': caller['config']['mediaCapabilities'],
                           'tokenExpiresAt': credential.get('expiresAt'), 'expiryKnown': credential.get('expiryKnown')})
    output = RUNTIME / 'siliconflow/platform-configuration.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': receipt['status'], 'models': receipt['models'], 'caller': receipt['caller'],
                      'evidence': str(output)}, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except HTTPError as error:
        print(json.dumps({'status': 'FAILED', 'httpStatus': error.code, 'path': error.url.split(':9443')[-1],
                          'providerOrCredentialBodyPrinted': False}))
        raise SystemExit(1)
