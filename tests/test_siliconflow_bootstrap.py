import json

from fastapi.testclient import TestClient

from integration_mvp.app import create_app
from integration_mvp.media_api import install_media_routes
from integration_mvp.network import validate_profile
from server.siliconflow_bootstrap import install_siliconflow_assets
from server.product_app import install_media_management


ADMIN = 'TEST_ONLY_admin_' + ('a' * 36)
TOKEN = 'TEST_ONLY_product_media_' + ('b' * 36)


def configured_app(tmp_path):
    app = create_app(tmp_path / 'data', ADMIN)
    store = app.state.store
    credential = store.put_credential('product-owner-token', {
        'purpose': 'platform', 'allowedTarget': 'http://testserver'
    }, TOKEN)
    store.put_asset('caller', 'product-studio', {
        'credentialRef': {'id': credential['id'], 'version': credential['version']},
        'agents': ['product-requirements-agent'],
        'capabilities': ['agent:chat', 'agent:chat/report'],
        'mediaCapabilities': [],
    })
    store.set_asset_status('caller', 'product-studio', '1', 'AVAILABLE')
    private = tmp_path / 'private'
    private.mkdir()
    (private / 'siliconflow-api-key.txt').write_text('TEST_ONLY_international_key', encoding='utf-8')
    (private / 'siliconflow-cn-api-key.txt').write_text('TEST_ONLY_mainland_key', encoding='utf-8')
    return app, private


def test_bootstrap_references_are_loaded_by_media_routes_and_restart_is_idempotent(tmp_path):
    app, private = configured_app(tmp_path)
    store = app.state.store

    first = install_siliconflow_assets(store, private)
    second = install_siliconflow_assets(store, private)

    assert first['references'] == second['references']
    assert first['models'] == second['models']
    assert first['callerScopeUpdated'] is True
    assert second['callerScopeUpdated'] is False
    assert len([item for item in store.list_assets('model') if item['id'] == 'siliconflow-image-com']) == 1
    assert len([item for item in store.list_assets('model') if item['id'] == 'siliconflow-audio-cn']) == 1
    assert len([item for item in store.list_credentials() if item['id'] in {
        'siliconflow-image', 'siliconflow-audio'
    }]) == 2

    settings = {'siliconflow': first['references']}
    install_media_routes(app, settings)
    with TestClient(app) as client:
        response = client.get('/api/open/v1/media/capabilities', headers={'Authorization': 'Bearer ' + TOKEN})
        assert response.status_code == 200
        assert response.json()['imageConfigured'] is True
        assert response.json()['audioConfigured'] is True
        assert set(response.json()['permissions']) == {'images:generate', 'audio:transcribe'}
    store.close()


def test_bootstrap_records_site_pinned_targets_without_inline_keys(tmp_path):
    app, private = configured_app(tmp_path)
    result = install_siliconflow_assets(app.state.store, private)
    assets = {item['id']: item for item in app.state.store.list_assets('model')}
    credentials = app.state.store.list_credentials()

    assert assets['siliconflow-image-com']['config']['baseUrl'] == 'https://api.siliconflow.com/v1'
    assert assets['siliconflow-audio-cn']['config']['baseUrl'] == 'https://api.siliconflow.cn/v1'
    assert assets['siliconflow-image-com']['config']['credentialRef']['id'] == 'siliconflow-image'
    assert assets['siliconflow-audio-cn']['config']['credentialRef']['id'] == 'siliconflow-audio'
    assert all('secret' not in item['config'] and 'apiKey' not in item['config'] for item in assets.values())
    assert len(credentials) == 3
    assert result['references']['imageModelRef']['id'] == 'siliconflow-image-com'
    assert result['references']['audioModelRef']['id'] == 'siliconflow-audio-cn'
    for network in app.state.store.list_assets('network'):
        validate_profile(network['config'])
    app.state.store.close()


def test_media_bindings_require_admin_and_persist_validated_references(tmp_path):
    app, private = configured_app(tmp_path)
    references = install_siliconflow_assets(app.state.store, private)['references']
    settings = {}
    install_media_management(app, settings, private)
    initial = dict(settings)
    with TestClient(app) as client:
        assert client.get('/api/admin/product-studio/media').status_code == 401
        assert client.put('/api/admin/product-studio/media', json=references).status_code == 401
        assert client.put('/api/admin/product-studio/media', headers={'Authorization': 'Bearer ' + TOKEN}, json=references).status_code == 401
        assert settings == initial
        response = client.put('/api/admin/product-studio/media', headers={'Authorization': 'Bearer ' + ADMIN}, json=references)
        assert response.status_code == 200
        assert response.json()['imageConfigured'] is True
        assert response.json()['audioConfigured'] is True
        assert settings['siliconflow'] == references
        assert app.state.store.get_workspace_policy('siliconflow') == references
        wrong = {'imageModelRef': references['audioModelRef']}
        rejected = client.put('/api/admin/product-studio/media', headers={'Authorization': 'Bearer ' + ADMIN}, json=wrong)
        assert rejected.status_code == 409
        assert settings['siliconflow'] == references
    app.state.store.close()
    restarted_settings = {}
    restarted = create_app(tmp_path / 'data', ADMIN)
    install_media_management(restarted, restarted_settings, private)
    assert restarted_settings['siliconflow'] == references
    restarted.state.store.close()
