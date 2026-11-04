"""Fail-closed Action preconditions evaluated by the actual FEEL service."""
from __future__ import annotations

import os
import httpx
from .common import WorkerError


def validate_policy(policy: object) -> dict:
    if policy is None:
        return {}
    if not isinstance(policy, dict) or set(policy) - {'preconditions'}:
        raise WorkerError('ACTION_POLICY_UNSUPPORTED', 'Action policy supports only explicit preconditions; compensation must use an explicit workflow', 422)
    conditions = policy.get('preconditions', [])
    if not isinstance(conditions, list) or len(conditions) > 32:
        raise WorkerError('ACTION_POLICY_INVALID', 'Action supports at most 32 FEEL preconditions', 422)
    seen = set()
    for condition in conditions:
        if not isinstance(condition, dict) or set(condition) - {'id', 'expression'} or not isinstance(condition.get('id'), str) or not condition['id'] or condition['id'] in seen or not isinstance(condition.get('expression'), str) or not 1 <= len(condition['expression']) <= 16000:
            raise WorkerError('ACTION_POLICY_INVALID', 'Each precondition requires a unique id and bounded FEEL expression', 422)
        seen.add(condition['id'])
    return policy


async def evaluate(policy: dict, arguments: dict, target: dict, context: dict) -> list:
    conditions = validate_policy(policy).get('preconditions', [])
    if not conditions:
        return []
    base, token = os.getenv('UAP_SEMANTIC_BASE_URL', '').rstrip('/'), os.getenv('UAP_SERVICE_TOKEN')
    if not base or not token:
        raise WorkerError('ACTION_PRECONDITION_UNAVAILABLE', 'FEEL service is required for Action preconditions', 503)
    try:
        async with httpx.AsyncClient(timeout=30, trust_env=False, follow_redirects=False) as client:
            response = await client.post(f'{base}/decide', headers={'X-UAP-Service-Token': token}, json={'rules': [{'id': c['id'], 'name': c['id'], 'expression': c['expression'], 'inputs': {}} for c in conditions], 'inputs': {'inputs': arguments, 'target': target, 'snapshotId': context.get('snapshotId')}})
            response.raise_for_status()
            decisions = response.json().get('decisions', [])
    except (httpx.HTTPError, ValueError) as exc:
        raise WorkerError('ACTION_PRECONDITION_UNAVAILABLE', 'FEEL precondition evaluation failed; no write was attempted', 503) from exc
    by_id = {d.get('id'): d for d in decisions if isinstance(d, dict)}
    if len(decisions) != len(conditions) or any(by_id.get(c['id'], {}).get('value') is not True or by_id.get(c['id'], {}).get('status') != 'pass' for c in conditions):
        raise WorkerError('ACTION_PRECONDITION_DENIED', 'Action precondition is false, unknown, or missing; no write was attempted', 403)
    return decisions
