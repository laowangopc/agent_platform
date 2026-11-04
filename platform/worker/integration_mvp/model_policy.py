"""Explicit shared model selection; selecting a route performs no provider request."""
from fastapi import Depends, Request
from .store import MVPError
from .configuration import preflight_asset


def model_policy(store, value=None):
    value = (store.get_workspace_policy('model') or {}) if value is None else value
    if not isinstance(value, dict) or set(value) - {'modelRef', 'responseFormat', 'thinkingMode', 'maxOutputTokens'}:
        raise MVPError('MODEL_POLICY_INVALID', '默认模型设置格式不正确', 422)
    ref = value.get('modelRef')
    if ref is not None:
        if not isinstance(ref, dict) or set(ref) != {'id', 'version'} or not isinstance(ref['id'], str):
            raise MVPError('MODEL_VERSION_REQUIRED', '请选择明确的模型及版本', 422)
        version = ref['version']
        if isinstance(version, bool) or not str(version).isdigit() or int(version) < 1:
            raise MVPError('MODEL_VERSION_REQUIRED', '请选择明确的模型及版本', 422)
        ref = {'id': ref['id'], 'version': int(version)}
    fmt, thinking, limit = value.get('responseFormat', 'json_object'), value.get('thinkingMode', 'default'), value.get('maxOutputTokens', 2048)
    if fmt not in {'json_object', 'json_schema'} or thinking not in {'default', 'disabled', 'enabled'}:
        raise MVPError('MODEL_POLICY_INVALID', '当前结构化输出或思考模式尚不支持', 422)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 8192:
        raise MVPError('MODEL_POLICY_INVALID', '输出上限须为 1 至 8192 的整数', 422)
    return {'modelRef': ref, 'responseFormat': fmt, 'thinkingMode': thinking, 'maxOutputTokens': limit}


def install_model_routes(app, store, admin):
    @app.get('/api/admin/policies/model', dependencies=[Depends(admin)])
    async def get_policy():
        return model_policy(store)

    @app.post('/api/admin/policies/model', dependencies=[Depends(admin)])
    async def set_policy(request: Request):
        policy = model_policy(store, await request.json())
        ref = policy['modelRef']
        if ref:
            model = store.get_asset('model', ref['id'], ref['version'])
            if model['status'] != 'AVAILABLE':
                raise MVPError('MODEL_NOT_AVAILABLE', '请先将所选模型配置为可用', 422)
            preflight_asset(store, app.state.engine, 'model', model['id'], model['config'], activating=True)
            if model['config'].get('protocol', 'chat-completions') != 'chat-completions':
                raise MVPError('MODEL_PROTOCOL_UNSUPPORTED', '平台默认模型需要 Chat Completions 协议', 422)
        return store.put_workspace_policy('model', policy)
