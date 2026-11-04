from pathlib import Path
import sys

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server.workbench import install_workbench_routes, module_source
from integration_mvp.app import create_app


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
