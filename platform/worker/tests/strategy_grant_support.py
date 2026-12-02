"""Build a strategy grant the way Core's StrategyRegistryService does (canonical claim, HMAC-SHA256), for Worker tests."""
import base64
import hashlib
import hmac
import json

from uap_worker.common import digest

KEY = base64.b64encode(b'TEST_ONLY-strategy-signing-key-0').decode()  # TEST_ONLY, 32 bytes


def signed_grant(config, tenant='t', effective_from='2026-01-01T00:00:00Z', effective_to=None, key=KEY, **claim_overrides):
    claim = {'protocol': 'uap.strategy-grant/1', 'tenantId': tenant, 'strategyId': config['id'], 'strategyVersion': config['version'],
             'configDigest': digest(config), 'owner': 'strategy-author', 'effectiveFrom': effective_from, 'effectiveTo': effective_to,
             'rollbackTo': None, 'submittedBy': 'strategy-author', 'approvedBy': 'risk-reviewer', 'approvedAt': '2026-01-01T00:00:00Z', **claim_overrides}
    text = json.dumps(claim, sort_keys=True, separators=(',', ':'), ensure_ascii=False)  # Core: Jackson with ORDER_MAP_ENTRIES_BY_KEYS
    signature = hmac.new(base64.b64decode(key), text.encode('utf-8'), hashlib.sha256).hexdigest()
    return {'claim': text, 'signature': signature, 'config': config, 'status': 'APPROVED', 'activationId': 'activation-1', 'activationOperation': 'ACTIVATE'}
