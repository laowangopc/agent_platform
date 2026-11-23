from __future__ import annotations

import asyncio
import os
from datetime import timedelta

from temporalio import activity, workflow
from temporalio.client import Client
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError
from temporalio.worker import Worker

with workflow.unsafe.imports_passed_through():
    from uap_worker.execution import execute, approval_requirements
    from uap_worker.common import WorkerError, digest
    from uap_worker.authorization import reauthorize


@activity.defn
async def prepare_execution(body: dict) -> dict:
    await reauthorize(body['context'])
    requirements = await approval_requirements(body['package'], body['context'].get('agentId') or body.get('agentId'), body['context'])
    if requirements['hasWrite']:
        raise ApplicationError('Legacy workflow is read-only; business writes require the DomainWorkflow interpreter and parameter-bound node approval', type='LEGACY_WRITE_DENIED', non_retryable=True)
    return {
        "requiresApproval": requirements['requiresApproval'],
        "boundRevision": digest({"package": body["package"], "snapshotId": body["context"].get("snapshotId"), "objects": body.get("objects", []), 'inputs': body.get('inputs', {})}),
    }


@activity.defn
async def evaluate_and_render(body: dict) -> dict:
    try:
        return await execute(body)
    except WorkerError as exc:
        raise ApplicationError(exc.message, type=exc.code, non_retryable=exc.status < 500 or exc.code in {"MODEL_TIMEOUT", "MCP_TIMEOUT"}) from exc


@workflow.defn
class GovernedExecutionWorkflow:
    """Approval signals and retries are persisted by Temporal, never by process memory."""

    def __init__(self) -> None:
        self.state = "CREATED"
        self.approval: dict | None = None
        self.bound_revision: str | None = None

    @workflow.signal
    async def approve(self, signal: dict) -> None:
        if self.state != "WAITING_APPROVAL":
            raise ApplicationError("Execution is not awaiting approval", type="INVALID_STATE")
        if signal.get("expectedRevision") != self.bound_revision:
            raise ApplicationError("Approval is bound to a different package or snapshot", type="APPROVAL_STALE")
        if signal.get("decision") not in {"approve", "reject"} or not signal.get("subject"):
            raise ApplicationError("Approval requires authenticated subject and decision", type="APPROVAL_INVALID")
        self.approval = signal

    @workflow.query
    def status(self) -> dict:
        return {"status": self.state, "approvalRevision": self.bound_revision, "approval": self.approval}

    @workflow.run
    async def run(self, body: dict) -> dict:
        prepared = await workflow.execute_activity(prepare_execution, body, start_to_close_timeout=timedelta(seconds=15), retry_policy=RetryPolicy(maximum_attempts=1))
        self.bound_revision = prepared["boundRevision"]
        if prepared["requiresApproval"]:
            self.state = "WAITING_APPROVAL"
            try:
                await workflow.wait_condition(lambda: self.approval is not None, timeout=timedelta(days=7))
            except asyncio.TimeoutError:
                self.state = "APPROVAL_EXPIRED"
                return {"status": self.state, "modelUsed": False}
            if self.approval["decision"] == "reject":
                self.state = "REJECTED"
                return {"status": self.state, "modelUsed": False}
            body["context"]["approvalState"] = "APPROVED"
            body["context"]["approvalSubject"] = self.approval["subject"]
        self.state = "RUNNING"
        # No external mutation activity is automatically retried. This activity is evaluation/rendering only.
        result = await workflow.execute_activity(evaluate_and_render, body, start_to_close_timeout=timedelta(minutes=3), retry_policy=RetryPolicy(maximum_attempts=1))
        self.state = result["status"]
        return result


async def run_worker() -> None:
    address = os.getenv("UAP_TEMPORAL_ADDRESS")
    if not address:
        raise RuntimeError("UAP_TEMPORAL_ADDRESS is required; no in-memory Temporal fallback is provided")
    from . import state_import
    state_import.prepare()  # state tables and the one-time SQLite import before any activity runs
    from .storage_crypto import temporal_data_converter
    from . import telemetry
    telemetry.setup("uap-temporal-worker")
    telemetry.start_metrics_server()
    client = await Client.connect(address, namespace=os.getenv("UAP_TEMPORAL_NAMESPACE", "default"), data_converter=temporal_data_converter(),
                                  interceptors=telemetry.temporal_interceptors())
    from .workflow_engine import DomainWorkflow, prepare_domain, authorize_node, execute_node, finish_domain
    from .schedules import ScheduledReadWorkflow, admit_scheduled_read, scheduled_read_status
    worker = Worker(client, task_queue=os.getenv("UAP_TEMPORAL_TASK_QUEUE", "uap-execution"), workflows=[GovernedExecutionWorkflow, DomainWorkflow, ScheduledReadWorkflow], activities=[prepare_execution, evaluate_and_render, prepare_domain, authorize_node, execute_node, finish_domain, admit_scheduled_read, scheduled_read_status])
    await worker.run()


if __name__ == "__main__":
    asyncio.run(run_worker())
