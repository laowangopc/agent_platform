"""ADR 0007: one trace from the request through Temporal workflow and activity (TracingInterceptor).

Uses Temporal's local test server; skipped when it cannot be started (offline machine without its cached binary).
The production workflows are also validated in the workflow sandbox with the interceptor installed.
"""
import asyncio
import datetime

import pytest
from temporalio import activity, workflow
from temporalio.client import Client
from temporalio.worker import Worker

with workflow.unsafe.imports_passed_through():
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from uap_worker import telemetry


@activity.defn
async def traced_probe_activity(x: int) -> int:
    return x + 1


@workflow.defn
class TracedProbeWorkflow:
    @workflow.run
    async def run(self, x: int) -> int:
        return await workflow.execute_activity(traced_probe_activity, x, start_to_close_timeout=datetime.timedelta(seconds=10))


def test_one_trace_from_request_through_workflow_and_activity():
    from temporalio.testing import WorkflowEnvironment
    exporter = InMemorySpanExporter()
    telemetry.add_exporter_for_tests(exporter)

    async def scenario():
        try:
            environment = await WorkflowEnvironment.start_time_skipping()
        except Exception as error:  # noqa: BLE001 - no test server binary available offline
            pytest.skip(f'Temporal test server unavailable: {type(error).__name__}')
        async with environment:
            client = await Client.connect(environment.client.service_client.config.target_host, interceptors=telemetry.temporal_interceptors())
            from uap_worker.schedules import ScheduledReadWorkflow
            from uap_worker.temporal import GovernedExecutionWorkflow
            from uap_worker.workflow_engine import DomainWorkflow
            Worker(client, task_queue='validate', workflows=[GovernedExecutionWorkflow, DomainWorkflow, ScheduledReadWorkflow],
                   activities=[traced_probe_activity])  # sandbox validation of the production workflows
            async with Worker(client, task_queue='traced-probe', workflows=[TracedProbeWorkflow], activities=[traced_probe_activity]):
                with telemetry.tracer().start_as_current_span('TEST_ONLY request') as root:
                    assert await client.execute_workflow(TracedProbeWorkflow.run, 1, id='traced-probe', task_queue='traced-probe') == 2
            return root.get_span_context().trace_id
    trace_id = asyncio.run(scenario())
    spans = [span for span in exporter.get_finished_spans() if span.context.trace_id == trace_id]
    names = {span.name for span in spans}
    assert {'StartWorkflow:TracedProbeWorkflow', 'RunWorkflow:TracedProbeWorkflow', 'StartActivity:traced_probe_activity',
            'RunActivity:traced_probe_activity'} <= names
