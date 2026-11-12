"""Explicit, versioned routing shared by model, tool, connection check and Skill HTTP."""
from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass, field
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import ssl
from urllib.parse import urlsplit, quote

import httpx

from .store import MVPError

ACTIVE_ROUTE = ContextVar('managed_network_route', default=None)


def origin(value):
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in {'http', 'https'} or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError()
        port = parsed.port or (443 if parsed.scheme == 'https' else 80)
        return parsed.scheme, parsed.hostname.lower(), port
    except (ValueError, TypeError):
        raise MVPError('NETWORK_ADDRESS_INVALID', '网络地址必须是无内嵌凭据的明确 HTTP(S) 地址。') from None


def validate_profile(config):
    allowed = {'name', 'displayName', 'description', 'status', 'internalOrigins', 'externalOrigins', 'proxyUrl',
               'proxyCredentialRef', 'caFile', 'caRef', 'routePolicy', 'differences', 'directAuthorizationRef'}
    if not isinstance(config, dict) or set(config) - allowed:
        raise MVPError('NETWORK_PROFILE_INVALID', '网络策略包含未支持字段。')
    policy=config.get('routePolicy', 'proxy-required-external')
    if policy not in {'proxy-required-external','explicit-direct-allowlist'}:
        raise MVPError('NETWORK_PROFILE_INVALID', '外部网络须使用登记代理或经明确授权的直连白名单。')
    if policy == 'explicit-direct-allowlist' and (not isinstance(config.get('directAuthorizationRef'),str) or
            not config['directAuthorizationRef'].strip() or config.get('proxyUrl') or config.get('proxyCredentialRef')):
        raise MVPError('NETWORK_DIRECT_AUTHORIZATION_REQUIRED', '显式直连须保存管理员登记的用户授权依据，且不能配置代理回退。')
    groups = []
    for key in ('internalOrigins', 'externalOrigins'):
        values = config.get(key, [])
        if not isinstance(values, list) or any(not isinstance(v, str) for v in values):
            raise MVPError('NETWORK_PROFILE_INVALID', '内外网来源必须是明确的地址列表。')
        normalized = set()
        for value in values:
            parsed = urlsplit(value)
            if parsed.path not in {'', '/'} or parsed.query or parsed.fragment:
                raise MVPError('NETWORK_PROFILE_INVALID', '网络来源只允许协议、主机和端口。')
            normalized.add(origin(value))
            if key=='externalOrigins' and policy=='explicit-direct-allowlist' and parsed.scheme!='https':
                raise MVPError('NETWORK_PROFILE_INVALID','外网显式直连仅开放已登记的HTTPS来源。')
        if len(values) != len(normalized):
            raise MVPError('NETWORK_PROFILE_INVALID', '网络来源不能重复。')
        groups.append(normalized)
    if groups[0] & groups[1]:
        raise MVPError('NETWORK_PROFILE_CONFLICT', '同一来源不能同时标记内部直连和外部代理。')
    if config.get('proxyUrl'):
        origin(config['proxyUrl'])
        parsed = urlsplit(config['proxyUrl'])
        if parsed.path not in {'', '/'} or parsed.query or parsed.fragment:
            raise MVPError('NETWORK_PROFILE_INVALID', '代理地址不能携带路径、凭据或查询参数。')
    ref = config.get('proxyCredentialRef')
    if ref and (not isinstance(ref, dict) or not ref.get('id') or not ref.get('version')):
        raise MVPError('NETWORK_PROXY_CREDENTIAL_VERSION', '代理认证须引用明确版本的独立凭据。')
    if config.get('caFile') and not config.get('caRef'):
        raise MVPError('NETWORK_CA_REFERENCE_REQUIRED', '企业 CA 文件必须有明确来源引用。')
    return config


def freeze_profile(store, binding, config):
    ref = config.get('networkProfileRef')
    if ref is None and os.getenv('UAP_DEFAULT_NETWORK_PROFILE'):
        try:
            ref = json.loads(os.environ['UAP_DEFAULT_NETWORK_PROFILE'])
        except ValueError:
            raise MVPError('NETWORK_PROFILE_REQUIRED', '服务器默认网络策略格式无效。') from None
    if ref is None:
        if os.getenv('UAP_NETWORK_REQUIRE_POLICY') == 'true':
            raise MVPError('NETWORK_PROFILE_REQUIRED', '本环境要求为所有网络调用配置明确的网络策略。')
        return
    if not isinstance(ref, dict) or not ref.get('id') or not ref.get('version'):
        raise MVPError('NETWORK_PROFILE_REQUIRED', '网络策略必须固定编号及版本。')
    profile = store.get_asset('network', ref['id'], str(ref['version']))
    if profile['status'] != 'AVAILABLE':
        raise MVPError('NETWORK_PROFILE_UNAVAILABLE', '本次固定的网络策略已停用或尚不可用。')
    validate_profile(profile['config'])
    if profile['config'].get('caFile'):
        ca = Path(profile['config']['caFile'])
        try:
            raw = ca.read_bytes()
        except OSError:
            raise MVPError('NETWORK_CA_UNAVAILABLE', '固定网络策略的 CA 文件不可读取。') from None
        profile['runtimeCA'] = {'sha256': hashlib.sha256(raw).hexdigest(), 'caRef': profile['config'].get('caRef')}
    key = profile['id'] + ':' + str(profile['version'])
    binding.setdefault('networkProfiles', {})[key] = profile
    config['networkProfileRef'] = {'id': profile['id'], 'version': str(profile['version'])}


