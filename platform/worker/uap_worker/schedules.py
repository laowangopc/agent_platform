"""Real Temporal Schedules. Core alone owns task definitions, identities, and admissions."""
from __future__ import annotations

import os
import re
from datetime import timedelta

from temporalio import activity, workflow
from temporalio.client import (
    Schedule, ScheduleActionStartWorkflow, ScheduleAlreadyRunningError,
    ScheduleCalendarSpec, ScheduleIntervalSpec, ScheduleOverlapPolicy,
    SchedulePolicy, ScheduleRange, ScheduleSpec, ScheduleState, ScheduleUpdate,
    ScheduleUpdateInput,
)
from temporalio.common import RetryPolicy, WorkflowIDReusePolicy
from temporalio.exceptions import ApplicationError, WorkflowAlreadyStartedError

with workflow.unsafe.imports_passed_through():
    import httpx
    from .common import WorkerError, digest
    from .workflow_api import client

TERMINAL = {'COMPLETED', 'FAILED', 'CANCELLED', 'DENIED', 'SKIPPED', 'REJECTED',
            'APPROVAL_EXPIRED', 'UNKNOWN_EFFECT'}


def identifiers(body: dict) -> tuple[str, str, int]:
    tenant, schedule, revision = body.get('tenantId'), body.get('scheduleId'), body.get('revision')
    if (not isinstance(tenant, str) or not tenant or len(tenant) > 180 or
            not isinstance(schedule, str) or not re.fullmatch(r'[a-f0-9-]{36}', schedule) or
            isinstance(revision, bool) or not isinstance(revision, int) or revision < 1):
        raise WorkerError('SCHEDULE_IDENTITY_INVALID', 'Schedule requires a tenant, persistent identifier and revision', 422)
    return tenant, schedule, revision


def handle_id(tenant: str, schedule: str) -> str:
    return 'uap-schedule-' + digest([tenant, schedule])


async def core_post(path: str, body: dict) -> dict:
    base = os.getenv('UAP_CORE_BASE_URL', '').rstrip('/')
    token = os.getenv('UAP_SERVICE_TOKEN', '')
    if not base or not token:
        raise WorkerError('SCHEDULE_CORE_REQUIRED', 'Authenticated Core callbacks are required for scheduling', 503)
    try:
        async with httpx.AsyncClient(timeout=30, follow_redirects=False, trust_env=False) as http:
            response = await http.post(base + path, headers={'X-UAP-Service-Token': token}, json=body)
        if response.status_code >= 400:
            code = 'SCHEDULE_CORE_REJECTED'
            try:
                candidate = response.json().get('code')
                if isinstance(candidate, str) and re.fullmatch(r'[A-Z][A-Z0-9_]{1,99}', candidate):
                    code = candidate
            except (ValueError, AttributeError):
                pass
            raise WorkerError(code, 'Schedule permission or revision could not be confirmed',
                              response.status_code if response.status_code < 500 else 503)
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError('Object response required')
        return result
    except WorkerError:
        raise
    except (httpx.HTTPError, ValueError) as exc:
        raise WorkerError('SCHEDULE_CORE_UNAVAILABLE', 'Schedule service is temporarily unavailable', 503) from exc


async def authoritative(body: dict) -> dict:
    tenant, schedule, revision = identifiers(body)
    current = await core_post(f'/api/internal/schedules/{schedule}/configuration',
                              {'tenantId': tenant, 'revision': revision})
    if current.get('id') != schedule or current.get('revision') != revision:
        raise WorkerError('SCHEDULE_BINDING_INVALID', 'Core schedule binding changed', 409)
    return current


def spec_for(timing: dict) -> ScheduleSpec:
    zone = timing.get('timeZone')
    # Core validates ZoneId and Temporal validates the actual IANA database.
    # Do not depend on an optional OS time-zone database on Windows workers.
    if not isinstance(zone, str) or not re.fullmatch(r'[A-Za-z0-9_+./-]{1,100}', zone):
        raise WorkerError('SCHEDULE_TIME_ZONE_INVALID', 'An IANA time zone is required', 422)
    if timing.get('kind') == 'DAILY':
        hour, minute = timing.get('hour'), timing.get('minute')
        if (isinstance(hour, bool) or not isinstance(hour, int) or not 0 <= hour <= 23 or
                isinstance(minute, bool) or not isinstance(minute, int) or not 0 <= minute <= 59):
            raise WorkerError('SCHEDULE_TIME_INVALID', 'Daily schedule needs an hour and minute', 422)
        return ScheduleSpec(calendars=[ScheduleCalendarSpec(hour=[ScheduleRange(hour)],
                             minute=[ScheduleRange(minute)])], time_zone_name=zone)
    if timing.get('kind') == 'INTERVAL':
        minutes = timing.get('intervalMinutes')
        if isinstance(minutes, bool) or not isinstance(minutes, int) or not 1 <= minutes <= 10080:
            raise WorkerError('SCHEDULE_INTERVAL_INVALID', 'Interval must be 1 to 10080 minutes', 422)
        return ScheduleSpec(intervals=[ScheduleIntervalSpec(every=timedelta(minutes=minutes))],
                            time_zone_name=zone)
    raise WorkerError('SCHEDULE_TIMING_INVALID', 'Only daily and interval schedules are supported', 422)


