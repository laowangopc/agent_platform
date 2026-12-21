"""Phase 4 slice 3: ranking runs only under a signed, approved, effective strategy grant from Core's registry."""
import base64
import copy
import hashlib
import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from strategy_grant_support import KEY, OTHER_SEED, PUBLIC, SEED, sign, signed_grant
from uap_worker import ed25519, strategy_grants
from uap_worker.common import WorkerError, digest
from uap_worker.ranking import validate_config

CONFIG = json.loads((Path(__file__).resolve().parents[3] / 'resources/product-recommendation-20261112/strategy_config.json').read_text('utf-8'))
NOW = datetime(2026, 6, 1, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setenv('UAP_STRATEGY_VERIFY_KEY', KEY)
    monkeypatch.delenv('UAP_STRATEGY_RETIRED_VERIFY_KEYS', raising=False)


def code(context, strategy_id='wealth-loan-ranking', now=NOW):
    with pytest.raises(WorkerError) as error:
        strategy_grants.verify(context, strategy_id, now=now)
    return error.value.code


def test_a_valid_grant_yields_its_configuration_and_a_proof():
    out = strategy_grants.verify({'tenantId': 't', 'strategyGrant': signed_grant(CONFIG)}, 'wealth-loan-ranking', now=NOW)
    assert out['config'] == CONFIG
    assert out['proof']['approvedBy'] == 'risk-reviewer' and out['proof']['strategyVersion'] == CONFIG['version'] and out['proof']['signatureVerified'] is True
    assert out['proof']['signatureAlgorithm'] == 'Ed25519' and out['proof']['keyId'] == ed25519.key_id(PUBLIC)


def test_no_grant_means_no_ranking():
    assert code({'tenantId': 't'}) == 'STRATEGY_NOT_APPROVED'
    assert code({'tenantId': 't', 'strategyGrant': {}}) == 'STRATEGY_NOT_APPROVED'


def test_a_missing_or_malformed_key_refuses_rather_than_skipping_the_check(monkeypatch):
    monkeypatch.delenv('UAP_STRATEGY_VERIFY_KEY')
    monkeypatch.setenv('UAP_STRATEGY_SIGNING_KEY', base64.b64encode(SEED).decode())  # the private seed is not accepted in its place
    assert code({'tenantId': 't', 'strategyGrant': signed_grant(CONFIG)}) == 'STRATEGY_SIGNING_NOT_CONFIGURED'
    for value in ['', 'not-base64!', 'c2hvcnQ=']:
        monkeypatch.setenv('UAP_STRATEGY_VERIFY_KEY', value)
        assert code({'tenantId': 't', 'strategyGrant': signed_grant(CONFIG)}) == 'STRATEGY_SIGNING_NOT_CONFIGURED'


def tampered(change):
    grant = signed_grant(CONFIG)
    change(grant)
    return {'tenantId': 't', 'strategyGrant': grant}


@pytest.mark.parametrize('change, expected', [
    (lambda g: g.update(signature='0' * 64), 'STRATEGY_SIGNATURE_INVALID'),
    (lambda g: g.update(signature='not base64!'), 'STRATEGY_SIGNATURE_INVALID'),
    (lambda g: g.update(claim='not json'), 'STRATEGY_SIGNATURE_INVALID'),
    (lambda g: g.update(claim=g['claim'].replace('risk-reviewer', 'strategy-author')), 'STRATEGY_SIGNATURE_INVALID'),
    (lambda g: g.update(signature=signed_grant(CONFIG, seed=OTHER_SEED)['signature']), 'STRATEGY_SIGNATURE_INVALID'),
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


def test_the_seed_must_not_be_needed_and_a_wrong_key_id_is_refused(monkeypatch):
    other = base64.b64encode(ed25519.public_key(OTHER_SEED)).decode()
    monkeypatch.setenv('UAP_STRATEGY_VERIFY_KEY', other)  # a rotated key without a transition: the grant names the old keyId
    assert code({'tenantId': 't', 'strategyGrant': signed_grant(CONFIG)}) == 'STRATEGY_KEY_RETIRED'
    grant = signed_grant(CONFIG, keyId=ed25519.key_id(ed25519.public_key(OTHER_SEED)))  # right keyId label, wrong signer
    assert code({'tenantId': 't', 'strategyGrant': grant}) == 'STRATEGY_SIGNATURE_INVALID'


def test_a_legacy_hmac_grant_is_refused_and_named():
    legacy = signed_grant(CONFIG, protocol='uap.strategy-grant/1')
    assert code({'tenantId': 't', 'strategyGrant': legacy}) == 'STRATEGY_SIGNATURE_LEGACY'


def test_the_verifier_matches_rfc_8032_test_vectors():
    # RFC 8032 section 7.1, TEST 1 and TEST 2: public key, message, signature (public data only).
    vectors = [('d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a', '',
                'e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b'),
               ('3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c', '72',
                '92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00')]
    for public, message, signature in vectors:
        public, message, signature = bytes.fromhex(public), bytes.fromhex(message), bytes.fromhex(signature)
        assert ed25519.verify(public, message, signature)
        assert not ed25519.verify(public, message + b'x', signature)
        assert not ed25519.verify(public, message, signature[:63] + bytes([signature[63] ^ 1]))
    assert not ed25519.verify(b'short', b'', bytes(64))


def test_derivation_and_signatures_agree_with_openssl(tmp_path):
    openssl = shutil.which('openssl')
    assert openssl, 'openssl is part of the CI image and of the documented offline check'
    pkcs8 = bytes.fromhex('302e020100300506032b657004220420') + SEED
    (tmp_path / 'key.der').write_bytes(pkcs8)
    run = lambda *argv: subprocess.run([openssl, *argv], check=True, capture_output=True).stdout
    spki = run('pkey', '-inform', 'DER', '-in', str(tmp_path / 'key.der'), '-pubout', '-outform', 'DER')
    assert spki == ed25519.SPKI_PREFIX + PUBLIC
    (tmp_path / 'pub.pem').write_text(ed25519.public_pem(PUBLIC), encoding='ascii')
    grant = signed_grant(CONFIG)
    (tmp_path / 'claim.txt').write_bytes(grant['claim'].encode('utf-8'))
    (tmp_path / 'sig.bin').write_bytes(base64.b64decode(grant['signature']))
    out = run('pkeyutl', '-verify', '-pubin', '-inkey', str(tmp_path / 'pub.pem'), '-rawin', '-in', str(tmp_path / 'claim.txt'), '-sigfile', str(tmp_path / 'sig.bin'))
    assert b'Signature Verified Successfully' in out
    openssl_signature = run('pkeyutl', '-sign', '-inkey', str(tmp_path / 'key.der'), '-keyform', 'DER', '-rawin', '-in', str(tmp_path / 'claim.txt'))
    assert openssl_signature == sign(SEED, grant['claim'].encode('utf-8'))  # Ed25519 is deterministic


def test_the_delivery_bundle_copy_is_identical():
    worker = Path(ed25519.__file__).read_bytes()
    bundle = (Path(__file__).resolve().parents[2] / 'scripts' / 'ed25519_stdlib.py').read_bytes()
    assert hashlib.sha256(worker).hexdigest() == hashlib.sha256(bundle).hexdigest()


def test_after_a_rotation_the_retired_key_is_trusted_until_it_is_removed(monkeypatch):
    monkeypatch.setenv('UAP_STRATEGY_VERIFY_KEY', base64.b64encode(ed25519.public_key(OTHER_SEED)).decode())  # the new key
    monkeypatch.setenv('UAP_STRATEGY_RETIRED_VERIFY_KEYS', ' ' + KEY + ' ,')  # the old one, during the transition
    out = strategy_grants.verify({'tenantId': 't', 'strategyGrant': signed_grant(CONFIG)}, 'wealth-loan-ranking', now=NOW)
    assert out['proof']['keyStatus'] == 'retired' and out['proof']['keyId'] == ed25519.key_id(PUBLIC)
    current = signed_grant(CONFIG, seed=OTHER_SEED, keyId=ed25519.key_id(ed25519.public_key(OTHER_SEED)))
    assert strategy_grants.verify({'tenantId': 't', 'strategyGrant': current}, 'wealth-loan-ranking', now=NOW)['proof']['keyStatus'] == 'current'
    forged = signed_grant(CONFIG, seed=OTHER_SEED)  # names the retired keyId, signed by another key
    assert code({'tenantId': 't', 'strategyGrant': forged}) == 'STRATEGY_SIGNATURE_INVALID'
    monkeypatch.setenv('UAP_STRATEGY_RETIRED_VERIFY_KEYS', '')  # the transition ends
    assert code({'tenantId': 't', 'strategyGrant': signed_grant(CONFIG)}) == 'STRATEGY_KEY_RETIRED'


@pytest.mark.parametrize('value', ['not-base64!', 'c2hvcnQ=', KEY + ',c2hvcnQ='])
def test_a_malformed_retired_key_list_refuses_rather_than_ignoring_entries(monkeypatch, value):
    monkeypatch.setenv('UAP_STRATEGY_RETIRED_VERIFY_KEYS', value)
    assert code({'tenantId': 't', 'strategyGrant': signed_grant(CONFIG)}) == 'STRATEGY_SIGNING_NOT_CONFIGURED'
