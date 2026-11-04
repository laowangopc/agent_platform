"""Generate and register an opaque caller token using the existing administrative API."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import secrets
import socket
import ssl
import uuid
from urllib.parse import urlsplit

import httpx


@contextmanager
def local_tunnel_resolution(base_url, port=0):
    """Change only the socket destination; retain URL, TLS identity and token scope."""
    if not port:
        yield
        return
    if isinstance(port, bool) or not 1024 <= port <= 65535:
        raise ValueError('Local tunnel port must be 1024 to 65535')
    parsed = urlsplit(base_url)
    if parsed.scheme != 'https' or not parsed.hostname:
        raise ValueError('The original HTTPS platform URL is required')
    original = socket.getaddrinfo
    def resolve(host, remote_port, *args, **kwargs):
        if host == parsed.hostname and int(remote_port) == (parsed.port or 443):
            return original('127.0.0.1', port, *args, **kwargs)
        return original(host, remote_port, *args, **kwargs)
    socket.getaddrinfo = resolve
    try:
        yield
    finally:
        socket.getaddrinfo = original


def issue(client, admin_token, caller_id, agents, days=30, capabilities=None):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:@-]{0,199}', caller_id):
        raise ValueError('Caller ID must use letters, numbers and identifier punctuation')
    if not agents or not all(isinstance(a, str) and a.strip() for a in agents) or len(set(agents)) != len(agents):
        raise ValueError('Specify unique Agent IDs')
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 365:
        raise ValueError('Token validity must be 1 to 365 days')
    caps = capabilities or ['agent:chat']
    if not set(caps) <= {'agent:chat', 'agent:chat/report', 'report:download'}:
        raise ValueError('Unsupported caller capabilities')
    headers = {'Authorization': 'Bearer ' + admin_token}
    existing = client.get('/api/admin/callers', headers=headers)
    existing.raise_for_status()
    if any(item['id'] == caller_id for item in existing.json()):
        raise ValueError('Caller already exists; use a new ID or explicitly revoke the old caller')
    available = client.get('/api/admin/assets/agent', headers=headers)
    available.raise_for_status()
    permitted = {item['id'] for item in available.json() if item.get('status') == 'AVAILABLE'}
    if not set(agents) <= permitted:
        raise ValueError('One or more requested Agents are not available')
    token = 'ock_' + secrets.token_hex(24)
    credential_id = 'caller-' + uuid.uuid4().hex
    expires = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()
    response = client.post('/api/admin/credentials', headers=headers, json={'id': credential_id,
        'metadata': {'purpose': 'platform', 'allowedTarget': str(client.base_url).rstrip('/'),
            'businessSystemId': caller_id, 'environment': 'INTEGRATION_TEST', 'expiryKnown': True, 'expiresAt': expires},
        'secret': token})
    response.raise_for_status()
    credential = response.json()
    ref = {'id': credential['id'], 'version': credential['version']}
    try:
        response = client.post('/api/admin/callers', headers=headers, json={'id': caller_id, 'config': {
            'credentialRef': ref, 'agents': agents, 'capabilities': caps, 'waitSeconds': 20,
            'businessSystemId': caller_id, 'environment': 'INTEGRATION_TEST'}})
        response.raise_for_status()
    except Exception:
        # Keep the failed issuance in the audit trail and disable its orphan credential.
        client.post('/api/admin/credentials/' + ref['id'] + '/' + str(ref['version']) + '/status',
                    headers=headers, json={'status': 'DISABLED'}).raise_for_status()
        raise
    return {'callerId': caller_id, 'agents': agents, 'capabilities': caps, 'expiresAt': expires,
            'credentialRef': ref, 'token': token}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', default='https://192.168.0.76:8443')
    parser.add_argument('--ca', type=Path, default=Path(__file__).resolve().parents[1] / 'server/certs/192.168.0.76-ca.pem')
    parser.add_argument('--admin-token-file', type=Path, default=Path('D:/CodexRuntime/yitong-universal-agent-platform/private/api-admin-token.txt'))
    parser.add_argument('--caller', required=True)
    parser.add_argument('--agent', action='append', required=True)
    parser.add_argument('--days', type=int, default=30)
    parser.add_argument('--report-download', action='store_true')
    parser.add_argument('--local-tunnel-port', type=int, default=0,
                        help='Optional loopback SSH tunnel; preserve base URL, TLS verification and credential target')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    if not args.out.is_absolute() or args.out.resolve().is_relative_to(project) or args.out.exists():
        raise SystemExit('Use a new absolute token-file path outside the project source')
    if not args.out.parent.is_dir():
        raise SystemExit('The token output parent directory must already exist with private access permissions')
    context = ssl.create_default_context(cafile=str(args.ca))
    admin = args.admin_token_file.read_text(encoding='utf-8-sig').strip()
    caps = ['agent:chat'] + (['agent:chat/report'] if args.report_download else [])
    with local_tunnel_resolution(args.base_url, args.local_tunnel_port), httpx.Client(base_url=args.base_url, verify=context, trust_env=False, timeout=30) as client:
        result = issue(client, admin, args.caller, args.agent, args.days, caps)
    with args.out.open('x', encoding='utf-8') as output:
        output.write(result.pop('token'))
    args.out.chmod(0o600)
    print(json.dumps({**result, 'tokenFile': str(args.out), 'tokenPrinted': False}, ensure_ascii=False))


if __name__ == '__main__':
    main()
