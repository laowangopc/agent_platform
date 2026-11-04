"""Registration must succeed with the production Temporal sandbox enabled."""
import pytest
from temporalio import workflow
from temporalio.worker.workflow_sandbox import SandboxedWorkflowRunner
from uap_worker.temporal import GovernedExecutionWorkflow
from uap_worker.workflow_engine import DomainWorkflow


@pytest.mark.asyncio
@pytest.mark.parametrize('definition', [GovernedExecutionWorkflow, DomainWorkflow], ids=['legacy-read-only', 'domain-interpreter'])
async def test_workflow_registers_in_default_temporal_sandbox(definition):
    SandboxedWorkflowRunner().prepare_workflow(workflow._Definition.must_from_class(definition))
