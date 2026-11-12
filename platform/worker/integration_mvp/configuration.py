"""Local preflight: a saved configuration cannot silently advertise unsupported execution."""
from __future__ import annotations

import copy
from datetime import datetime, timezone
import hashlib
import json

from .store import MVPError, _origin


def preflight_asset(store, engine, kind, asset_id, config, *, activating=False):
    from .resource_limits import validate_execution_config
    if not isinstance(config, dict):
        raise MVPError('CONFIGURATION_INVALID', '配置须为 JSON 对象', 400)
    if kind == 'network':
        from .network import validate_profile
        validate_profile(config)
    report = validate_execution_config(kind, config)
    errors = report.get('errors', [])
    if errors and (activating or str(config.get('status', 'DRAFT')).upper() == 'AVAILABLE'):
        error = MVPError('CONFIGURATION_UNSUPPORTED', '配置包含暂不能执行的设置，请修正后再设为可用', 422)
        error.details = errors
        raise error
    warnings = list(report.get('warnings', []))
    available = activating or str(config.get('status', 'DRAFT')).upper() == 'AVAILABLE'
    if available and kind in {'model','connection'} and not (kind=='connection' and config.get('allowAnonymous') is True):
        ref = config.get('credentialRef')
        if not isinstance(ref, dict) or not ref.get('id') or not ref.get('version'):
            raise MVPError('CREDENTIAL_VERSION_REQUIRED', '请选择固定版本的访问凭据', 422)
        credential = store.get_credential(ref)
        if credential.get('purpose') != ('model' if kind=='model' else 'business'):
            raise MVPError('CREDENTIAL_PURPOSE_MISMATCH', '所选凭据用途与服务不一致', 422)
        if credential.get('status') not in {'CONFIGURED','ACTIVE','ENABLED','AVAILABLE'}:
            raise MVPError('CREDENTIAL_UNAVAILABLE', '所选凭据已停用，请选择可用版本', 422)
        if credential.get('expiryKnown') and store._expiry(credential.get('expiresAt')) <= datetime.now(timezone.utc):
            raise MVPError('CREDENTIAL_EXPIRED', '所选凭据已过期，请选择可用版本', 422)
        targets = credential.get('allowedTarget')
        targets = targets if isinstance(targets, list) else [targets]
        if _origin(config.get('baseUrl')) not in {_origin(value) for value in targets}:
            raise MVPError('CREDENTIAL_TARGET_MISMATCH', '所选凭据不适用于当前服务地址', 422)
    if available and kind == 'agent':
        proposed = {'kind': 'agent', 'id': asset_id, 'version': 'proposed', 'status': 'AVAILABLE',
                    'config': copy.deepcopy(config), 'digest': hashlib.sha256(
                        json.dumps(config, sort_keys=True, ensure_ascii=False).encode()).hexdigest()}
        engine._freeze(proposed)
    if available and kind == 'tool':
        ref = config.get('connection')
        if not isinstance(ref, dict) or not ref.get('id') or not ref.get('version'):
            raise MVPError('TOOL_CONNECTION_REQUIRED', '请选择固定版本的业务连接', 422)
        connection = store.get_asset('connection', ref['id'], ref['version'])
        if connection['status'] != 'AVAILABLE':
            raise MVPError('DEPENDENCY_NOT_AVAILABLE', '所选业务连接尚不可用，请先完成配置', 422)
    if available and kind == 'skill' and config.get('adapter') not in {'instructions-only-v1','product-studio-output-v1','controlled-resource-v1'} and (not config.get('package') or not config['package'].get('entry')):
        raise MVPError('SKILL_PACKAGE_REQUIRED', '请先导入脚本包并确认入口', 422)
    if kind == 'skill' and config.get('package'):
        from .assets import validate_binding
        compatibility = validate_binding(store, config)
        if not compatibility.get('compatible'):
            warnings.append({'code': 'SKILL_BINDING_INCOMPATIBLE', 'gaps': compatibility.get('gaps', [])})
            if available and not config.get('allowIncompatibleDiagnostic'):
                raise MVPError('SKILL_BINDING_INCOMPATIBLE', '技能关联尚未一致，请先修正依赖；需要排查时可保存草稿', 422)
    return {'supported': not errors, 'errors': errors, 'warnings': warnings, 'networkCalled': False}
