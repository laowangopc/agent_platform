from __future__ import annotations
import os
import httpx
from .common import WorkerError


async def reauthorize(context: dict) -> dict:
    if not all(context.get(k) for k in ('tenantId', 'subject', 'runId')):
        raise WorkerError('IDENTITY_REQUIRED', 'Authenticated execution identity and run are required', 403)
    base = os.getenv('UAP_CORE_BASE_URL', '').rstrip('/')
    if not base:
        if os.getenv('UAP_LOCAL_MODE', 'false').lower() == 'true':
            return {'allowed': True, 'policyRevision': 'explicit-local-mode'}
        raise WorkerError('AUTHORIZATION_CALLBACK_REQUIRED', 'Configure UAP_CORE_BASE_URL for current permission verification', 503)
    token = os.getenv('UAP_SERVICE_TOKEN')
    if not token:
        raise WorkerError('SERVICE_TOKEN_NOT_CONFIGURED', 'Execution authorization service token is missing', 503)
    try:
        async with httpx.AsyncClient(timeout=8, follow_redirects=False, trust_env=False) as client:
            response = await client.post(f"{base}/api/internal/executions/{context['runId']}/authorize", headers={'X-UAP-Service-Token': token}, json={k: context.get(k) for k in ('tenantId', 'subject', 'roles', 'packageId', 'version', 'snapshotId', 'operation', 'capabilityId', 'effect', 'resource', 'environmentId', 'appId', 'deploymentRevision', 'argumentsDigest', 'arguments', 'idempotencyKey', 'businessSubject')})
            response.raise_for_status()
            decision = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise WorkerError('AUTHORIZATION_UNAVAILABLE', 'Current permission could not be verified; execution denied', 503) from exc
    if decision.get('allowed') is not True:
        from .telemetry import AUTHORIZATION_DENIED
        AUTHORIZATION_DENIED.inc()
        raise WorkerError('AUTHORIZATION_REVOKED', 'Current execution permission is revoked or expired', 403)
    result = {'allowed': True, 'policyRevision': decision.get('policyRevision')}
    if decision.get('approvalPolicy') == 'automatic' and decision.get('automaticGrantVerified') is True:
        result.update(approvalPolicy='automatic', automaticGrantVerified=True)
    for key in ('environmentId', 'appId', 'deploymentRevision', 'sourceMode', 'sources', 'changeRequestVerified', 'changeRequestId', 'templateDigest', 'approvalDigest', 'approvalState', 'roles', 'domainOperation', 'assemblyManifest', 'resolvedDomainProfiles', 'resolvedSemanticMappings'):
        if key in decision:
            result[key] = decision[key]
    return result