@dataclass
class Route:
    public: dict
    proxy_url: str | None = field(default=None, repr=False)
    proxy_secret: str | None = field(default=None, repr=False)
    ca_file: str | None = None

    def client_options(self):
        context = ssl.create_default_context()
        if self.ca_file:
            try:
                context.load_verify_locations(cafile=self.ca_file)
            except (OSError, ssl.SSLError):
                raise MVPError('NETWORK_CA_UNAVAILABLE', '登记的 CA 文件不可读或无效。') from None
        options = {'trust_env': False, 'follow_redirects': False, 'verify': context}
        if self.proxy_url:
            auth = None
            if self.proxy_secret:
                if ':' not in self.proxy_secret:
                    raise MVPError('NETWORK_PROXY_CREDENTIAL_INVALID', '代理凭据须为用户名与密码组合。')
                auth = tuple(self.proxy_secret.split(':', 1))
            options['proxy'] = httpx.Proxy(self.proxy_url, auth=auth)
        return options

    def subprocess_value(self):
        return {'evidence': self.public, 'proxyUrl': self.proxy_url, 'proxyAuth': self.proxy_secret,
                'caFile': self.ca_file}


def resolve_route(store, binding, config, target):
    ref = config.get('networkProfileRef')
    if not ref:
        if os.getenv('UAP_NETWORK_REQUIRE_POLICY') == 'true':
            raise MVPError('NETWORK_PROFILE_REQUIRED', '执行缺少固定网络策略，不会自动直连。')
        return Route({'routeMode': 'DIRECT_LEGACY', 'destinationRef': target,
                      'networkProfileRef': None, 'scope': 'legacy/local-test; not managed-proxy qualification'})
    profile = binding.get('networkProfiles', {}).get(ref['id'] + ':' + str(ref['version']))
    if not profile:
        raise MVPError('NETWORK_PROFILE_NOT_FROZEN', '网络策略未包含在本次运行固定绑定中。')
    config = validate_profile(profile['config'])
    if profile.get('runtimeCA'):
        try: unchanged = hashlib.sha256(Path(config['caFile']).read_bytes()).hexdigest() == profile['runtimeCA']['sha256']
        except OSError: unchanged = False
        if not unchanged:
            raise MVPError('NETWORK_CA_CHANGED', 'CA 文件在本次网络绑定固定后发生变化，未发起请求。')
    destination = origin(target)
    direct = destination in {origin(v) for v in config.get('internalOrigins', [])}
    external = destination in {origin(v) for v in config.get('externalOrigins', [])}
    authorized_direct = external and config.get('routePolicy')=='explicit-direct-allowlist'
    evidence = {'networkProfileRef': {'id': profile['id'], 'version': profile['version'], 'digest': profile['digest']},
                'destinationRef': target, 'routeMode': 'DIRECT_INTERNAL' if direct else 'DIRECT_EXTERNAL_AUTHORIZED' if authorized_direct else 'PROXY',
                'proxyRef': None, 'caRef': config.get('caRef'), 'directFallback': False}
    if authorized_direct:
        evidence['directAuthorizationRef']=config['directAuthorizationRef']
    if not direct and not external:
        error = MVPError('NETWORK_TARGET_UNREGISTERED', '该来源未登记到当前网络策略，未发起请求。', 403)
        error.details = {**evidence, 'transportStage': 'ROUTE_POLICY'}
        raise error
    proxy = None
    secret = None
    if external and not authorized_direct:
        proxy = config.get('proxyUrl')
        if not proxy:
            error = MVPError('NETWORK_PROXY_REQUIRED', '该外部服务必须经登记代理；代理尚未配置，未发起直连。', 503)
            error.details = {**evidence, 'transportStage': 'PROXY_CONFIGURATION'}
            raise error
        evidence['proxyRef'] = {'profileId': profile['id'], 'version': profile['version'], 'origin': proxy}
        if config.get('proxyCredentialRef'):
            secret = store.resolve_credential(config['proxyCredentialRef'], proxy, 'proxy')
    return Route(evidence, proxy, secret, config.get('caFile'))


def transport_error(exc, route):
    text = str(exc).lower()
    tls = 'certificate' in text or 'ssl' in text or isinstance(getattr(exc, '__cause__', None), ssl.SSLError)
    stage = 'TLS' if tls else 'PROXY_CONNECT' if route and route.proxy_url else 'DIRECT_CONNECT'
    auth = '407' in text
    timed_out = isinstance(exc, httpx.TimeoutException)
    code = 'NETWORK_PROXY_AUTH_REQUIRED' if auth else 'NETWORK_TLS_FAILED' if tls else 'NETWORK_PROXY_TIMEOUT' if timed_out and route and route.proxy_url else (
        'NETWORK_PROXY_UNREACHABLE' if route and route.proxy_url else 'NETWORK_DESTINATION_UNREACHABLE')
    error = MVPError(code, {'NETWORK_PROXY_AUTH_REQUIRED': '代理认证被拒绝（407），目标服务尚未核验。',
        'NETWORK_TLS_FAILED': 'TLS 校验失败，未关闭证书校验或重试直连。',
        'NETWORK_PROXY_TIMEOUT': '代理调用超时，远端执行结果未确认；未回退外网直连。',
        'NETWORK_PROXY_UNREACHABLE': '登记的代理连接失败，未回退外网直连。',
        'NETWORK_DESTINATION_UNREACHABLE': '登记的内部服务连接失败。'}[code], 503)
    error.details = {**(route.public if route else {}), 'transportStage': stage,
                     'httpStatus': 407 if auth else None, 'errorSource': 'proxy' if auth else 'transport'}
    return error


def check_proxy_response(response, route):
    if response.status_code == 407 and route and route.proxy_url:
        raise transport_error(RuntimeError('407'), route)
