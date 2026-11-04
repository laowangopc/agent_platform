import sys
from pathlib import Path

import httpx
import pytest

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'platform/worker'))
from integration_mvp.app import create_app

ADMIN = 'TEST_ONLY-server-admin-' + 'a' * 40


@pytest.mark.asyncio
async def test_remote_host_is_explicitly_configured(tmp_path):
    app = create_app(tmp_path / 'runtime', ADMIN, allowed_hosts=['192.168.0.76'])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='https://192.168.0.76:8443') as client:
        assert (await client.get('/health')).status_code == 200
        assert (await client.get('/api/admin/overview')).status_code == 401
        assert (await client.get('/api/admin/overview', headers={'Authorization': 'Bearer ' + ADMIN})).status_code == 200


@pytest.mark.asyncio
async def test_default_stays_local_and_rejects_unconfigured_hosts(tmp_path):
    app = create_app(tmp_path / 'runtime', ADMIN)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='https://unexpected.invalid') as client:
        assert (await client.get('/health')).status_code == 403


@pytest.mark.parametrize('hosts', [['*'], ['https://192.168.0.76'], ['192.168.0.76:8443'], '192.168.0.76'])
def test_host_configuration_cannot_enable_wildcards_or_malformed_origins(tmp_path, hosts):
    with pytest.raises(ValueError):
        create_app(tmp_path / 'runtime', ADMIN, allowed_hosts=hosts)
