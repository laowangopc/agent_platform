"""Temporal-backed domain interpreter. All I/O and mutable policy checks live in activities."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import timedelta

from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError, TimeoutError as TemporalTimeoutError, CancelledError as TemporalCancelledError

with workflow.unsafe.imports_passed_through():
    import os
    import httpx
    from uap_worker.authorization import reauthorize
    from uap_worker.capabilities import call, registry, resolve
    from uap_worker.common import WorkerError, digest, redact, private_execution
    from uap_worker.connections import execute_action
    from uap_worker.execution import execute, approval_requirements, DEFAULT_TEMPLATE
    from uap_worker.rendering import render
    from uap_worker.results import validate_result
    from uap_worker.drafting import attach as attach_drafts, collect as collect_drafts

NODE_TYPES = {'start', 'end', 'rule', 'skill', 'agent', 'action', 'human', 'condition', 'parallel', 'wait', 'batch'}
ONCE = RetryPolicy(maximum_attempts=1)


def error_code(exc):
    current = exc
    for _ in range(12):
        if getattr(current, 'type', None):
            return current.type
        cause = getattr(current, 'cause', None)
        if cause is None:
            break
        current = cause
    return type(current).__name__


def failure(exc: WorkerError):
    return ApplicationError(exc.message, type=exc.code, non_retryable=True)


def nodes_by_id(outputs: dict) -> dict:
    """Stable latest output per node; invocation-keyed history remains authoritative."""
    latest = {}
    for invocation, value in outputs.items():
        parts = invocation.rsplit(':', 2)
        if len(parts) == 3:
            latest[parts[1]] = value
    return latest


@activity.defn
async def prepare_domain(body: dict) -> dict:
    try:
        await reauthorize(body['context'])
        package = body['package']
        selected = next((x for x in package.get('workflows', []) if x.get('id') == body.get('workflowId')), None)
        if not selected:
            raise WorkerError('WORKFLOW_NOT_FOUND', 'Selected workflow does not exist in the published package', 422)
        items = selected.get('nodes', [])
        nodes = {x.get('id'): x for x in items}
        starts = [x['id'] for x in items if x.get('type') == 'start']
        if not items or len(items) > 1000 or len(nodes) != len(items) or None in nodes or len(starts) != 1:
            raise WorkerError('WORKFLOW_GRAPH_INVALID', 'Workflow needs unique nodes and exactly one start node', 422)
        ends = {x['id'] for x in items if x.get('type') == 'end'}
        if not ends:
            raise WorkerError('WORKFLOW_GRAPH_INVALID', 'Workflow requires an end node', 422)
        edges, approval_nodes, write_nodes = {}, [], []
        for item in items:
            kind = item.get('type')
            if kind not in NODE_TYPES:
                raise WorkerError('WORKFLOW_NODE_UNSUPPORTED', 'Unsupported workflow node', 422)
            targets = list(item.get('next', []))
            targets.extend(item[k] for k in ('onTrue', 'onFalse', 'onTimeout', 'onError') if item.get(k))
            targets.extend(x.get('target') if isinstance(x, dict) else x for x in item.get('branches', []))
            targets.extend(item[k] for k in ('join', 'body') if item.get(k))
            if any(target not in nodes for target in targets):
                raise WorkerError('WORKFLOW_EDGE_INVALID', 'Workflow edge points to an unknown node', 422)
            if kind == 'end' and targets:
                raise WorkerError('WORKFLOW_EDGE_INVALID', 'End node cannot have outgoing edges', 422)
            if kind not in {'end', 'condition', 'parallel'} and len(item.get('next', [])) != 1:
                raise WorkerError('WORKFLOW_EDGE_INVALID', 'Sequential nodes require exactly one next edge', 422)
            if kind in {'rule', 'skill', 'agent', 'action'} and not any(x.get('id') == item.get(kind + 'Id') for x in package.get(kind + 's', [])):
                raise WorkerError('WORKFLOW_REFERENCE_INVALID', 'Node references an unknown package definition', 422)
            if kind == 'condition' and (not item.get('expression') or not item.get('onTrue') or not item.get('onFalse')):
                raise WorkerError('WORKFLOW_CONDITION_INVALID', 'Condition requires a FEEL expression and explicit onTrue/onFalse targets', 422)
            if kind == 'parallel' and (not item.get('branches') or not item.get('join') or len(item['branches']) > 16):
                raise WorkerError('WORKFLOW_PARALLEL_INVALID', 'Parallel node requires 1..16 branches and an explicit join node', 422)
            if kind == 'wait' and not 0 <= float(item.get('durationSeconds', item.get('seconds', -1))) <= 604800:
                raise WorkerError('WORKFLOW_WAIT_INVALID', 'Wait duration must be 0..604800 seconds', 422)
            if kind == 'batch' and (not item.get('body') or not item.get('join') or not 1 <= int(item.get('maxItems', 0)) <= 10000):
                raise WorkerError('WORKFLOW_BATCH_INVALID', 'Batch requires body, join and maxItems in 1..10000', 422)
            if not 1 <= int(item.get('maxIterations', 1)) <= 1000:
                raise WorkerError('WORKFLOW_BOUND_INVALID', 'Node maxIterations must be 1..1000', 422)
            if kind == 'skill':
                skill = next(x for x in package.get('skills', []) if x['id'] == item['skillId'])
                skill_index = {s['id']: s for s in package.get('skills', [])}
                allowed, queue = set(), [skill['id']]
                while queue:
                    sid = queue.pop()
                    if sid in allowed:
                        continue
                    if sid not in skill_index:
                        raise WorkerError('SKILL_DEPENDENCY_INVALID', 'Workflow Skill dependency does not exist', 422)
                    allowed.add(sid)
                    queue.extend(skill_index[sid].get('dependencies', []))
                scoped = {**package, 'agents': [{'skillIds': sorted(allowed)}]}
                requirements = await approval_requirements(scoped, None, body['context'])
                if requirements['requiresApproval']:
                    approval_nodes.append(item['id'])
                if requirements['hasWrite']:
                    write_nodes.append(item['id'])
            if kind == 'agent':
                requirements = await approval_requirements(package, item['agentId'], body['context'])
                if requirements['requiresApproval']:
                    approval_nodes.append(item['id'])
                if requirements['hasWrite']:
                    write_nodes.append(item['id'])
            if kind == 'action':
                action = next(x for x in package.get('actions', []) if x['id'] == item['actionId'])
                capability = await resolve(action['toolId'], body['context'])
                if action.get('requiresApproval') or (capability.get('effect') == 'write' and capability.get('approvalPolicy', 'human') == 'human'):
                    approval_nodes.append(item['id'])
                if action.get('effect') == 'write':
                    write_nodes.append(item['id'])
            edges[item['id']] = targets
        seen, queue = set(), [starts[0]]
        while queue:
            key = queue.pop()
            if key not in seen:
                seen.add(key)
                queue.extend(edges[key])
        if seen != set(nodes):
            raise WorkerError('WORKFLOW_UNREACHABLE', 'Workflow contains unreachable nodes', 422)
        # Runtime has a hard total-node budget even for author-defined bounded loops.
        return {'nodes': nodes, 'start': starts[0], 'approvalNodes': approval_nodes, 'writeNodes': write_nodes, 'packageDigest': digest(package), 'inputRevision': digest({'package': package, 'snapshotId': body['context'].get('snapshotId'), 'objects': body.get('objects', []), 'inputs': body.get('inputs', {})}), 'maxNodeExecutions': min(max(int(selected.get('maxNodeExecutions', 500)), 1), 2000)}
    except WorkerError as exc:
        raise failure(exc) from exc


@activity.defn
async def authorize_node(payload: dict) -> dict:
    try:
        decision = await reauthorize(payload['context'])
        if payload.get('decision') == 'approve' and payload.get('inputSchema') is not None:
            from .schemas import validate_business_inputs
            validate_business_inputs(payload['inputSchema'], payload.get('formData', {}))
        return decision
    except WorkerError as exc:
        raise failure(exc) from exc


async def semantic_decide(rules: list, inputs: dict, dmn: str | None = None) -> dict:
    base, token = os.getenv('UAP_SEMANTIC_BASE_URL', '').rstrip('/'), os.getenv('UAP_SERVICE_TOKEN')
    if not base or not token:
        raise WorkerError('SEMANTIC_NOT_CONFIGURED', 'Workflow rule/condition nodes require the actual semantic service', 503)
    try:
        async with httpx.AsyncClient(timeout=30, trust_env=False, follow_redirects=False) as client:
            response = await client.post(f'{base}/decide', headers={'X-UAP-Service-Token': token}, json={'rules': rules, 'inputs': inputs, 'dmn': dmn})
            response.raise_for_status()
            return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise WorkerError('WORKFLOW_RULE_FAILED', 'Semantic decision service failed; no rule pass is assumed', 502) from exc


@activity.defn
@private_execution
async def execute_node(payload: dict) -> dict:
    try:
        body, node = payload['body'], payload['node']
        context = {**body['context'], **payload.get('approvalContext', {})}
        await reauthorize(context)
        package, inputs = body['package'], payload['inputs']
        kind = node['type']
        if kind in {'rule', 'condition'}:
            rules = [{'id': node['id'], 'name': node.get('name', node['id']), 'expression': node['expression'], 'inputs': {}}] if kind == 'condition' else [x for x in package.get('rules', []) if x['id'] == node['ruleId']]
            result = await semantic_decide(rules, {**inputs, 'objects': body.get('objects', []), 'nodes': payload.get('outputs', {}), 'nodesById': nodes_by_id(payload.get('outputs', {}))}, package.get('dmn') if kind == 'rule' else None)
            if kind == 'condition':
                decisions = result.get('decisions', [])
                value = decisions[0].get('value') if len(decisions) == 1 else None
                if not isinstance(value, bool) or decisions[0].get('status') == 'unknown':
                    raise WorkerError('WORKFLOW_CONDITION_UNKNOWN', 'Condition produced missing, unknown, or non-boolean evidence', 422)
                result['branch'] = node['onTrue'] if value else node['onFalse']
            return {'status': 'COMPLETED', 'result': result}
        if kind == 'action':
            return await execute_action({'context': context, 'package': package, 'actionId': node['actionId'], 'inputs': inputs, 'target': node.get('target', {}), 'idempotencyKey': f"{context['runId']}:{payload['invocationId']}", 'expectedPackageVersion': package.get('version')})
        if kind in {'skill', 'agent'}:
            run_body = {**body, 'context': context, 'inputs': {**inputs, 'nodes': payload.get('outputs', {}), 'nodesById': nodes_by_id(payload.get('outputs', {}))}, 'decisions': payload.get('decisions', body.get('decisions', []))}
            if kind == 'agent':
                run_body['agentId'] = node['agentId']
                run_body['context'] = {**context, 'agentId': node['agentId']}
                if package.get('protocolVersion') == '2.0':
                    run_body['context']['workflowInvocationId'] = payload['invocationId']
                run_body['mode'] = node.get('mode', body.get('mode', 'deterministic'))
            else:
                selected = next(x for x in package['skills'] if x['id'] == node['skillId'])
                skill_index = {s['id']: s for s in package.get('skills', [])}
                allowed, queue = set(), [selected['id']]
                while queue:
                    sid = queue.pop()
                    if sid in allowed:
                        continue
                    if sid not in skill_index:
                        raise WorkerError('SKILL_DEPENDENCY_INVALID', 'Workflow Skill dependency does not exist', 422)
                    allowed.add(sid)
                    queue.extend(skill_index[sid].get('dependencies', []))
                run_body['package'] = {**package, 'agents': [{'id': '_workflow_skill', 'name': 'Workflow Skill', 'skillIds': sorted(allowed)}], 'workflows': []}
                run_body['agentId'] = '_workflow_skill'
                run_body['context'] = {**context, 'agentId': '_workflow_skill'}
                if package.get('protocolVersion') == '2.0':
                    run_body['context']['workflowInvocationId'] = payload['invocationId']
                run_body['mode'] = 'deterministic'
            # Repeated workflow invocations get distinct stable action keys.
            run_body['inputs'] = {**run_body['inputs'], 'idempotencyKeys': {tid: f"{context['runId']}:{payload['invocationId']}:{tid}" for skill in run_body['package'].get('skills', []) for tid in skill.get('toolIds', [])}}
            run_body['context']['ruleDecisions'] = run_body['decisions']
            if kind == 'agent':
                from .harness.graph import execute as execute_harness
                result = await execute_harness(run_body)
            else:
                result = await execute(run_body)
            if result.get('status') == 'WAITING_APPROVAL':
                raise WorkerError('WORKFLOW_APPROVAL_REQUIRED', 'Node execution requires its own persisted approval', 403)
            return result
        raise WorkerError('WORKFLOW_NODE_UNSUPPORTED', 'Node cannot execute as an activity', 422)
    except WorkerError as exc:
        raise failure(exc) from exc


@activity.defn
@private_execution
async def finish_domain(payload: dict) -> dict:
    try:
        body = payload['body']
        await reauthorize(body['context'])
        from .common import canonical
        result = {'summary': f"Workflow completed {len(payload['states'])} node invocations.", 'facts': body.get('objects', []), 'decisions': payload.get('decisions', []), 'citations': [{'id': f'node:{key}', 'kind': 'workflow_node', 'digest': digest(value)} for key, value in payload['outputs'].items()], 'limitations': ['Workflow completion does not imply that every business decision passed'], 'modelUsed': any(value.get('result', {}).get('modelUsed', False) for value in payload['outputs'].values()), 'nodes': payload['outputs']}
        attach_drafts(result, [value.get('result', {}) for value in payload['outputs'].values()])
        from .provenance import public_result
        public_result(result, body['context'], [s for value in payload['outputs'].values() for s in value.get('evidence', {}).get('sources', [])], body.get('objects', []))
        evidence = {'sourceMode': result['sourceMode'], 'sources': result['sources'], 'packageDigest': digest(body['package']), 'snapshotId': body['context'].get('snapshotId'), 'context': redact(body['context']), 'nodeStates': payload['states'], 'outputsDigest': digest(payload['outputs']), 'resultDigest': digest(result), 'generatedAt': payload['finishedAt']}
        report = body['package'].get('report', {})
        template = report.get('template') or DEFAULT_TEMPLATE
        evidence.update(validate_result(result, report.get('resultSchema')), templateDigest=digest(template.encode('utf-8')))
        html = render(template, {**result, 'result': result, 'objects': result['facts'], 'inputs': body.get('inputs', {}), 'title': report.get('title', 'Workflow Report'), 'evidence': evidence, 'evidenceDigest': digest(evidence)}, body['context'], report.get('resultSchema'), require_result=True)
        if len(canonical(result)) > 1_200_000:
            raise WorkerError('WORKFLOW_RESULT_LIMIT', 'Workflow result exceeds durable payload limit', 413)
        return {'status': 'COMPLETED', 'result': result, 'reportHtml': html['html'], 'artifactDigest': html['digest'], 'evidence': evidence}
    except WorkerError as exc:
        raise failure(exc) from exc


@workflow.defn
class DomainWorkflow:
    def __init__(self):
        self.state = 'CREATED'
        self.tenant_id = None
        self.context = {}
        self.states = {}
        self.pending = {}
        self.decisions = {}
        self.count = 0
        self.visits = {}
        self.cancelled = False
        self.branch_abort = False
        self.result = None
        self.reviewers = []

    @workflow.query
    def status(self) -> dict:
        return {'status': 'WAITING_APPROVAL' if self.pending and not self.cancelled and self.state in {'RUNNING', 'WAITING_APPROVAL'} else self.state, 'tenantId': self.tenant_id, 'nodeStates': self.states, 'pendingApprovals': self.pending if self.state in {'RUNNING', 'WAITING_APPROVAL'} else {}, 'nodeExecutions': self.count, 'result': self.result}

    @workflow.update
    async def approve(self, signal: dict) -> dict:
        node_id = signal.get('nodeId')
        approval = self.pending.get(node_id)
        if signal.get('tenantId') != self.tenant_id or not approval or node_id in self.decisions or signal.get('expectedRevision') != approval['revision'] or signal.get('decision') not in {'approve', 'reject'} or not signal.get('subject'):
            raise ApplicationError('Approval identity, node state or input revision is stale', type='APPROVAL_INVALID', non_retryable=True)
        authorization = await workflow.execute_activity(authorize_node, {'context': {**self.context, 'subject': signal['subject'], 'roles': signal.get('roles', []), 'operation': 'approve'}, 'decision': signal['decision'], 'inputSchema': approval.get('inputSchema'), 'formData': signal.get('formData', {})}, start_to_close_timeout=timedelta(seconds=15), retry_policy=ONCE)
        policy = approval.get('reviewPolicy', {})
        roles = authorization.get('roles', signal.get('roles', []))
        if policy.get('roles') and not set(policy['roles']).intersection(roles):
            raise ApplicationError('Current reviewer does not hold a required task role', type='REVIEW_ROLE_REQUIRED', non_retryable=True)
        if policy.get('distinctFromSubmitter') and signal['subject'] == self.context.get('subject'):
            raise ApplicationError('A different reviewer is required', type='SEPARATE_REVIEWER_REQUIRED', non_retryable=True)
        if policy.get('distinctFromPrevious') and signal['subject'] in self.reviewers:
            raise ApplicationError('This stage requires another reviewer', type='SEPARATE_REVIEWER_REQUIRED', non_retryable=True)
        if node_id in self.decisions or node_id not in self.pending:
            raise ApplicationError('Approval was concurrently resolved', type='APPROVAL_STALE', non_retryable=True)
        self.reviewers.append(signal['subject'])
        self.decisions[node_id] = {'decision': signal['decision'], 'subject': signal['subject'], 'revision': signal['expectedRevision'], 'formData': signal.get('formData', {})}
        return {'status': 'RECORDED', 'nodeId': node_id}

    @workflow.update
    async def cancel(self, signal: dict) -> dict:
        if signal.get('tenantId') != self.tenant_id or not signal.get('subject'):
            raise ApplicationError('Cancellation identity denied', type='IDENTITY_DENIED', non_retryable=True)
        await workflow.execute_activity(authorize_node, {'context': {**self.context, 'subject': signal['subject'], 'roles': signal.get('roles', []), 'operation': 'cancel'}}, start_to_close_timeout=timedelta(seconds=15), retry_policy=ONCE)
        self.cancelled = True
        self.state = 'CANCELLING'
        return {'status': self.state, 'note': 'An in-flight external effect must complete or be reconciled; cancellation is not a rollback'}

    async def check(self, context):
        if self.cancelled:
            raise ApplicationError('Workflow was cancelled', type='WORKFLOW_CANCELLED', non_retryable=True)
        if self.branch_abort:
            raise ApplicationError('A parallel branch failed; no further nodes may start', type='WORKFLOW_PARALLEL_ABORT', non_retryable=True)
        return await workflow.execute_activity(authorize_node, {'context': context}, start_to_close_timeout=timedelta(seconds=15), retry_policy=ONCE)

    async def approval(self, key, node, revision, context, drafts=None):
        self.pending[key] = {'nodeId': node['id'], 'invocationId': key, 'revision': revision, 'status': 'WAITING_APPROVAL', 'inputSchema': node.get('inputSchema'), 'snapshotDigest': context.get('snapshotDigest'), 'evidenceBinding': revision, 'reviewPolicy': node.get('reviewPolicy', {}), 'instructions': node.get('instructions', '')}
        documents = drafts or []
        self.pending[key].update(draftDigests=[d['draftDigest'] for d in documents], draftDigest=documents[-1]['draftDigest'] if documents else '', documentDrafts=documents)
        self.states[key]['status'] = 'WAITING_APPROVAL'
        self.state = 'WAITING_APPROVAL'
        try:
            await workflow.wait_condition(lambda: key in self.decisions or self.cancelled or self.branch_abort, timeout=timedelta(seconds=min(max(int(node.get('approvalTimeoutSeconds', 604800)), 1), 604800)))
        except asyncio.TimeoutError as exc:
            self.pending.pop(key, None)
            self.states[key]['status'] = 'APPROVAL_EXPIRED'
            raise ApplicationError('Node approval expired', type='APPROVAL_EXPIRED', non_retryable=True) from exc
        if self.cancelled or self.branch_abort:
            self.pending.pop(key, None)
        await self.check(context)
        decision = self.decisions.pop(key)
        self.pending.pop(key, None)
        if decision['decision'] != 'approve':
            self.states[key]['status'] = 'REJECTED'
            raise ApplicationError('Node approval rejected', type='APPROVAL_REJECTED', non_retryable=True)
        self.state = 'RUNNING'
        return {'approvalState': 'APPROVED', 'approvalSubject': decision['subject'], 'approvalRevision': revision, 'formData': decision.get('formData', {}), 'snapshotDigest': context.get('snapshotDigest')}

    def item_path(self, root, path):
        value = root
        for field in path.split('.') if path else []:
            if not isinstance(value, dict) or field not in value:
                raise ApplicationError('Batch item path is missing', type='WORKFLOW_BATCH_PATH', non_retryable=True)
            value = value[field]
        return value

    async def walk(self, key, stop, inputs, outputs, body, prepared, scope='root'):
        while key and key != stop:
            await self.check(body['context'])
            node = prepared['nodes'][key]
            self.count += 1
            visit_key = f'{scope}:{key}'
            self.visits[visit_key] = self.visits.get(visit_key, 0) + 1
            if self.count > prepared['maxNodeExecutions'] or self.visits[visit_key] > int(node.get('maxIterations', 1)):
                raise ApplicationError('Workflow node execution budget exhausted', type='WORKFLOW_NODE_BUDGET', non_retryable=True)
            invocation = f'{visit_key}:{self.visits[visit_key]}'
            self.states[invocation] = {'nodeId': key, 'status': 'RUNNING', 'startedAt': workflow.now().isoformat()}
            kind, approval = node['type'], {}
            revision = digest({'base': prepared['inputRevision'], 'node': node, 'inputs': inputs, 'priorOutputs': outputs, 'invocation': invocation})
            write_started = False
            try:
                if kind == 'human' or node.get('requiresApproval') is True or key in prepared['approvalNodes']:
                    approval = await self.approval(invocation, node, revision, body['context'], collect_drafts([v.get('result', {}) for v in outputs.values()]))
                if kind in {'rule', 'skill', 'agent', 'action', 'condition'}:
                    if kind == 'action' and not approval:
                        action = next(x for x in body['package'].get('actions', []) if x['id'] == node['actionId'])
                        if action.get('requiresApproval'):
                            approval = await self.approval(invocation, node, revision, body['context'], collect_drafts([v.get('result', {}) for v in outputs.values()]))
                    write_started = key in prepared['writeNodes']
                    value = await workflow.execute_activity(execute_node, {'body': body, 'node': node, 'inputs': {**inputs, **node.get('inputs', {})}, 'outputs': outputs, 'decisions': body.get('decisions', []) + [d for prior in outputs.values() for d in prior.get('result', {}).get('decisions', [])], 'approvalContext': approval, 'invocationId': invocation}, start_to_close_timeout=timedelta(seconds=210), retry_policy=RetryPolicy(maximum_attempts=3, initial_interval=timedelta(seconds=250)) if kind == 'agent' and key not in prepared['writeNodes'] else ONCE)
                    write_started = False
                    outputs[invocation] = value
                    if value.get('status') != 'COMPLETED':
                        raise ApplicationError('Node did not produce a completed result', type='WORKFLOW_NODE_INCOMPLETE', non_retryable=True)
                    if kind == 'condition':
                        next_key = value['result']['branch']
                    else:
                        next_key = node.get('next', [None])[0]
                elif kind == 'wait':
                    try:
                        await workflow.wait_condition(lambda: self.cancelled or self.branch_abort, timeout=timedelta(seconds=float(node.get('durationSeconds', node.get('seconds', 0)))))
                    except asyncio.TimeoutError:
                        pass
                    await self.check(body['context'])
                    outputs[invocation] = {'status': 'COMPLETED', 'durationSeconds': node.get('durationSeconds', node.get('seconds', 0))}
                    next_key = node['next'][0]
                elif kind == 'parallel':
                    async def branch(index, target):
                        branch_outputs = deepcopy(outputs)
                        try:
                            await self.walk(target, node['join'], deepcopy(inputs), branch_outputs, body, prepared, f'{invocation}:branch{index}')
                        except BaseException:
                            self.branch_abort = True
                            raise
                        return branch_outputs
                    tasks = [asyncio.create_task(branch(index, item.get('target') if isinstance(item, dict) else item)) for index, item in enumerate(node['branches'])]
                    # Let already-started effects finish; stop siblings at their next boundary.
                    branches = await asyncio.gather(*tasks, return_exceptions=True)
                    for branch_outputs in branches:
                        if isinstance(branch_outputs, dict):
                            outputs.update(branch_outputs)
                    errors = [v for v in branches if isinstance(v, BaseException)]
                    if errors:
                        uncertain = next((v for v in errors if error_code(v) == 'UNKNOWN_EFFECT'), None)
                        raise uncertain or errors[0]
                    for branch_outputs in branches:
                        outputs.update(branch_outputs)
                    outputs[invocation] = {'status': 'COMPLETED', 'branches': len(branches)}
                    next_key = node['join']
                elif kind == 'batch':
                    items = self.item_path({'inputs': inputs, 'nodes': outputs}, node.get('itemsPath', 'inputs.items'))
                    if not isinstance(items, list) or len(items) > int(node['maxItems']):
                        raise ApplicationError('Batch item count exceeds declared bound', type='WORKFLOW_BATCH_LIMIT', non_retryable=True)
                    for index, item in enumerate(items):
                        await self.walk(node['body'], node['join'], {**inputs, 'item': item, 'itemIndex': index}, outputs, body, prepared, f'{invocation}:item{index}')
                    outputs[invocation] = {'status': 'COMPLETED', 'items': len(items)}
                    next_key = node['next'][0]
                else:
                    outputs[invocation] = {'status': 'COMPLETED', 'type': kind, 'approval': approval, 'formData': approval.get('formData', {})}
                    next_key = node['next'][0] if kind != 'end' else None
                self.states[invocation].update(status='COMPLETED', completedAt=workflow.now().isoformat(), outputDigest=digest(outputs.get(invocation)))
                if len(str(outputs)) > 1_000_000:
                    raise ApplicationError('Workflow evidence exceeds payload budget', type='WORKFLOW_PAYLOAD_LIMIT', non_retryable=True)
                key = next_key
            except Exception as exc:
                error_type = error_code(exc)
                cause = exc
                uncertain = False
                for _ in range(12):
                    uncertain = uncertain or isinstance(cause, (TemporalTimeoutError, TemporalCancelledError, asyncio.TimeoutError))
                    cause = getattr(cause, 'cause', None)
                    if cause is None:
                        break
                if write_started and uncertain:
                    self.states[invocation].update(status='UNKNOWN_EFFECT', errorType='UNKNOWN_EFFECT')
                    raise ApplicationError('Write activity ended without a verified receipt; reconcile the source before retrying', type='UNKNOWN_EFFECT', non_retryable=True) from exc
                self.states[invocation].update(status='FAILED', errorType=error_type)
                # Unknown external effects must never be routed into a branch that can replay them.
                if error_type == 'UNKNOWN_EFFECT' or kind == 'action' or key in prepared['writeNodes']:
                    raise
                recovery = node.get('onTimeout') if error_type == 'APPROVAL_EXPIRED' else node.get('onError')
                if not recovery:
                    raise
                outputs[invocation] = {'status': 'FAILED', 'errorType': error_type}
                key = recovery
        if stop and key != stop:
            raise ApplicationError('Branch terminated without reaching its explicit join', type='WORKFLOW_JOIN_MISSING', non_retryable=True)

    @workflow.run
    async def run(self, body: dict) -> dict:
        self.context = body['context']
        self.tenant_id = self.context['tenantId']
        prepared = await workflow.execute_activity(prepare_domain, body, start_to_close_timeout=timedelta(seconds=20), retry_policy=ONCE)
        self.state = 'RUNNING'
        outputs = {}
        try:
            await self.walk(prepared['start'], None, body.get('inputs', {}), outputs, body, prepared)
            await self.check(body['context'])
            decisions = body.get('decisions', []) + [d for value in outputs.values() for d in value.get('result', {}).get('decisions', [])]
            self.result = await workflow.execute_activity(finish_domain, {'body': body, 'outputs': outputs, 'states': self.states, 'decisions': decisions, 'finishedAt': workflow.now().isoformat()}, start_to_close_timeout=timedelta(seconds=30), retry_policy=ONCE)
            self.state = self.result['status']
            return self.result
        except asyncio.CancelledError:
            unfinished_writes = any(v.get('status') in {'RUNNING', 'UNKNOWN_EFFECT'} and v.get('nodeId') in prepared['writeNodes'] for v in self.states.values())
            self.state = 'UNKNOWN_EFFECT' if unfinished_writes else 'CANCELLED'
            raise
        except Exception as exc:
            error_type = error_code(exc)
            self.state = 'UNKNOWN_EFFECT' if error_type == 'UNKNOWN_EFFECT' else 'CANCELLED' if self.cancelled else {'APPROVAL_REJECTED': 'REJECTED', 'APPROVAL_EXPIRED': 'APPROVAL_EXPIRED'}.get(error_type, 'FAILED')
            self.result = {'status': self.state, 'errorType': error_type, 'nodeStates': self.states, 'outputs': outputs, 'limitations': ['An unfinished external action requires source-system reconciliation; cancellation does not undo an effect']}
            return self.result
