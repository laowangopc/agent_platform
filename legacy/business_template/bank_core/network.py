"""Explicit instance-owned route configuration; no ambient proxy or direct fallback."""
import json
import os
from pathlib import Path
import ssl
from urllib.parse import urlsplit


def options(target):
    path = os.environ.get('BANK_NETWORK_POLICY_FILE')
    if not path:
        return {'trust_env': False, 'follow_redirects': False}
    config = json.loads(Path(path).read_text(encoding='utf-8'))
    def origin(value):
        u = urlsplit(value)
        if u.scheme not in {'http', 'https'} or not u.hostname or u.username or u.password:
            raise ValueError('登记网络来源无效')
        return u.scheme, u.hostname, u.port or (443 if u.scheme == 'https' else 80)
    destination = origin(target)
    internal = destination in {origin(value) for value in config.get('internalOrigins', [])}
    external = destination in {origin(value) for value in config.get('externalOrigins', [])}
    if internal == external:
        raise ValueError('平台地址未唯一登记到本业务的网络策略；未发起请求')
    result = {'trust_env': False, 'follow_redirects': False}
    if external:
        if not config.get('proxyUrl'):
            raise ValueError('外部平台必须经登记代理；代理未配置，未回退直连')
        result['proxy'] = config['proxyUrl']
    return result


def evidence(target):
    path = os.environ.get('BANK_NETWORK_POLICY_FILE')
    if not path:
        return {'networkProfileRef': None, 'routeMode': 'DIRECT_LEGACY'}
    config = json.loads(Path(path).read_text(encoding='utf-8'))
    return {'networkProfileRef': {'id': config['id'], 'version': config['version']},
            'routeMode': 'PROXY' if 'proxy' in options(target) else 'DIRECT_INTERNAL',
            'directFallback': False}
