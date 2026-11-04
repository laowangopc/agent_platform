"""Unit definitions for the Temporal bridge; not real Temporal acceptance."""
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from temporalio.client import ScheduleOverlapPolicy
from temporalio.exceptions import WorkflowAlreadyStartedError
from uap_worker.common import WorkerError
from uap_worker import schedules

BODY={'tenantId':'synthetic-tenant','scheduleId':'11111111-1111-4111-8111-111111111111','revision':2}


def test_daily_calendar_has_explicit_zone_and_time():
    spec=schedules.spec_for({'kind':'DAILY','timeZone':'Asia/Manila','hour':9,'minute':15})
    assert spec.time_zone_name=='Asia/Manila'
    assert spec.calendars[0].hour[0].start==9
    assert spec.calendars[0].minute[0].start==15
    assert spec.calendars[0].second[0].start==0


def test_interval_and_overlap_policy_are_not_process_timers():
    definition=schedules.requested_schedule(BODY,{'enabled':False,'timing':{'kind':'INTERVAL','timeZone':'UTC','intervalMinutes':30}})
    assert definition.spec.intervals[0].every==timedelta(minutes=30)
    assert definition.policy.overlap==ScheduleOverlapPolicy.SKIP
    assert definition.state.paused is True
    assert definition.action.args==[BODY]


@pytest.mark.parametrize('timing',[{'kind':'DAILY','timeZone':'UTC','hour':True,'minute':0},
    {'kind':'INTERVAL','timeZone':'UTC','intervalMinutes':0},
    {'kind':'INTERVAL','timeZone':'UTC','intervalMinutes':True},
    {'kind':'CRON','timeZone':'UTC'}, {'kind':'DAILY','timeZone':'bad zone','hour':0,'minute':0}])
def test_invalid_timing_rejected(timing):
    with pytest.raises(WorkerError): schedules.spec_for(timing)


def test_tenant_qualified_handles_do_not_collide():
    assert schedules.handle_id('tenant-a','same-id')!=schedules.handle_id('tenant-b','same-id')


@pytest.mark.asyncio
async def test_paused_manual_trigger_never_reaches_temporal():
    with patch.object(schedules,'authoritative',AsyncMock(return_value={'enabled':False})),patch.object(schedules,'client',AsyncMock()) as client:
        with pytest.raises(WorkerError) as failure: await schedules.trigger({**BODY,'requestId':'a'*20})
        assert failure.value.code=='SCHEDULE_PAUSED'
        client.assert_not_awaited()


@pytest.mark.asyncio
async def test_manual_retries_use_same_tenant_scoped_workflow_identifier():
    temporal=SimpleNamespace(start_workflow=AsyncMock(return_value=SimpleNamespace(id='same-workflow')))
    with patch.object(schedules,'authoritative',AsyncMock(return_value={'enabled':True})),patch.object(schedules,'client',AsyncMock(return_value=temporal)):
        await schedules.trigger({**BODY,'requestId':'stable_request_123456789'})
        await schedules.trigger({**BODY,'requestId':'stable_request_123456789'})
    assert temporal.start_workflow.await_args_list[0].kwargs['id']==temporal.start_workflow.await_args_list[1].kwargs['id']


@pytest.mark.asyncio
async def test_authoritative_configuration_is_always_retrieved_from_core():
    with patch.object(schedules,'core_post',AsyncMock(return_value={'id':BODY['scheduleId'],'revision':3})):
        with pytest.raises(WorkerError) as failure: await schedules.authoritative(BODY)
        assert failure.value.code=='SCHEDULE_BINDING_INVALID'
