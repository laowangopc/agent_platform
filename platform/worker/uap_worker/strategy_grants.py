"""Verify the signed ranking-strategy grant Core puts into a run (refactor phase 4, slice 3).

Core's strategy registry signs a canonical claim with Ed25519 when an independent reviewer approves a strategy
version and passes the active version to each run as `strategyGrant`. The Worker holds only the public key
(UAP_STRATEGY_VERIFY_KEY); the private seed stays with Core. Grants signed before 2026-12-21 with HMAC-SHA256
(protocol uap.strategy-grant/1) are refused: the version has to be registered and approved again. After a key
rotation the previous public keys stay trusted while listed in UAP_STRATEGY_RETIRED_VERIFY_KEYS; a grant whose
keyId names neither the current nor a retired key is refused with STRATEGY_KEY_RETIRED.
Ranking refuses to run unless the grant is present, correctly signed, issued for this tenant and this
package's strategy, carries the configuration the claim names, and is inside its effective period.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
from datetime import datetime, timezone

from .bank_data import instant
from . import ed25519
from .common import WorkerError, digest

PROTOCOL = 'uap.strategy-grant/2'
LEGACY_PROTOCOL = 'uap.strategy-grant/1'
ALGORITHM = 'Ed25519'


def verify_key() -> bytes:
    try:
        key = base64.b64decode(os.getenv('UAP_STRATEGY_VERIFY_KEY', '').strip(), validate=True)
    except (binascii.Error, ValueError):
        key = b''
    if len(key) != 32:
        raise WorkerError('STRATEGY_SIGNING_NOT_CONFIGURED', 'UAP_STRATEGY_VERIFY_KEY must encode the 32-byte Ed25519 public key; ranking is refused without it', 503)
    return key


def retired_keys() -> dict[str, bytes]:
    """keyId -> public key for the keys a rotation retired and the deployment still trusts."""
    out = {}
    for item in os.getenv('UAP_STRATEGY_RETIRED_VERIFY_KEYS', '').split(','):
        if not item.strip():
            continue
        try:
            key = base64.b64decode(item.strip(), validate=True)
        except (binascii.Error, ValueError):
            key = b''
        if len(key) != 32:
            raise WorkerError('STRATEGY_SIGNING_NOT_CONFIGURED', 'UAP_STRATEGY_RETIRED_VERIFY_KEYS entries must be Base64-encoded 32-byte Ed25519 public keys', 503)
        out[ed25519.key_id(key)] = key
    return out


def _signature(text: str) -> bytes:
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        return b''


def verify(context: dict, strategy_id: str, now: datetime | None = None) -> dict:
    """Return {'config', 'proof'} for a valid grant, otherwise raise. Never falls back to the package's own configuration."""
    grant = context.get('strategyGrant')
    if not isinstance(grant, dict) or not grant:
        raise WorkerError('STRATEGY_NOT_APPROVED', '排序策略尚未经独立审批并启用，禁止排序', 403)
    key = verify_key()
    claim, signature = grant.get('claim'), grant.get('signature')
    if not isinstance(claim, str) or not isinstance(signature, str):
        raise WorkerError('STRATEGY_SIGNATURE_INVALID', '策略授权缺少签名内容', 409)
    try:
        statement = json.loads(claim)
    except ValueError:
        statement = None
    if not isinstance(statement, dict):
        raise WorkerError('STRATEGY_SIGNATURE_INVALID', '策略授权内容无法解析', 409)
    if statement.get('protocol') == LEGACY_PROTOCOL:
        raise WorkerError('STRATEGY_SIGNATURE_LEGACY', '该策略版本是旧的 HMAC 签名，请登记新版本并重新审批', 409)
    retired = retired_keys()
    key_id = statement.get('keyId')
    if key_id == ed25519.key_id(key):
        key_status = 'current'
    elif isinstance(key_id, str) and key_id in retired:
        key, key_status = retired[key_id], 'retired'
    else:
        raise WorkerError('STRATEGY_KEY_RETIRED', '策略授权的签名密钥已不在信任范围（过渡期已结束），请登记新版本并重新审批', 409)
    if statement.get('alg') != ALGORITHM or not ed25519.verify(key, claim.encode('utf-8'), _signature(signature)):
        raise WorkerError('STRATEGY_SIGNATURE_INVALID', '策略授权签名无效', 409)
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
             'claimDigest': hashlib.sha256(claim.encode('utf-8')).hexdigest(), 'signatureAlgorithm': ALGORITHM,
             'keyId': key_id, 'keyStatus': key_status, 'signatureVerified': True}
    return {'config': config, 'proof': proof}