def requested_schedule(body: dict, config: dict) -> Schedule:
    tenant, schedule, revision = identifiers(body)
    payload = {'tenantId': tenant, 'scheduleId': schedule, 'revision': revision}
    return Schedule(
        action=ScheduleActionStartWorkflow(ScheduledReadWorkflow.run, payload,
            id=handle_id(tenant, schedule) + '-fire',
            task_queue=os.getenv('UAP_TEMPORAL_TASK_QUEUE', 'uap-execution'),
            retry_policy=RetryPolicy(maximum_attempts=1)),
        spec=spec_for(config.get('timing', {})),
        policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP,
                              catchup_window=timedelta(minutes=5), pause_on_failure=False),
        state=ScheduleState(paused=config.get('enabled') is not True, note=f'uap-revision:{revision}'),
    )


async def sync(body: dict) -> dict:
    tenant, schedule, revision = identifiers(body)
    config = await authoritative(body)
    desired = requested_schedule(body, config)
    temporal = await client()
    identifier = handle_id(tenant, schedule)
    try:
        handle = await temporal.create_schedule(identifier, desired)
    except ScheduleAlreadyRunningError:
        handle = temporal.get_schedule_handle(identifier)

        def update(current: ScheduleUpdateInput) -> ScheduleUpdate | None:
            # Optimistic Temporal update retries rerun this callback on conflicts.
            # A delayed older Core sync must never overwrite a newer revision.
            note = current.description.schedule.state.note or ''
            old = re.fullmatch(r'uap-revision:(\d+)', note)
            if old and int(old.group(1)) > revision:
                return None
            return ScheduleUpdate(schedule=desired)

        await handle.update(update)
    except Exception as exc:
        raise WorkerError('SCHEDULE_SYNC_UNAVAILABLE', 'Schedule could not be saved to Temporal', 503) from exc
    try:
        description = await handle.describe()
    except Exception as exc:
        raise WorkerError('SCHEDULE_STATUS_UNAVAILABLE', 'Schedule was submitted but its state could not be confirmed', 503) from exc
    return {'engine': 'Temporal', 'scheduleHandle': identifier, 'revision': revision,
            'paused': description.schedule.state.paused, 'overlapPolicy': 'SKIP',
            'catchupWindowSeconds': 300,
            'nextRuns': [value.isoformat() for value in description.info.next_action_times[:5]],
            'overlapSkipped': description.info.num_actions_skipped_overlap}


async def trigger(body: dict) -> dict:
    tenant, schedule, revision = identifiers(body)
    key = body.get('requestId')
    if not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9_-]{16,160}', key):
        raise WorkerError('SCHEDULE_REQUEST_ID_REQUIRED', 'A stable execution request identifier is required', 422)
    config = await authoritative(body)
    if config.get('enabled') is not True:
        raise WorkerError('SCHEDULE_PAUSED', 'Resume the schedule before running it', 409)
    identifier = handle_id(tenant, schedule) + '-manual-' + digest(key)
    payload = {'tenantId': tenant, 'scheduleId': schedule, 'revision': revision}
    temporal = await client()
    existing = False
    try:
        handle = await temporal.start_workflow(ScheduledReadWorkflow.run, payload,
            id=identifier, task_queue=os.getenv('UAP_TEMPORAL_TASK_QUEUE', 'uap-execution'),
            id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
            retry_policy=RetryPolicy(maximum_attempts=1))
    except WorkflowAlreadyStartedError:
        existing = True
        handle = temporal.get_workflow_handle(identifier)
    except Exception as exc:
        raise WorkerError('SCHEDULE_TRIGGER_UNAVAILABLE', 'Execution request could not be confirmed', 503) from exc
    return {'status': 'SUBMITTED', 'workflowId': handle.id, 'existingRequest': existing,
            'scheduleId': schedule, 'revision': revision}


@activity.defn
async def admit_scheduled_read(body: dict) -> dict:
    _, schedule, _ = identifiers(body)
    try:
        return await core_post(f'/api/internal/schedules/{schedule}/dispatch', body)
    except WorkerError as exc:
        raise ApplicationError(exc.message, type=exc.code, non_retryable=exc.status < 500) from exc


@activity.defn
async def scheduled_read_status(body: dict) -> dict:
    tenant, schedule, _ = identifiers(body)
    batch = body.get('batchId')
    if not isinstance(batch, str) or not re.fullmatch(r'[a-f0-9-]{36}', batch):
        raise ApplicationError('Persistent batch identifier is required', type='SCHEDULE_BATCH_REQUIRED', non_retryable=True)
    try:
        return await core_post(f'/api/internal/schedules/{schedule}/batches/{batch}/status', {'tenantId': tenant})
    except WorkerError as exc:
        raise ApplicationError(exc.message, type=exc.code, non_retryable=exc.status < 500) from exc


@workflow.defn
class ScheduledReadWorkflow:
    """Remain active until the real Core execution ends, so overlap means actual work."""
    @workflow.run
    async def run(self, body: dict) -> dict:
        body = {**body, 'fireKey': workflow.info().workflow_id}
        result = await workflow.execute_activity(admit_scheduled_read, body,
            start_to_close_timeout=timedelta(seconds=45),
            retry_policy=RetryPolicy(initial_interval=timedelta(seconds=2),
                                    maximum_interval=timedelta(minutes=1)))
        body['batchId'] = result['id']
        while result.get('status') not in TERMINAL:
            await workflow.sleep(timedelta(seconds=5))
            result = await workflow.execute_activity(scheduled_read_status, body,
                start_to_close_timeout=timedelta(seconds=45),
                retry_policy=RetryPolicy(initial_interval=timedelta(seconds=2),
                                        maximum_interval=timedelta(minutes=1)))
            # Long tasks keep a bounded durable history while retaining their admission key.
            if workflow.info().is_continue_as_new_suggested():
                workflow.continue_as_new(body)
        return result
