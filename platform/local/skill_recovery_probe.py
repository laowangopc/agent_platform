"""Real-process SkillPlan crash/restart probe with isolated synthetic dependencies.

The actual Worker plan interpreter, AES journal and SQLite leases are exercised.
Authorization, tool reads and FEEL are explicit controlled doubles. This does not
qualify Temporal, Core/Worker service restarts, real models or a customer system.
No running local/fixture database, key or service configuration is accessed.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

SOURCE = Path(__file__).resolve().parents[1]
CRASH_EXIT = 73
ROOT_STEPS = ('check', 'bind-record', 'read', 'decide', 'branch', 'nested', 'finish')
LIMITATIONS = [
    'Synthetic authorization, read-capability and FEEL doubles; no external service or model evaluation.',
    'Actual os._exit subprocess loss and actual AES-encrypted SQLite SkillPlan journal recovery.',
    'Recovery honors the existing 240-second journal lease; no lease, clock or checkpoint is rewritten.',
    'Does not qualify Temporal, Core/Worker service restart, customer environment or external writes.',
]


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.partial')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def append_event(case, kind, payload):
    with (Path(case) / 'events.jsonl').open('a', encoding='utf-8') as stream:
        stream.write(json.dumps({'at': time.time(), 'pid': os.getpid(), 'kind': kind, **payload}, ensure_ascii=False) + '\n')
        stream.flush()
        os.fsync(stream.fileno())


def fixture():
    input_schema = {'type': 'object', 'required': ['recordId'],
                    'properties': {'recordId': {'type': 'string'}}, 'additionalProperties': False}
    child = {'id': 'child-review', 'version': '1.0.0', 'name': 'Synthetic subskill',
             'inputSchema': input_schema, 'outputSchema': {'type': 'object'},
             'toolIds': ['probe.read'], 'dependencies': [], 'skillSpec': {
                 'schemaVersion': '1.0', 'entryStepId': 'child-check', 'steps': [
                     {'id': 'child-check', 'type': 'validate', 'schema': input_schema, 'next': 'child-read'},
                     {'id': 'child-read', 'type': 'tool', 'toolId': 'probe.read',
                      'inputs': {'recordId': {'$path': 'input.recordId'}}, 'next': 'child-finish'},
                     {'id': 'child-finish', 'type': 'return', 'value': {'$path': 'steps.child-read'}}]}}
    main = {'id': 'recovery-probe', 'version': '1.0.0', 'name': 'Synthetic SOP recovery',
            'inputSchema': input_schema, 'outputSchema': {'type': 'object'},
            'toolIds': ['probe.read'], 'dependencies': ['child-review'], 'skillSpec': {
                'schemaVersion': '1.0', 'entryStepId': 'check', 'steps': [
                    {'id': 'check', 'type': 'validate', 'schema': input_schema, 'next': 'bind-record'},
                    {'id': 'bind-record', 'type': 'bind', 'values': {'recordId': {'$path': 'input.recordId'}}, 'next': 'read'},
                    {'id': 'read', 'type': 'tool', 'toolId': 'probe.read',
                     'inputs': {'recordId': {'$path': 'steps.bind-record.recordId'}}, 'next': 'decide'},
                    {'id': 'decide', 'type': 'rule', 'ruleId': 'positive-amount',
                     'inputs': {'amount': {'$path': 'steps.read.amount'}}, 'next': 'branch'},
                    {'id': 'branch', 'type': 'condition', 'expression': 'true', 'onTrue': 'nested', 'onFalse': 'nested'},
                    {'id': 'nested', 'type': 'skill', 'skillId': 'child-review',
                     'inputs': {'recordId': {'$path': 'steps.read.recordId'}}, 'next': 'finish'},
                    {'id': 'finish', 'type': 'return', 'value': {'$path': 'steps.nested'}}]}}
    package = {'id': 'recovery-fixture', 'version': '2.0.0', 'protocolVersion': '2.0',
               'skills': [main, child], 'rules': [{'id': 'positive-amount', 'expression': 'amount > 0'}]}
    context = {'tenantId': 'synthetic-probe', 'subject': 'synthetic-operator', 'runId': 'fixed-run',
               'snapshotId': 'fixed-snapshot', 'snapshotDigest': 'a' * 64, 'packageDigest': 'b' * 64,
               'packageId': package['id'], 'version': package['version'], 'agentId': 'probe-agent',
               'environmentId': 'isolated-evidence', 'appId': 'probe-app', 'deploymentRevision': 1}
    return {'context': context, 'package': package}, {'recordId': 'synthetic-record-1'}


def journal_state(case):
    path = Path(case) / 'worker/skill-plans.sqlite3'
    if not path.exists():
        return {'steps': [], 'leases': [], 'encrypted': True}
    with sqlite3.connect(path, timeout=20) as db:
        db.row_factory = sqlite3.Row
        steps = [dict(row) for row in db.execute('SELECT invocation_id,step_id,input_digest,output_digest,payload FROM skill_steps')]
        leases = [dict(row) for row in db.execute('SELECT id,owner,lease_until,attempts,tool_attempts FROM skill_invocations')]
    return {'steps': [{k: v for k, v in row.items() if k != 'payload'} for row in steps],
            'leases': leases, 'encrypted': all(row['payload'].startswith('aes:') for row in steps)}


def read_count(case):
    path = Path(case) / 'controlled-reads.sqlite3'
    if not path.exists():
        return 0
    with sqlite3.connect(path) as db:
        return db.execute('SELECT count(*) FROM reads').fetchone()[0]


def child_environment(case, storage_key):
    env = {k: v for k, v in os.environ.items() if not k.startswith('UAP_')}
    env.update(UAP_WORKER_DATA=str(Path(case) / 'worker'), UAP_SECRET_KEY=storage_key,
               UAP_RELEASE_MODE='strict', PYTHONPATH=str(SOURCE / 'worker'),
               PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1')
    return env


def child_command(case, label, *, step=None, point=None, variant=None, hold=False):
    command = [sys.executable, str(Path(__file__).resolve()), '--child', '--case', str(case), '--label', label]
    for option, value in (('--crash-step', step), ('--crash-point', point), ('--variant', variant)):
        if value is not None:
            command += [option, value]
    if hold:
        command.append('--hold')
    return command


def run_child(case, key, label, **kwargs):
    case = Path(case)
    case.mkdir(parents=True, exist_ok=True)
    command = child_command(case, label, **kwargs)
    result = subprocess.run(command, env=child_environment(case, key), capture_output=True, text=True,
                            encoding='utf-8', errors='strict', timeout=90, cwd=SOURCE)
    (case / (label + '.stdout.log')).write_text(result.stdout, encoding='utf-8')
    (case / (label + '.stderr.log')).write_text(result.stderr, encoding='utf-8')
    receipt = case / (label + '.json')
    return {'exitCode': result.returncode, 'receipt': json.loads(receipt.read_text(encoding='utf-8')) if receipt.exists() else None}


async def child_run(args):
    from uap_worker import capabilities, skill_plan as plans, workflow_engine
    from uap_worker.common import WorkerError, digest
    case = Path(args.case).resolve(strict=True)
    expected = case / 'worker'
    if Path(os.environ.get('UAP_WORKER_DATA', '')).resolve() != expected:
        raise ValueError('Worker storage must be the selected isolated case directory')
    body, arguments = fixture()
    if args.variant == 'arguments':
        arguments['recordId'] = 'changed-record'
    elif args.variant == 'snapshot-id':
        body['context']['snapshotId'] = 'changed-snapshot'
    elif args.variant == 'snapshot-digest':
        body['context']['snapshotDigest'] = 'c' * 64
    async def authorize(context):
        append_event(case, 'controlled-authorization', {'revoked': args.variant == 'revoked'})
        if args.variant == 'revoked':
            raise WorkerError('AUTHORIZATION_REVOKED', 'Synthetic current authorization was revoked', 403)
        return {'allowed': True, 'policyRevision': 1}
    async def resolve(capability, context):
        await authorize(context)
        if capability != 'probe.read':
            raise WorkerError('CAPABILITY_DENIED', 'Only the synthetic read is registered', 403)
        return {'id': capability, 'effect': 'read', 'inputSchema': {'type': 'object'}, 'outputSchema': {'type': 'object'}}
    def crash(point, step):
        write_json(case / (args.label + '.json'), {'status': 'INJECTED_PROCESS_EXIT', 'pid': os.getpid(),
                   'point': point, 'stepId': step, 'exitCode': CRASH_EXIT, 'at': time.time()})
        os._exit(CRASH_EXIT)
    async def call(capability, inputs, context, idempotency_key, *, required_effect):
        if required_effect != 'read':
            raise WorkerError('WRITE_DENIED', 'Probe cannot perform a write', 403)
        await authorize(context)
        if args.hold and ':recovery-probe:read' in idempotency_key:
            write_json(case / 'hold-ready.json', {'pid': os.getpid(), 'at': time.time()})
            deadline = time.monotonic() + 35
            while not (case / 'hold-release').exists():
                if time.monotonic() > deadline:
                    raise WorkerError('PROBE_HOLD_TIMEOUT', 'Controlled concurrent dispatch did not release', 504)
                await asyncio.sleep(.1)
        with sqlite3.connect(case / 'controlled-reads.sqlite3') as db:
            db.execute('CREATE TABLE IF NOT EXISTS reads(id INTEGER PRIMARY KEY,invocation TEXT NOT NULL,pid INTEGER NOT NULL)')
            db.execute('INSERT INTO reads(invocation,pid) VALUES (?,?)', (idempotency_key, os.getpid()))
        append_event(case, 'controlled-read-returned', {'idempotencyKey': idempotency_key})
        if args.crash_point == 'tool-returned' and ':recovery-probe:read' in idempotency_key:
            crash('tool-returned-before-checkpoint', 'read')
        return {'capabilityId': capability, 'effect': 'read', 'argumentsDigest': digest(inputs),
                'result': {'recordId': inputs['recordId'], 'amount': '125.50', 'currency': 'CNY'},
                'sourceProvenance': {'sourceDigest': 'd' * 64, 'sourceMode': 'mock',
                                     'provider': 'controlled-process-probe', 'dataVersion': 'fixture-1'}}
    async def semantic(rules, inputs, dmn):
        append_event(case, 'controlled-feel-result', {'ruleIds': [r['id'] for r in rules]})
        return {'decisions': [{'id': rule['id'], 'status': 'pass', 'value': True} for rule in rules]}
    def emit(kind, payload):
        append_event(case, kind, payload)
        if payload['skillId'] == 'recovery-probe' and payload.get('stepId') == args.crash_step:
            if args.crash_point == 'before' and kind == 'skill-step-started':
                crash('before-step', args.crash_step)
            if args.crash_point == 'after' and kind == 'skill-step-completed':
                crash('after-checkpoint', args.crash_step)
    plans.reauthorize = authorize
    capabilities.reauthorize = authorize
    capabilities.resolve = resolve
    capabilities.call = call
    workflow_engine.semantic_decide = semantic
    try:
        result = await plans.run_plan(body['package']['skills'][0], arguments, body, 'stable-invocation',
                                      emit=emit, timeout_seconds=180, max_tools=32)
        write_json(case / (args.label + '.json'), {'status': 'COMPLETED', 'pid': os.getpid(), 'result': result})
        return 0
    except WorkerError as exc:
        write_json(case / (args.label + '.json'), {'status': 'DENIED', 'pid': os.getpid(),
                   'error': {'code': exc.code, 'status': exc.status}})
        return 2


def check(condition, description):
    if not condition:
        raise AssertionError(description)


def verify_recovery(before, resumed, expected_reads, actual_reads):
    check(before['encrypted'], 'All committed Skill checkpoint payloads must be AES encrypted')
    check(resumed['exitCode'] == 0, 'Resumed process must complete')
    receipt = resumed['receipt']
    check(receipt is not None and receipt['status'] == 'COMPLETED', 'Resume must persist its actual result')
    result = receipt['result']
    check(result['output'] == {'recordId': 'synthetic-record-1', 'amount': '125.50', 'currency': 'CNY'}, 'Actual business output changed')
    steps = {row['stepId']: row for row in result['steps']}
    persisted = {row['step_id'] for row in before['steps']} & set(ROOT_STEPS)
    check(all(steps[step]['reused'] for step in persisted), 'A committed root checkpoint was rerun')
    check(actual_reads == expected_reads, 'Read dispatch count does not match checkpoint/in-flight recovery')
    return {'rootCheckpointReuse': sorted(persisted), 'readDispatches': actual_reads,
            'steps': [{'id': row['stepId'], 'type': row['type'], 'reused': row['reused']} for row in result['steps']],
            'outputDigest': hashlib.sha256(json.dumps(result['output'], sort_keys=True).encode()).hexdigest()}


def concurrent_case(case, key):
    case.mkdir(parents=True)
    stdout = (case / 'first.stdout.log').open('w', encoding='utf-8')
    stderr = (case / 'first.stderr.log').open('w', encoding='utf-8')
    process = subprocess.Popen(child_command(case, 'first', hold=True), env=child_environment(case, key),
                               cwd=SOURCE, stdout=stdout, stderr=stderr)
    try:
        deadline = time.monotonic() + 25
        while not (case / 'hold-ready.json').exists():
            check(process.poll() is None, 'First dispatch exited before reaching controlled read')
            check(time.monotonic() < deadline, 'First dispatch did not reach controlled read')
            time.sleep(.1)
        second = run_child(case, key, 'concurrent')
        check(second['exitCode'] == 2 and second['receipt']['error']['code'] == 'SKILL_BUSY', 'Concurrent duplicate acquired live invocation')
    finally:
        (case / 'hold-release').write_text('release', encoding='utf-8')
        try:
            code = process.wait(timeout=45)
        except subprocess.TimeoutExpired:
            process.kill()
            code = process.wait()
        stdout.close(); stderr.close()
    check(code == 0, 'First duplicate-dispatch owner did not complete')
    check(read_count(case) == 2, 'Concurrent duplicate caused additional capability reads')
    return {'status': 'PASS', 'name': 'concurrent-duplicate', 'ownerExitCode': code,
            'duplicateError': second['receipt']['error']['code'], 'readDispatches': read_count(case)}


def negative_cases(case, key):
    initial = run_child(case, key, 'initial')
    check(initial['exitCode'] == 0, 'Baseline completed invocation failed')
    duplicate = run_child(case, key, 'duplicate')
    check(duplicate['exitCode'] == 0 and all(row['reused'] for row in duplicate['receipt']['result']['steps']), 'Completed duplicate failed to reuse checkpoints')
    results = [{'name': 'completed-duplicate', 'status': 'PASS', 'readDispatches': read_count(case)}]
    for variant, expected in [('revoked', 'AUTHORIZATION_REVOKED'), ('arguments', 'SKILL_BINDING_CHANGED'),
                              ('snapshot-id', 'SKILL_BINDING_CHANGED'), ('snapshot-digest', 'SKILL_BINDING_CHANGED')]:
        current = run_child(case, key, variant, variant=variant)
        actual = (current.get('receipt') or {}).get('error', {}).get('code')
        passed = current['exitCode'] == 2 and actual == expected and read_count(case) == 2
        results.append({'name': variant, 'status': 'PASS' if passed else 'FAIL', 'expectedCode': expected,
                        'actualCode': actual, 'exitCode': current['exitCode'], 'readDispatches': read_count(case)})
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--child', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--case', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--label', help=argparse.SUPPRESS)
    parser.add_argument('--crash-step', help=argparse.SUPPRESS)
    parser.add_argument('--crash-point', choices=['before', 'after', 'tool-returned'], help=argparse.SUPPRESS)
    parser.add_argument('--variant', choices=['revoked', 'arguments', 'snapshot-id', 'snapshot-digest'], help=argparse.SUPPRESS)
    parser.add_argument('--hold', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.child:
        if args.case is None or not args.label:
            parser.error('Internal child requires case and label')
        return asyncio.run(child_run(args))
    output = (args.output or SOURCE.parent / 'evidence' / ('skill-recovery-' + time.strftime('%Y%m%d-%H%M%S'))).absolute()
    if output.exists() or output.resolve().is_relative_to(SOURCE):
        parser.error('Output must be a new directory outside the source tree')
    output.mkdir(parents=True, mode=0o700)
    private = output / '.private'; private.mkdir(mode=0o700)
    key = base64.b64encode(os.urandom(32)).decode('ascii')
    key_path = private / 'synthetic-storage.key'; key_path.write_text(key, encoding='ascii'); key_path.chmod(0o600)
    report = {'classification': 'SYNTHETIC_REAL_PROCESS_SKILL_JOURNAL_RECOVERY',
              'startedAt': datetime.now(timezone.utc).isoformat(), 'status': 'RUNNING',
              'limitations': LIMITATIONS, 'storageKeySha256': hashlib.sha256(base64.b64decode(key)).hexdigest(),
              'cases': [], 'scriptSha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    write_json(output / 'summary.json', report)
    cases = [(step + '-' + point, step, point) for step in ROOT_STEPS for point in ('before', 'after')]
    cases.append(('read-in-flight', 'read', 'tool-returned'))
    prepared = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(run_child, output / name, key, 'crashed', step=step, point=point): (name, step, point) for name, step, point in cases}
        for future in as_completed(futures):
            name, step, point = futures[future]
            try:
                receipt = future.result(); state = journal_state(output / name)
                check(receipt['exitCode'] == CRASH_EXIT and (receipt['receipt'] or {}).get('status') == 'INJECTED_PROCESS_EXIT', 'Process did not reach requested exit injection')
                prepared.append((name, step, point, state, receipt['receipt']))
            except Exception as exc:
                report['cases'].append({'name': name, 'status': 'FAIL', 'error': str(exc)})
    write_json(output / 'summary.json', report)
    try:
        report['cases'].append(concurrent_case(output / 'concurrent-duplicate', key))
    except Exception as exc:
        report['cases'].append({'name': 'concurrent-duplicate', 'status': 'FAIL', 'error': str(exc)})
    try:
        report['cases'].extend(negative_cases(output / 'binding-and-revocation', key))
    except Exception as exc:
        report['cases'].append({'name': 'binding-and-revocation', 'status': 'FAIL', 'error': str(exc)})
    write_json(output / 'summary.json', report)
    expiry = max((row['lease_until'] for _, _, _, state, _ in prepared for row in state['leases'] if row['owner']), default=time.time()) + .25
    report['leaseRecovery'] = {'strategy': 'natural-expiration', 'lastLeaseExpiresAt': expiry, 'leaseSeconds': 240}
    write_json(output / 'summary.json', report)
    while time.time() < expiry:
        remaining = round(expiry - time.time(), 1)
        print(json.dumps({'phase': 'waiting-for-real-lease-expiration', 'remainingSeconds': remaining}), flush=True)
        time.sleep(min(15, max(.01, expiry - time.time())))
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(run_child, output / name, key, 'resumed'): (name, step, point, state, crashed) for name, step, point, state, crashed in prepared}
        for future in as_completed(futures):
            name, step, point, state, crashed = futures[future]
            record = {'name': name, 'stepId': step, 'point': point, 'crashedPid': crashed['pid'], 'crashExitCode': CRASH_EXIT}
            try:
                resumed = future.result()
                check(resumed['receipt']['pid'] != crashed['pid'], 'Resume must execute in a fresh process')
                record.update(verify_recovery(state, resumed, 3 if point == 'tool-returned' else 2, read_count(output / name)))
                record.update(status='PASS', resumedPid=resumed['receipt']['pid'])
            except Exception as exc:
                record.update(status='FAIL', error=str(exc))
            report['cases'].append(record)
            write_json(output / 'summary.json', report)
    report['status'] = 'PASS' if len(report['cases']) == 21 and all(row['status'] == 'PASS' for row in report['cases']) else 'FAIL'
    report['completedAt'] = datetime.now(timezone.utc).isoformat()
    report['counts'] = {status: sum(row['status'] == status for row in report['cases']) for status in ('PASS', 'FAIL')}
    write_json(output / 'summary.json', report)
    print(json.dumps({'status': report['status'], 'counts': report['counts'], 'summary': str(output / 'summary.json')}), flush=True)
    return 0 if report['status'] == 'PASS' else 1


if __name__ == '__main__':
    raise SystemExit(main())
