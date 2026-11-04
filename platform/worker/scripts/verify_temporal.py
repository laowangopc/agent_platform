"""Opt-in current DomainWorkflow restart check; never downloads a binary.

Requires a JSON fixture with body, reviewer and businessData fields. Body context
must identify a persisted Core run and snapshot with current Core authorization.
Distinct output directories preserve previous failures. See README.md.
"""
from __future__ import annotations
import argparse
import asyncio
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from temporalio.client import Client
from temporalio.testing import WorkflowEnvironment
from uap_worker.authorization import reauthorize
from uap_worker.common import digest
from uap_worker.storage_crypto import temporal_data_converter
from uap_worker.definitions import validate_definitions
from uap_worker.workflow_api import execution_id
from uap_worker.workflow_engine import DomainWorkflow


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixture', type=Path, required=True)
    server = parser.add_mutually_exclusive_group(required=True)
    server.add_argument('--address', help='Existing Temporal host:port')
    server.add_argument('--temporal-binary', type=Path, help='Existing official CLI; no download fallback')
    parser.add_argument('--namespace', default=os.getenv('UAP_TEMPORAL_NAMESPACE', 'default'))
    parser.add_argument('--output-root', type=Path, default=Path(os.getenv('UAP_RUNTIME', 'D:/CodexRuntime/universal-agent-platform')) / 'evidence' / 'temporal')
    parser.add_argument('--timeout', type=int, default=90)
    return parser.parse_args()


def load_fixture(path):
    fixture = json.loads(path.read_text(encoding='utf-8-sig'))
    body, reviewer = fixture.get('body', {}), fixture.get('reviewer', {})
    context = body.get('context', {})
    required = ('tenantId', 'subject', 'runId', 'packageId', 'version', 'snapshotId')
    if not all(isinstance(context.get(k), str) and context[k] for k in required):
        raise ValueError('Fixture needs trusted Core tenant/subject/run/package/version/snapshot context')
    if not reviewer.get('subject') or not isinstance(reviewer.get('roles', []), list):
        raise ValueError('Fixture needs a separately authorized reviewer subject and roles')
    if fixture.get('businessData') not in {'SYNTHETIC', 'LIVE'}:
        raise ValueError('Fixture must label businessData SYNTHETIC or LIVE')
    package = body.get('package', {})
    if package.get('id') != context['packageId'] or str(package.get('version')) != context['version']:
        raise ValueError('Fixture package and trusted context disagree')
    selected = next((w for w in package.get('workflows', []) if w.get('id') == body.get('workflowId')), None)
    if not selected or sorted(n.get('type') for n in selected.get('nodes', [])) != ['end', 'human', 'start']:
        raise ValueError('Restart fixture must be exactly start -> human -> end; effect acceptance uses separate fixtures')
    if body.get('mode', 'deterministic') != 'deterministic':
        raise ValueError('Restart fixture must use deterministic mode')
    validate_definitions({'package': package, 'context': context})
    return fixture


async def wait_state(handle, expected, seconds, process):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if process.returncode is not None:
            raise RuntimeError('Worker exited; inspect its restricted log')
        try:
            state = await asyncio.wait_for(handle.query(DomainWorkflow.status), timeout=5)
            if state.get('status') == expected:
                return state
            if state.get('status') in {'FAILED', 'REJECTED', 'CANCELLED', 'UNKNOWN_EFFECT', 'COMPLETED'}:
                raise RuntimeError('Unexpected terminal state: ' + state['status'])
        except RuntimeError:
            raise
        except Exception:
            pass  # Bounded startup/query retries; never treated as a successful state.
        await asyncio.sleep(0.5)
    raise TimeoutError('Workflow did not reach ' + expected)


async def stop(process):
    if process is not None and process.returncode is None:
        process.kill()
        await asyncio.wait_for(process.wait(), timeout=10)


