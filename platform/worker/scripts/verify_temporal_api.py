"""Real Core API/Temporal human-node recovery with isolated synthetic assets.

Never fabricates Core runs or starts an already-created workflow again. Only its
own Temporal worker children are stopped. Existing server state is retained.
"""
from __future__ import annotations
import argparse
import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time
import uuid

import httpx
from temporalio.client import Client
from uap_worker.workflow_api import execution_id
from uap_worker.storage_crypto import temporal_data_converter
from uap_worker.workflow_engine import DomainWorkflow


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api-base', default='http://127.0.0.1:8088/api')
    parser.add_argument('--worker-base', default='http://127.0.0.1:8092')
    parser.add_argument('--address', required=True)
    parser.add_argument('--namespace', default='default')
    parser.add_argument('--task-queue', required=True)
    runtime = Path(__file__).resolve().parents[3]
    parser.add_argument('--state-file', type=Path, default=runtime / 'data/local-launch.json')
    parser.add_argument('--output-root', type=Path, default=runtime / 'evidence/temporal-api')
    parser.add_argument('--timeout', type=int, default=90)
    return parser.parse_args()


async def stop(process):
    if process is not None and process.returncode is None:
        process.kill()
        await asyncio.wait_for(process.wait(), timeout=10)


async def main(options):
    if not 10 <= options.timeout <= 300:
        raise ValueError('--timeout must be 10..300')
    state = json.loads(options.state_file.read_text(encoding='utf-8'))
    bearer = os.getenv('UAP_VERIFY_BEARER_TOKEN') or state.get('devToken')
    service = os.getenv('UAP_SERVICE_TOKEN') or state.get('serviceToken')
    storage_key = os.getenv('UAP_SECRET_KEY') or state.get('secretKey')
    if not bearer or not service:
        raise ValueError('Real Core bearer/service credentials are required')
    if not storage_key:
        raise ValueError('The configured Core/Worker persistence key is required')
    os.environ['UAP_SECRET_KEY'] = storage_key
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8]
    destination = options.output_root / stamp
    destination.mkdir(parents=True, exist_ok=False)
    secrets = [bearer, service, storage_key, state.get('secretKey', '')]
    def clean(value):
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items()}
        if isinstance(value, list):
            return [clean(v) for v in value]
        if isinstance(value, str):
            for secret in secrets:
                if secret:
                    value = value.replace(secret, '[REDACTED]')
        return value
    def save(name, value):
        (destination / name).write_text(json.dumps(clean(value), ensure_ascii=False, indent=2), encoding='utf-8')
    started = time.monotonic()
    result = {'status': 'RUNNING', 'businessData': 'SYNTHETIC', 'runtime': 'REAL_CORE_API_REAL_TEMPORAL', 'stages': [], 'limitations': ['Local Temporal development server with real SQLite persistence; this check does not qualify production deployment, server restart, external writes or model behavior.']}
    process, logs = None, []
    async def launch(number):
        log = (destination / f'worker-{number}.log').open('wb')
        logs.append(log)
        env = dict(os.environ, UAP_CORE_BASE_URL=options.api_base.removesuffix('/api'), UAP_SERVICE_TOKEN=service, UAP_LOCAL_MODE='false', UAP_TEMPORAL_ADDRESS=options.address, UAP_TEMPORAL_NAMESPACE=options.namespace, UAP_TEMPORAL_TASK_QUEUE=options.task_queue, UAP_WORKER_DATA=str(destination / 'worker-data'))
        for key in ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY'):
            env.pop(key, None)
        return await asyncio.create_subprocess_exec(sys.executable, '-m', 'uap_worker.temporal', cwd=str(Path(__file__).resolve().parents[1]), env=env, stdout=log, stderr=log, creationflags=0x08000000 if os.name == 'nt' else 0)
    async def waiting(handle):
        end = time.monotonic() + options.timeout
        while time.monotonic() < end:
            if process.returncode is not None:
                raise RuntimeError('Owned Temporal Worker exited; inspect its log')
            try:
                current = await asyncio.wait_for(handle.query(DomainWorkflow.status), timeout=5)
                if current.get('status') == 'WAITING_APPROVAL':
                    return current
                if current.get('status') in {'FAILED', 'COMPLETED', 'CANCELLED', 'REJECTED', 'UNKNOWN_EFFECT'}:
                    raise RuntimeError('Unexpected workflow state: ' + current['status'])
            except RuntimeError:
                raise
            except Exception:
                pass
            await asyncio.sleep(.5)
        raise TimeoutError('Workflow did not reach WAITING_APPROVAL')
    try:
        async with httpx.AsyncClient(base_url=options.api_base, headers={'Authorization': 'Bearer ' + bearer}, timeout=120, trust_env=False, follow_redirects=False) as api:
            async def request(method, path, body=None):
                response = await api.request(method, path, json=body)
                if response.status_code != 200:
                    raise RuntimeError(path + ' HTTP ' + str(response.status_code) + ': ' + str(clean(response.text[:1000])))
                return response.json() if 'application/json' in response.headers.get('content-type', '') else response.text
            identity = await request('GET', '/me')
            if not {'BUILDER', 'OPERATOR', 'REVIEWER'}.issubset(identity.get('roles', [])):
                raise RuntimeError('Acceptance identity needs builder/operator/reviewer roles')
            async with httpx.AsyncClient(trust_env=False) as public:
                health = (await public.get(options.worker_base + '/health')).json()
            if health.get('temporalConfigured') is not True:
                raise RuntimeError('Core API Worker is not configured for actual Temporal')
            client = await asyncio.wait_for(Client.connect(options.address, namespace=options.namespace, data_converter=temporal_data_converter()), timeout=20)
            package_id = 'verify-temporal-' + uuid.uuid4().hex[:12]
            package = {'id': package_id, 'version': '1.0.0', 'name': 'Temporal restart synthetic acceptance', 'classification': 'SYNTHETIC_EXAMPLE', 'ontology': {'turtle': '@prefix owl: <http://www.w3.org/2002/07/owl#> . <urn:uap:' + package_id + ':Item> a owl:Class .', 'shapes': ''}, 'objectTypes': [{'id': 'Item', 'name': 'Synthetic item', 'fields': []}], 'seedObjects': [{'id': 'sample', 'type': 'Item', 'values': {}}], 'workflows': [{'id': 'human-recovery', 'name': 'Human recovery', 'nodes': [{'id': 'start', 'type': 'start', 'next': ['review']}, {'id': 'review', 'type': 'human', 'approvalTimeoutSeconds': 600, 'next': ['end']}, {'id': 'end', 'type': 'end', 'next': []}]}], 'report': {'title': 'Synthetic temporal recovery', 'template': '<html><body><h1>{{ title }}</h1><p>{{ summary }}</p><p>Snapshot {{ evidence.snapshotId }}</p></body></html>'}}
            save('input-package.json', package)
            await request('POST', '/packages', package)
            path = '/packages/' + package_id + '/versions/1.0.0'
            published = await request('POST', path + '/publish', {})
            if published.get('status') != 'PUBLISHED':
                raise RuntimeError('Package did not publish')
            await request('POST', path + '/seed', {})
            snapshot = await request('POST', '/snapshots', {'packageId': package_id, 'version': '1.0.0'})
            save('snapshot.json', snapshot)
            if snapshot.get('status') != 'READY':
                raise RuntimeError('Snapshot is not READY')
            result['stages'].append('API_PUBLISH_SEED_READY_SNAPSHOT')
            process = await launch(1)
            first_pid = process.pid
            created = await request('POST', '/workflows/start', {'packageId': package_id, 'version': '1.0.0', 'snapshotId': snapshot['id'], 'workflowId': 'human-recovery', 'mode': 'deterministic', 'inputs': {}})
            save('api-created-run.json', created)
            result.update(coreRunId=created['id'], packageId=package_id, snapshotId=snapshot['id'])
            if created.get('status') == 'FAILED':
                raise RuntimeError('Core workflow creation failed: ' + str(created.get('error')))
            handle = client.get_workflow_handle(execution_id(identity['tenantId'], created['id']))
            result['workflowId'] = handle.id
            first = await waiting(handle)
            save('waiting-before-restart.json', first)
            if len(first.get('pendingApprovals', {})) != 1:
                raise RuntimeError('Exactly one pending approval required')
            invocation, approval = next(iter(first['pendingApprovals'].items()))
            result['stages'].append('API_CREATED_REAL_CORE_RUN_WAITING_APPROVAL')
            await stop(process)
            process = await launch(2)
            recovered = await waiting(handle)
            save('waiting-after-restart.json', recovered)
            if process.pid == first_pid or recovered.get('pendingApprovals', {}).get(invocation) != approval:
                raise RuntimeError('Pending invocation or bound approval revision changed during restart')
            result.update(firstWorkerPid=first_pid, secondWorkerPid=process.pid, approvalInvocation=invocation, approvalRevision=approval['revision'], approvalStateRecovered=True)
            result['stages'].append('OWNED_WORKER_KILLED_RESTARTED_SAME_APPROVAL_RECOVERED')
            approved = await request('POST', '/runs/' + created['id'] + '/approve', {'nodeId': invocation, 'expectedRevision': approval['revision'], 'decision': 'approve'})
            save('api-approval-response.json', approved)
            output = await asyncio.wait_for(handle.result(), timeout=options.timeout)
            save('temporal-output.json', output)
            if output.get('status') != 'COMPLETED' or output.get('result', {}).get('modelUsed') is not False:
                raise RuntimeError('Workflow did not complete deterministically: ' + str(output.get('errorType', output.get('status'))))
            final = await request('GET', '/runs/' + created['id'])
            save('api-final-run.json', final)
            if final.get('status') != 'COMPLETED' or not final.get('artifactId'):
                raise RuntimeError('Core did not persist completed workflow and artifact')
            evidence = await request('GET', '/artifacts/' + final['artifactId'] + '/evidence')
            save('artifact-evidence.json', evidence)
            html = await request('GET', '/artifacts/' + final['artifactId'])
            (destination / 'report.html').write_text(clean(html), encoding='utf-8')
            if evidence.get('snapshotId') != snapshot['id'] or evidence.get('snapshotDigest') != snapshot['digest'] or evidence.get('packageDigest') != published['digest'] or not output.get('artifactDigest') or not html:
                raise RuntimeError('Completed report lost immutable package/snapshot bindings')
            result['stages'].append('API_REVIEWED_COMPLETED_ARTIFACT_BOUND')
            result.update(status='PASS', artifactId=final['artifactId'], snapshotBindingPreserved=True, packageBindingPreserved=True, finalStatus=final['status'])
    except Exception as exc:
        result.update(status='FAILED', errorType=type(exc).__name__, error=clean(str(exc)), reconciliation='Retain Core/Temporal run IDs; inspect real execution before retrying. No automatic replay or cancellation.')
    finally:
        await stop(process)
        for log in logs:
            log.close()
        result['elapsedSeconds'] = round(time.monotonic() - started, 2)
        save('result.json', result)
    print(json.dumps({'status': result['status'], 'evidence': str(destination / 'result.json')}, ensure_ascii=False))
    return 0 if result['status'] == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(asyncio.run(main(arguments())))
