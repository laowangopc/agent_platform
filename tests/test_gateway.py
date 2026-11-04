import json
from pathlib import Path
import sys

from fastapi.testclient import TestClient
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server.gateway import application


def test_unregistered_host_and_cross_origin_are_rejected_before_upstream():
    with TestClient(application({'routes': {'agent.yitong.test': 'http://127.0.0.1:1'}}), base_url='https://agent.yitong.test:8443') as client:
        assert client.post('/api/write', headers={'Origin': 'https://loan.yitong.test:8443'}).status_code == 403
        assert client.get('/', headers={'Host': 'unknown.yitong.test'}).status_code == 421


@pytest.mark.parametrize('routes', [{'a.test': 'http://remote:8080'}, {'*': 'http://127.0.0.1:1'}])
def test_gateway_targets_are_not_arbitrary_or_wildcard(routes):
    with pytest.raises(ValueError): application({'routes': routes})