async def main(options):
    if not 10 <= options.timeout <= 300:
        raise ValueError('--timeout must be in 10..300 seconds')
    if not os.getenv('UAP_CORE_BASE_URL') or not os.getenv('UAP_SERVICE_TOKEN'):
        raise ValueError('Real Core callback needs UAP_CORE_BASE_URL and UAP_SERVICE_TOKEN')
    if os.getenv('UAP_LOCAL_MODE', '').lower() == 'true':
        raise ValueError('Acceptance forbids UAP_LOCAL_MODE; supply a persisted Core context fixture')
    fixture = load_fixture(options.fixture.resolve(strict=True))
    body, reviewer = fixture['body'], fixture['reviewer']
    await reauthorize(body['context'])
    await reauthorize({**body['context'], 'subject': reviewer['subject'], 'roles': reviewer.get('roles', []), 'operation': 'approve'})
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8]
    destination = options.output_root / stamp
    destination.mkdir(parents=True, exist_ok=False)
    started, environment, process, handle = time.monotonic(), None, None, None
    logs = []
    result = {'businessData': fixture['businessData'], 'runtime': 'REAL_TEMPORAL_REAL_CORE_AUTHORIZATION', 'status': 'RUNNING', 'fixtureDigest': digest(body), 'limitations': ['Verifies start/human/end across a worker process restart; server restart, external writes and real model acceptance are outside this check.']}
    try:
        if options.temporal_binary:
            binary = options.temporal_binary.resolve(strict=True)
            if not binary.is_file():
                raise ValueError('Temporal binary must be an existing file')
            environment = await asyncio.wait_for(WorkflowEnvironment.start_local(namespace=options.namespace, dev_server_existing_path=str(binary), dev_server_database_filename=str(destination / 'temporal.sqlite'), ui=False, data_converter=temporal_data_converter()), timeout=60)
            client = environment.client
            address = client.service_client.config.target_host
        else:
            address = options.address
            client = await asyncio.wait_for(Client.connect(address, namespace=options.namespace, data_converter=temporal_data_converter()), timeout=20)
        queue = 'uap-restart-' + uuid.uuid4().hex
        child_env = dict(os.environ, UAP_TEMPORAL_ADDRESS=address, UAP_TEMPORAL_NAMESPACE=options.namespace, UAP_TEMPORAL_TASK_QUEUE=queue)
        async def launch(number):
            log = (destination / f'worker-{number}.log').open('wb')
            logs.append(log)
            return await asyncio.create_subprocess_exec(sys.executable, '-m', 'uap_worker.temporal', cwd=str(Path(__file__).resolve().parents[1]), env=child_env, stdout=log, stderr=log)
        process = await launch(1)
        first_pid = process.pid
        handle = await client.start_workflow(DomainWorkflow.run, body, id=execution_id(body['context']['tenantId'], body['context']['runId']), task_queue=queue)
        waiting = await wait_state(handle, 'WAITING_APPROVAL', options.timeout, process)
        if len(waiting.get('pendingApprovals', {})) != 1:
            raise ValueError('Expected one pending approval invocation')
        key, approval = next(iter(waiting['pendingApprovals'].items()))
        await stop(process)
        process = await launch(2)
        second_pid = process.pid
        recovered = await wait_state(handle, 'WAITING_APPROVAL', options.timeout, process)
        if first_pid == second_pid or recovered.get('pendingApprovals', {}).get(key) != approval:
            raise ValueError('Bound approval invocation was not recovered unchanged')
        await handle.execute_update(DomainWorkflow.approve, {'tenantId': body['context']['tenantId'], 'subject': reviewer['subject'], 'roles': reviewer.get('roles', []), 'nodeId': key, 'expectedRevision': approval['revision'], 'decision': 'approve'})
        output = await asyncio.wait_for(handle.result(), timeout=options.timeout)
        if output.get('status') != 'COMPLETED' or output.get('result', {}).get('modelUsed') is not False:
            raise ValueError('Workflow did not produce deterministic completion')
        if output.get('evidence', {}).get('snapshotId') != body['context']['snapshotId'] or output['evidence'].get('packageDigest') != digest(body['package']):
            raise ValueError('Recovered output lost package/snapshot binding')
        result.update(status='PASS', workflowId=handle.id, firstWorkerPid=first_pid, secondWorkerPid=second_pid, approvalInvocation=key, approvalRevision=approval['revision'], approvalStateRecovered=True, snapshotBindingPreserved=True, finalStatus=output['status'], artifactDigest=output['artifactDigest'], temporalAddress=address)
    except Exception as exc:
        result.update(status='FAILED', errorType=type(exc).__name__, error='Verification failed; inspect restricted worker logs and fixture/service configuration')
        if handle:
            result.update(workflowId=handle.id, reconciliation='Inspect retained Temporal execution before reusing its Core run ID; no automatic cancel/replay.')
    finally:
        await stop(process)
        for log in logs:
            log.close()
        if environment:
            await environment.shutdown()
        result['elapsedSeconds'] = round(time.monotonic() - started, 2)
        (destination / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'status': result['status'], 'evidence': str(destination / 'result.json')}, ensure_ascii=False), flush=True)
    return 0 if result['status'] == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(asyncio.run(main(arguments())))
