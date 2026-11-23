"""Authenticated internal Temporal bridge. Tenant-qualified IDs prevent cross-tenant handles."""
from __future__ import annotations

import os

from temporalio.client import Client, WorkflowExecutionStatus
from temporalio.exceptions import WorkflowAlreadyStartedError

from .authorization import reauthorize
from .common import WorkerError, digest
from .storage_crypto import temporal_data_converter
from .workflow_engine import DomainWorkflow


async def client() -> Client:
    address = os.getenv('UAP_TEMPORAL_ADDRESS')
    if not address:
        raise WorkerError('TEMPORAL_NOT_CONFIGURED', 'A real Temporal service is required; no process-memory workflow fallback', 503)
    converter = temporal_data_converter()
    try:
        from . import telemetry
        return await Client.connect(address, namespace=os.getenv('UAP_TEMPORAL_NAMESPACE', 'default'), data_converter=converter,
                                    interceptors=telemetry.temporal_interceptors())
    except Exception as exc:
        raise WorkerError('TEMPORAL_UNAVAILABLE', 'Temporal service is unavailable', 503) from exc


def execution_id(tenant: str, run: str) -> str:
    if not tenant or not run or len(tenant) > 256 or len(run) > 256:
        raise WorkerError('WORKFLOW_IDENTITY_REQUIRED', 'Tenant and persistent Core execution ID are required', 422)
    return 'uap-' + digest([tenant, run])


async def start(body: dict) -> dict:
    context = body.get('context', {})
    await reauthorize(context)
    if not context.get('snapshotId') or not body.get('workflowId') or not body.get('package'):
        raise WorkerError('WORKFLOW_CONTEXT_REQUIRED', 'Workflow needs a package, definition ID and immutable snapshot', 422)
    if len(str(body)) > 1_500_000:
        raise WorkerError('WORKFLOW_PAYLOAD_LIMIT', 'Workflow input exceeds durable payload budget', 413)
    temporal = await client()
    handle_id = execution_id(context['tenantId'], context['runId'])
    try:
        handle = await temporal.start_workflow(DomainWorkflow.run, body, id=handle_id, task_queue=os.getenv('UAP_TEMPORAL_TASK_QUEUE', 'uap-execution'))
    except WorkflowAlreadyStartedError:
        # Same tenant/run is the durable identity; never create a second workflow.
        return {**await status(context['runId'], context['tenantId']), 'resumedExisting': True}
    return {'workflowId': handle.id, 'runId': context['runId'], 'temporalRunId': handle.first_execution_run_id, 'domainWorkflowId': body['workflowId'], 'status': 'STARTED'}


async def status(run_id: str, tenant_id: str) -> dict:
    temporal = await client()
    handle = temporal.get_workflow_handle(execution_id(tenant_id, run_id))
    try:
        description = await handle.describe()
        if description.status == WorkflowExecutionStatus.RUNNING:
            result = await handle.query(DomainWorkflow.status)
        elif description.status == WorkflowExecutionStatus.COMPLETED:
            result = await handle.result()
        else:
            result = {'status': 'UNKNOWN_EFFECT', 'temporalStatus': description.status.name, 'limitations': ['Workflow closed without a verified result; unfinished external effects require source-system reconciliation']}
    except Exception as exc:
        raise WorkerError('WORKFLOW_STATUS_UNAVAILABLE', 'Temporal execution was not found or could not be queried', 503) from exc
    if result.get('tenantId') not in {None, tenant_id}:
        raise WorkerError('WORKFLOW_TENANT_DENIED', 'Workflow tenant mismatch', 403)
    return {'runId': run_id, 'workflowId': handle.id, **result}


async def update(run_id: str, body: dict, operation: str) -> dict:
    temporal = await client()
    handle = temporal.get_workflow_handle(execution_id(body.get('tenantId', ''), run_id))
    if operation not in {'approve', 'cancel'}:
        raise WorkerError('WORKFLOW_OPERATION_INVALID', 'Unsupported workflow update', 422)
    try:
        return await handle.execute_update(DomainWorkflow.approve if operation == 'approve' else DomainWorkflow.cancel, body)
    except Exception as exc:
        raise WorkerError('WORKFLOW_UPDATE_REJECTED', 'Workflow update was rejected; check node revision, identity and current permission', 409) from exc
