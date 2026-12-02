"""Verify the signed ranking-strategy grant Core puts into a run (refactor phase 4, slice 3).

Core's strategy registry signs a canonical claim when an independent reviewer approves a strategy version
(HMAC-SHA256 under UAP_STRATEGY_SIGNING_KEY) and passes the active version to each run as `strategyGrant`.
Ranking refuses to run unless the grant is present, correctly signed, issued for this tenant and this
package's strategy, carries the configuration the claim names, and is inside its effective period.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from datetime import datetime, timezone

from .bank_data import instant
from .common import WorkerError, digest

PROTOCOL = 'uap.strategy-grant/1'


def signing_key() -> bytes:
    try:
        key = base64.b64decode(os.getenv('UAP_STRATEGY_SIGNING_KEY', '').strip(), validate=True)
    except Exception:
        key = b''
    if len(key) != 32:
        raise WorkerError('STRATEGY_SIGNING_NOT_CONFIGURED', 'UAP_STRATEGY_SIGNING_KEY must encode 32 bytes; ranking is refused without it', 503)
    return key


def verify(context: dict, strategy_id: str, now: datetime | None = None) -> dict:
    """Return {'config', 'proof'} for a valid grant, otherwise raise. Never falls back to the package's own configuration."""
    grant = context.get('strategyGrant')
    if not isinstance(grant, dict) or not grant:
        raise WorkerError('STRATEGY_NOT_APPROVED', '排序策略尚未经独立审批并启用，禁止排序', 403)
    key = signing_key()
    claim, signature = grant.get('claim'), grant.get('signature')
    if not isinstance(claim, str) or not isinstance(signature, str):
        raise WorkerError('STRATEGY_SIGNATURE_INVALID', '策略授权缺少签名内容', 409)
    expected = hmac.new(key, claim.encode('utf-8'), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise WorkerError('STRATEGY_SIGNATURE_INVALID', '策略授权签名无效', 409)
    statement = json.loads(claim)
    config = grant.get('config')
    if (statement.get('protocol') != PROTOCOL or statement.get('tenantId') != context.get('tenantId') or statement.get('strategyId') != strategy_id
            or grant.get('status') != 'APPROVED' or not isinstance(config, dict) or digest(config) != statement.get('configDigest')
            or config.get('id') != strategy_id or config.get('version') != statement.get('strategyVersion')):
        raise WorkerError('STRATEGY_GRANT_MISMATCH', '策略授权与本租户、本包策略或其配置不一致', 409)
    now = now or datetime.now(timezone.utc)
    start, end = instant(statement.get('effectiveFrom')), instant(statement.get('effectiveTo'))
    if start is None or now < start or (end is not None and now >= end):
        raise WorkerError('STRATEGY_NOT_EFFECTIVE', '排序策略不在生效期内', 409)
    proof = {'strategyVersion': statement['strategyVersion'], 'owner': statement.get('owner'), 'approvedBy': statement.get('approvedBy'),
             'approvedAt': statement.get('approvedAt'), 'effectiveFrom': statement.get('effectiveFrom'), 'effectiveTo': statement.get('effectiveTo'),
             'activationId': grant.get('activationId'), 'activationOperation': grant.get('activationOperation'),
             'claimDigest': hashlib.sha256(claim.encode('utf-8')).hexdigest(), 'signatureVerified': True}
    return {'config': config, 'proof': proof}
