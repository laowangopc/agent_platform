"""Dedicated API entrypoint. Business service pointers and lifecycles remain fixed."""
import json
import os
from pathlib import Path

from fastapi import Depends, Request


def install_media_management(app, settings, private_root):
    from integration_mvp.network import freeze_profile
    from integration_mvp.siliconflow import BASES
    from integration_mvp.store import MVPError

    persisted = app.state.store.get_workspace_policy('siliconflow')
    if persisted is not None:
        settings['siliconflow'] = persisted

    @app.get('/api/admin/product-studio/media', dependencies=[Depends(app.state.admin)])
    def media_configuration():
        value = settings.get('siliconflow', {})
        return {'imageModelRef': value.get('imageModelRef'), 'audioModelRef': value.get('audioModelRef'),
                'imageConfigured': bool(value.get('imageModelRef')), 'audioConfigured': bool(value.get('audioModelRef'))}

    @app.put('/api/admin/product-studio/media', dependencies=[Depends(app.state.admin)])
    async def media_configuration_save(request: Request):
        body = await request.json()
        if not isinstance(body, dict) or set(body) - {'imageModelRef', 'audioModelRef'}:
            raise MVPError('BAD_REQUEST', '仅接受图片及音频模型的固定版本引用', 400)
        for key, protocol in [('imageModelRef', 'siliconflow-images'), ('audioModelRef', 'siliconflow-audio')]:
            ref = body.get(key)
            if ref is None:
                continue
            if not isinstance(ref, dict) or set(ref) != {'id', 'version'}:
                raise MVPError('BAD_REQUEST', '媒体模型引用须包含明确的ID和版本', 400)
            model = app.state.store.get_asset('model', ref['id'], str(ref['version']))
            config = model['config']
            if model['status'] != 'AVAILABLE' or config.get('protocol') != protocol or config.get('baseUrl', '').rstrip('/') not in BASES:
                raise MVPError('MULTIMODAL_MODEL_INVALID', '媒体模型未启用、协议或来源不匹配', 409)
            frozen = {}
            freeze_profile(app.state.store, frozen, config)
            network = next(iter(frozen.get('networkProfiles', {}).values()), None)
            if network is None or network['config'].get('routePolicy') != 'explicit-direct-allowlist':
                raise MVPError('MULTIMODAL_NETWORK_REQUIRED', '媒体模型需要独立登记的HTTPS直连策略', 409)
        app.state.store.put_workspace_policy('siliconflow', body)
        settings['siliconflow'] = body
        return media_configuration()


def main():
    import uvicorn
    from .app import application
    from .product_studio_bootstrap import install_product_assets
    from .siliconflow_bootstrap import install_siliconflow_assets
    from integration_mvp.media_api import install_media_routes

    private_root = Path('/opt/yitong-uap/shared/private')
    settings = json.loads(Path(os.environ['YITONG_UAP_SETTINGS']).read_text(encoding='utf-8'))
    release_path=Path(os.environ.get('UAP_API_RELEASE_FILE',str(Path(__file__).resolve().parents[2]/'RELEASE.json')))
    release = json.loads(release_path.read_text(encoding='utf-8'))
    settings.update(release=release['release'], sourceSha256=release['sourceSha256'])
    policy = private_root / 'product-studio-network.json'
    if policy.exists():
        settings['productStudio'] = json.loads(policy.read_text(encoding='utf-8'))
    if os.environ.get('UAP_PRODUCT_HARNESS_ENABLED')=='true':
        settings.setdefault('productStudio',{})['harnessRuntime']='deepseek-harness'
    media = private_root / 'siliconflow-config.json'
    if media.exists():
        settings['siliconflow'] = json.loads(media.read_text(encoding='utf-8'))
    app = application(settings)
    app.state.product_studio = install_product_assets(app.state.store, settings)
    bootstrap = install_siliconflow_assets(app.state.store, private_root)
    if bootstrap.get('references'):
        settings['siliconflow'] = bootstrap['references']
    install_media_routes(app, settings)
    install_media_management(app, settings, private_root)

    @app.get('/api/open/v1/product-studio/capabilities')
    def capabilities():
        return {'protocol': 'product-studio-v1', 'agents': app.state.product_studio['agents'],
                'modelBindings': app.state.product_studio['models'], 'guideCount': 5,
                'schema': app.state.product_studio['schema'],
                'materials': {'agent': 'product-materials-agent', 'formats': ['document', 'pptx', 'html-slides'],
                              'boundary': 'Native DOCX/PPTX and HTML via controlled renderer; authorized company template not provided'},
                'multimodalConfiguration': {'imageConfigured': bool(settings.get('siliconflow', {}).get('imageModelRef')),
                                           'transcriptionConfigured': bool(settings.get('siliconflow', {}).get('audioModelRef'))},
                'transcription': 'SiliconFlow site-pinned API; WAV 16-bit PCM mono/stereo <=120s/4MiB' if settings.get('siliconflow', {}).get('audioModelRef') else 'NOT_CONFIGURED',
                'realModelVerified': 'See deployment acceptance receipt'}

    uvicorn.run(app, host='127.0.0.1', port=settings['port'], proxy_headers=True,
                forwarded_allow_ips='127.0.0.1', access_log=False)


if __name__ == '__main__':
    main()
