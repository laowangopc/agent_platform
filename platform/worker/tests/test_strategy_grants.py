"""Phase 4 slice 3: ranking runs only under a signed, approved, effective strategy grant from Core's registry."""
import base64
import copy
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from strategy_grant_support import KEY, signed_grant
from uap_worker import strategy_grants
from uap_worker.common import WorkerError, digest
from uap_worker.ranking import validate_config

CONFIG = json.loads((Path(__file__).resolve().parents[3] / 'resources/product-recommendation-20261112/strategy_config.json').read_text('utf-8'))
NOW = datetime(2026, 6, 1, tzinfo=timezone.utc)
OTHER_KEY = base64.b64encode(b'TEST_ONLY-not-the-deployment-key').decode()  # derived, no key literal


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setenv('UAP_STRATEGY_SIGNING_KEY', KEY)


def code(context, strategy_id='wealth-loan-ranking', now=NOW):
    with pytest.raises(WorkerError) as error:
        strategy_grants.verify(context, strategy_id, now=now)
    return error.value.code


def test_a_valid_grant_yields_its_configuration_and_a_proof():
    out = strategy_grants.verify({'tenantId': 't', 'strategyGrant': signed_grant(CONFIG)}, 'wealth-loan-ranking', now=NOW)
    assert out['config'] == CONFIG
    assert out['proof']['approvedBy'] == 'risk-reviewer' and out['proof']['strategyVersion'] == CONFIG['version'] and out['proof']['signatureVerified'] is True


def test_no_grant_means_no_ranking():
    assert code({'tenantId': 't'}) == 'STRATEGY_NOT_APPROVED'
    assert code({'tenantId': 't', 'strategyGrant': {}}) == 'STRATEGY_NOT_APPROVED'


def test_a_missing_or_malformed_key_refuses_rather_than_skipping_the_check(monkeypatch):
    for value in ['', 'not-base64!', 'c2hvcnQ=']:
        monkeypatch.setenv('UAP_STRATEGY_SIGNING_KEY', value)
        assert code({'tenantId': 't', 'strategyGrant': signed_grant(CONFIG)}) == 'STRATEGY_SIGNING_NOT_CONFIGURED'


def tampered(change):
    grant = signed_grant(CONFIG)
    change(grant)
    return {'tenantId': 't', 'strategyGrant': grant}


@pytest.mark.parametrize('change, expected', [
    (lambda g: g.update(signature='0' * 64), 'STRATEGY_SIGNATURE_INVALID'),
    (lambda g: g.update(claim=g['claim'].replace('risk-reviewer', 'strategy-author')), 'STRATEGY_SIGNATURE_INVALID'),
    (lambda g: g.update(signature=signed_grant(CONFIG, key=OTHER_KEY)['signature']), 'STRATEGY_SIGNATURE_INVALID'),
    (lambda g: g['config']['profiles']['wealth'].update(baseScore='99'), 'STRATEGY_GRANT_MISMATCH'),
    (lambda g: g.update(status='RETIRED'), 'STRATEGY_GRANT_MISMATCH'),
])
def test_any_tampering_is_refused(change, expected):
    assert code(tampered(lambda g: (g.update(config=copy.deepcopy(g['config'])), change(g)))) == expected


def test_a_grant_for_another_tenant_or_strategy_is_refused():
    assert code({'tenantId': 'other', 'strategyGrant': signed_grant(CONFIG)}) == 'STRATEGY_GRANT_MISMATCH'
    assert code({'tenantId': 't', 'strategyGrant': signed_grant(CONFIG)}, strategy_id='another-strategy') == 'STRATEGY_GRANT_MISMATCH'


def test_the_effective_period_is_enforced_with_an_exclusive_end():
    grant = signed_grant(CONFIG, effective_from='2026-06-01T00:00:00Z', effective_to='2026-07-01T00:00:00Z')
    context = {'tenantId': 't', 'strategyGrant': grant}
    assert strategy_grants.verify(context, 'wealth-loan-ranking', now=datetime(2026, 6, 1, tzinfo=timezone.utc))
    assert code(context, now=datetime(2026, 5, 31, 23, 59, tzinfo=timezone.utc)) == 'STRATEGY_NOT_EFFECTIVE'
    assert code(context, now=datetime(2026, 7, 1, tzinfo=timezone.utc)) == 'STRATEGY_NOT_EFFECTIVE'


def test_validate_config_accepts_the_shipped_strategy_and_returns_its_digest():
    assert validate_config(CONFIG) == digest(CONFIG)
    for broken in [{**CONFIG, 'extra': 1}, {**CONFIG, 'version': '2.0'}, {**CONFIG, 'profiles': {}}, {**CONFIG, 'rollout': {'percent': 101}},
                   {**CONFIG, 'profiles': {'wealth': {**CONFIG['profiles']['wealth'], 'components': [{'metric': 'marketing_priority', 'weight': '1', 'missing': 'zero'}]}}}]:
        with pytest.raises(WorkerError):
            validate_config(broken)


def test_the_validate_endpoint_stores_nothing_and_requires_the_service_token(monkeypatch, tmp_path):
    from uap_worker.app import app
    monkeypatch.setenv('UAP_SERVICE_TOKEN', 'test-service-token-only')
    monkeypatch.setenv('UAP_WORKER_DATA', str(tmp_path))
    client = TestClient(app)
    assert client.post('/strategies/validate', json={'config': CONFIG}).status_code in {401, 403}
    ok = client.post('/strategies/validate', json={'config': CONFIG}, headers={'X-UAP-Service-Token': 'test-service-token-only'})
    assert ok.status_code == 200 and ok.json() == {'valid': True, 'configDigest': digest(CONFIG), 'strategyId': CONFIG['id'], 'version': CONFIG['version']}
    bad = client.post('/strategies/validate', json={'config': {**CONFIG, 'rollout': {'percent': 101}}}, headers={'X-UAP-Service-Token': 'test-service-token-only'})
    assert bad.status_code == 422 and bad.json()['code'] == 'STRATEGY_ROLLOUT_INVALID'
    assert list(tmp_path.iterdir()) == []
