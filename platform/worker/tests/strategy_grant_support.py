"""Build a strategy grant the way Core's StrategyRegistryService does (canonical claim, Ed25519), for Worker tests.

The Worker itself never signs; this test-only signer follows RFC 8032 section 5.1.6 on top of the Worker's verifier.
"""
import base64
import hashlib
import json

from uap_worker import ed25519
from uap_worker.common import digest

SEED = hashlib.sha256(b'TEST_ONLY-strategy-signing-seed').digest()  # TEST_ONLY, derived, no key literal
OTHER_SEED = hashlib.sha256(b'TEST_ONLY-not-the-deployment-seed').digest()
PUBLIC = ed25519.public_key(SEED)
KEY = base64.b64encode(PUBLIC).decode()  # what UAP_STRATEGY_VERIFY_KEY holds


def sign(seed: bytes, message: bytes) -> bytes:
    h = hashlib.sha512(seed).digest()
    a = int.from_bytes(h[:32], 'little')
    a &= (1 << 254) - 8
    a |= 1 << 254
    public = ed25519.public_key(seed)
    r = int.from_bytes(hashlib.sha512(h[32:] + message).digest(), 'little') % ed25519.L
    big_r = ed25519._compress(ed25519._mul(r, ed25519.G))
    k = int.from_bytes(hashlib.sha512(big_r + public + message).digest(), 'little') % ed25519.L
    return big_r + int.to_bytes((r + k * a) % ed25519.L, 32, 'little')


def signed_grant(config, tenant='t', effective_from='2026-01-01T00:00:00Z', effective_to=None, seed=SEED, **claim_overrides):
    claim = {'protocol': 'uap.strategy-grant/2', 'alg': 'Ed25519', 'keyId': ed25519.key_id(PUBLIC), 'tenantId': tenant,
             'strategyId': config['id'], 'strategyVersion': config['version'],
             'configDigest': digest(config), 'owner': 'strategy-author', 'effectiveFrom': effective_from, 'effectiveTo': effective_to,
             'rollbackTo': None, 'submittedBy': 'strategy-author', 'approvedBy': 'risk-reviewer', 'approvedAt': '2026-01-01T00:00:00Z', **claim_overrides}
    text = json.dumps(claim, sort_keys=True, separators=(',', ':'), ensure_ascii=False)  # Core: Jackson with ORDER_MAP_ENTRIES_BY_KEYS
    signature = base64.b64encode(sign(seed, text.encode('utf-8'))).decode()
    return {'claim': text, 'signature': signature, 'config': config, 'status': 'APPROVED', 'activationId': 'activation-1', 'activationOperation': 'ACTIVATE'}
