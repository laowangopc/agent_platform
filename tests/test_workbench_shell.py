from pathlib import Path
import sys

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server.workbench import install_workbench_routes, module_source
from integration_mvp.app import create_app


def test_configured_management_code_preserves_api_token_and_business_boundary(tmp_path):
    administrator_token = 'TEST_ONLY-' + 'a' * 40
    access_code = 'test-access-code'
    app = create_app(tmp_path / 'data', administrator_token)
    install_workbench_routes(app, access_code=access_code, admin_token=administrator_token)
    with TestClient(app) as client:
        for value in (access_code, administrator_token):
            response = client.get('/api/admin/overview', headers={'Authorization': 'Bearer ' + value})
            assert response.status_code == 200
            assert access_code not in response.text and administrator_token not in response.text
        for value in ('wrong-code', '', access_code + ' extra'):
            assert client.get('/api/admin/overview', headers={'Authorization': 'Bearer ' + value}).status_code == 401
        assert client.get('/api/open/v1/me', headers={'Authorization': 'Bearer ' + access_code}).status_code == 401
        assert client.get('/api/admin/overview', headers=[('Authorization', 'Bearer ' + access_code),
                                                       ('Authorization', 'Bearer wrong-code')]).status_code == 401
        for path in ('/', '/workbench/shell.js', '/workbench/module.js'):
            response = client.get(path)
            assert access_code not in response.text and administrator_token not in response.text


def test_short_management_code_works_without_weakening_api_token_requirement(tmp_path):
    import pytest
    with pytest.raises(ValueError, match='at least 32'):
        create_app(tmp_path / 'invalid', '654321')
    administrator_token = 'TEST_ONLY-' + 'b' * 40
    app = create_app(tmp_path / 'data', administrator_token)
    install_workbench_routes(app, access_code='654321', admin_token=administrator_token)
    with TestClient(app) as client:
        assert client.get('/api/admin/overview', headers={'Authorization': 'Bearer 654321'}).status_code == 200


def test_existing_workbench_is_assembled_without_evaluator(tmp_path):
    app = create_app(tmp_path / 'data', 'TEST_ONLY-' + 'a' * 40)
    install_workbench_routes(app)
    with TestClient(app) as client:
        home = client.get('/')
        assert '管理员访问码' in home.text and 'id="workspace"' in home.text
        module = client.get('/workbench/module.js')
        assert module.status_code == 200 and 'export function mountWorkbench' in module.text
        assert 'renderAssets' in module.text and '可见推理' in module.text
        script = client.get('/workbench/shell.js').text
        assert 'sessionStorage' not in script and 'localStorage' not in script and 'new Function' not in script
        assert "headers.set('Authorization'" in script
        assert client.get('/api/admin/overview').status_code == 401
