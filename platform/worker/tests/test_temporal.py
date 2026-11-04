import pytest
from temporalio import workflow
from temporalio.exceptions import ApplicationError
from temporalio.worker.workflow_sandbox import SandboxedWorkflowRunner
from uap_worker.temporal import GovernedExecutionWorkflow


@pytest.mark.asyncio
async def test_temporal_sandbox_definition():
    SandboxedWorkflowRunner().prepare_workflow(workflow._Definition.must_from_class(GovernedExecutionWorkflow))


@pytest.mark.asyncio
async def test_approval_state_and_snapshot_binding():
    instance = GovernedExecutionWorkflow()
    with pytest.raises(ApplicationError):
        await instance.approve({'decision': 'approve', 'subject': 'reviewer', 'expectedRevision': 'rev1'})
    instance.state = 'WAITING_APPROVAL'
    instance.bound_revision = 'rev1'
    with pytest.raises(ApplicationError):
        await instance.approve({'decision': 'approve', 'subject': 'reviewer', 'expectedRevision': 'rev0'})
    assert instance.approval is None
    await instance.approve({'decision': 'approve', 'subject': 'reviewer', 'expectedRevision': 'rev1'})
    assert instance.status()['approval']['subject'] == 'reviewer'
