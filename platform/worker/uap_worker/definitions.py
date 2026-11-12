"""Publication-time executable definition validation, called only by authenticated Core."""
from __future__ import annotations

import re
import math
from . import capabilities
from .common import WorkerError, canonical
from .schemas import check_schema, check_business_form_schema
from .action_policy import validate_policy
from .results import result_schema


def _definitions(package: dict, key: str) -> dict:
    values = package.get(key, [])
    if not isinstance(values, list) or len(values) > 1000 or any(not isinstance(v, dict) for v in values):
        raise WorkerError('DEFINITION_INVALID', f'{key} must be a bounded list of definitions', 422)
    indexed = {}
    for value in values:
        identity = value.get('id')
        if not isinstance(identity, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}', identity) or identity in indexed:
            raise WorkerError('DEFINITION_ID_INVALID', f'{key} requires unique stable ASCII identifiers', 422)
        indexed[identity] = value
    return indexed


def _strings(value, label, limit=128):
    if not isinstance(value, list) or len(value) > limit or any(not isinstance(v, str) for v in value) or len(set(value)) != len(value):
        raise WorkerError('DEFINITION_REFERENCE_INVALID', f'{label} must be a bounded unique list of strings', 422)
    return value


def validate_definitions(body: dict) -> dict:
    # Core authenticates this publishing operation; there is intentionally no runId.
    context, package = body.get('context', {}), body.get('package', {})
    if not isinstance(context, dict) or not context.get('tenantId') or not context.get('subject') or not isinstance(package, dict):
        raise WorkerError('DEFINITION_CONTEXT_REQUIRED', 'Trusted Core tenant and subject are required', 422)
    if len(canonical(package)) > 4_000_000:
        raise WorkerError('DEFINITION_SIZE_LIMIT', 'Package definitions exceed 4 MB', 413)
    from .jsonld_contexts import validate_contexts
    validate_contexts(package)
    skills, agents, actions, workflows = (_definitions(package, key) for key in ('skills', 'agents', 'actions', 'workflows'))
    rules = _definitions(package, 'rules')
    report = package.get('report', {})
    if not isinstance(report, dict):
        raise WorkerError('REPORT_DEFINITION_INVALID', 'report must be an object', 422)
    result_schema(report.get('resultSchema'))
    from .drafting import validate_templates
    validate_templates(package)
    configured = capabilities.registry()
    trusted = body.get('trustedBindings', [])
    if not isinstance(trusted, list) or len(trusted) > 1000:
        raise WorkerError('CAPABILITY_BINDING_INVALID', 'Trusted bindings must be a bounded list', 422)
    for spec in trusted:
        if not isinstance(spec, dict) or not isinstance(spec.get('id'), str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}', spec['id']) or spec['id'] in configured or '_secrets' in spec or spec.get('adapter') == 'sandbox':
            raise WorkerError('CAPABILITY_COLLISION', 'Trusted bindings cannot contain secrets or override a server capability', 422)
        configured[spec['id']] = dict(spec)
    for definition in [*actions.values(), *workflows.values()]:
        if 'inputSchema' in definition:
            check_schema(definition['inputSchema'], 'Business operation inputSchema')
    for definition in workflows.values():
        for node in definition.get('nodes', []):
            if 'inputSchema' in node:
                check_schema(node['inputSchema'], 'Workflow human inputSchema')
    app = package.get('businessApp', {})
    if not isinstance(app, dict):
        raise WorkerError('BUSINESS_APP_INVALID', 'businessApp must be an object', 422)
    if 'inputSchema' in app:
        check_business_form_schema(app['inputSchema'], 'Business application inputSchema')
    used = set()
    for sid, skill in skills.items():
        if skill.get('outputMode') not in {None,'last'}:
            raise WorkerError('SKILL_OUTPUT_MODE_INVALID','Unsupported legacy Skill output selection',422)
        from .skill_plan import compile_plan
        compile_plan(skill, package)
        for field in ('inputSchema', 'outputSchema'):
            check_schema(skill.get(field, {'type': 'object'}), f'{sid}.{field}')
        tools = _strings(skill.get('toolIds', []), 'Skill tools')
        dependencies = _strings(skill.get('dependencies', []), 'Skill dependencies')
        if any(d not in skills or d == sid for d in dependencies):
            raise WorkerError('SKILL_DEPENDENCY_INVALID', 'Skill dependency does not exist or refers to itself', 422)
        used.update(tools)
        if package.get('protocolVersion') == '2.0' and skill.get('skillSpec') and any(configured.get(t, {}).get('effect') != 'read' for t in tools):
            raise WorkerError('SKILL_WRITE_DENIED', 'Executable Skill plans may reference only registered read capabilities', 403)
    visiting, visited = set(), set()
    def dependency_walk(sid):
        if sid in visiting:
            raise WorkerError('SKILL_DEPENDENCY_CYCLE', 'Skill dependency graph contains a cycle', 422)
        if sid in visited:
            return
        if len(visiting) >= 64:
            raise WorkerError('SKILL_DEPENDENCY_DEPTH', 'Skill dependency depth exceeds 64', 422)
        visiting.add(sid)
        for dep in skills[sid].get('dependencies', []):
            dependency_walk(dep)
        visiting.remove(sid)
        visited.add(sid)
    for sid in skills:
        dependency_walk(sid)
    for aid, agent in agents.items():
        allowed = set(_strings(agent.get('skillIds', []), 'Agent Skills'))
        if not allowed.issubset(skills) or any(dep not in allowed for sid in allowed for dep in skills[sid].get('dependencies', [])):
            raise WorkerError('AGENT_SKILL_INVALID', 'Agent whitelist must include every referenced Skill and dependency', 422)
        budget = agent.get('budget', {})
        bounds = {'maxSteps': 12, 'maxToolCalls': 32, 'maxTokens': 100000, 'timeoutSeconds': 180}
        if not isinstance(budget, dict) or set(budget) - set(bounds) or any(isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= bounds[k] for k, v in budget.items()):
            raise WorkerError('AGENT_BUDGET_INVALID', 'Agent budget has unknown keys or exceeds a hard runtime bound', 422)
        collaboration = agent.get('collaboration', {})
        if not isinstance(collaboration, dict) or set(collaboration) - {'agents', 'maxDepth'}:
            raise WorkerError('AGENT_COLLABORATION_INVALID', 'Collaboration supports agents and maxDepth only', 422)
        peers = _strings(collaboration.get('agents', []), 'Expert Agents', 8)
        depth = collaboration.get('maxDepth', 2)
        if any(p not in agents or p == aid for p in peers) or isinstance(depth, bool) or not isinstance(depth, int) or not 0 <= depth <= 3:
            raise WorkerError('AGENT_COLLABORATION_INVALID', 'Expert references or depth are invalid', 422)
    for action in actions.values():
        tid = action.get('toolId')
        if not isinstance(tid, str) or action.get('effect') not in {'read', 'write'} or not isinstance(action.get('requiresApproval'), bool):
            raise WorkerError('ACTION_INVALID', 'Action requires toolId, explicit effect and requiresApproval boolean', 422)
        validate_policy(action.get('policy', {}))
        if tid not in configured or configured[tid].get('effect') != action['effect']:
            raise WorkerError('ACTION_CAPABILITY_MISMATCH', 'Action effect differs from the registered capability', 422)
        used.add(tid)
    manifest = []
    for tid in sorted(used):
        spec = configured.get(tid)
        if not isinstance(spec, dict) or spec.get('effect') not in {'read', 'write'} or spec.get('adapter') not in {'knowledge', 'semantic', 'ontology', 'reasoning', 'decision', 'document', 'sandbox', 'csv', 'sqlite', 'postgresql', 'mysql', 'http', 'mcp', 'banking', 'recommendation'}:
            raise WorkerError('CAPABILITY_NOT_REGISTERED', 'Referenced capability has no supported registered adapter/effect', 422)
        if spec.get('adapter') in {'banking','recommendation'} and (tid not in capabilities.registry() or spec['effect']!='read'):
            raise WorkerError('BANK_CAPABILITY_DENIED','银行工具仅允许已登记的只读能力',403)
        if spec.get('adapter') == 'reasoning' and (tid != 'semantic.reason' or spec['effect'] != 'read'):
            raise WorkerError('REASONING_CAPABILITY_DENIED', 'Only the built-in read-only semantic.reason capability uses this adapter', 403)
        for grant in ('tenants', 'subjects'):
            if grant in spec:
                _strings(spec[grant], f'Capability {grant}', 1000)
        if spec.get('tenants') and context['tenantId'] not in spec['tenants'] or spec.get('subjects') and context['subject'] not in spec['subjects']:
            raise WorkerError('CAPABILITY_SCOPE_DENIED', 'Package references a capability outside the publishing identity grants', 403)
        if spec['effect'] == 'write':
            policy = spec.get('approvalPolicy', 'human')
            if policy not in {'human', 'automatic'} or policy == 'automatic' and not (spec.get('tenants') and spec.get('subjects')):
                raise WorkerError('CAPABILITY_POLICY_INVALID', 'Automatic write requires explicit tenant and subject grants', 422)
        if spec.get('adapter') == 'sandbox' and (spec['effect'] != 'read' or not isinstance(spec.get('script'), str) or not 1 <= len(spec['script']) <= 100000):
            raise WorkerError('SANDBOX_POLICY_INVALID', 'Sandbox requires a bounded administrator script and read-only effect', 422)
        if spec.get('adapter') == 'sandbox' and (not isinstance(spec.get('image'), str) or not re.fullmatch(r'[^\s]+@sha256:[a-f0-9]{64}', spec['image'])):
            raise WorkerError('SANDBOX_POLICY_INVALID', 'Sandbox capability image must be pinned by a SHA256 digest', 422)
        for field in ('inputSchema', 'outputSchema'):
            check_schema(spec.get(field, {'type': 'object'}), f'{tid}.{field}')
        manifest.append(capabilities.safe_spec(tid, spec))
    def collaboration_walk(aid, path=()):
        if aid in path or len(path) > 3:
            raise WorkerError('AGENT_COLLABORATION_CYCLE', 'Expert graph is recursive or exceeds depth three', 422)
        for peer in agents[aid].get('collaboration', {}).get('agents', []):
            tool_ids = [t for sid in agents[peer].get('skillIds', []) for t in skills[sid].get('toolIds', [])]
            if any(configured[t].get('effect') != 'read' for t in tool_ids):
                raise WorkerError('AGENT_EXPERT_WRITE_DENIED', 'Delegated experts must have read-only Skills', 422)
            collaboration_walk(peer, (*path, aid))
    for aid in agents:
        collaboration_walk(aid)
    for definition in workflows.values():
        nodes = _definitions(definition, 'nodes')
        if len([n for n in nodes.values() if n.get('type') == 'start']) != 1 or not any(n.get('type') == 'end' for n in nodes.values()):
            raise WorkerError('WORKFLOW_GRAPH_INVALID', 'Workflow requires exactly one start and at least one end', 422)
        maximum = definition.get('maxNodeExecutions', 500)
        if isinstance(maximum, bool) or not isinstance(maximum, int) or not 1 <= maximum <= 2000:
            raise WorkerError('WORKFLOW_BOUND_INVALID', 'Workflow node budget must be an integer in 1..2000', 422)
        edges = {}
        for node in nodes.values():
            kind = node.get('type')
            if kind not in {'start', 'end', 'rule', 'skill', 'agent', 'action', 'human', 'condition', 'parallel', 'wait', 'batch'}:
                raise WorkerError('WORKFLOW_NODE_UNSUPPORTED', 'Unsupported workflow node', 422)
            targets = _strings(node.get('next', []), 'Workflow next edges', 16)
            if kind == 'end' and targets or kind not in {'end', 'condition', 'parallel'} and len(targets) != 1:
                raise WorkerError('WORKFLOW_EDGE_INVALID', 'Sequential nodes require one continuation and end nodes none', 422)
            references = {'rule': rules, 'skill': skills, 'agent': agents, 'action': actions}
            if kind in references and node.get(kind + 'Id') not in references[kind]:
                raise WorkerError('WORKFLOW_REFERENCE_INVALID', 'Workflow references an unknown executable definition', 422)
            extra = [node[k] for k in ('onTrue', 'onFalse', 'onError', 'onTimeout', 'join', 'body') if node.get(k)]
            branches = node.get('branches', [])
            if not isinstance(branches, list) or len(branches) > 16 or any(not isinstance(v, (dict, str)) for v in branches):
                raise WorkerError('WORKFLOW_PARALLEL_INVALID', 'Parallel branches must be a bounded list', 422)
            extra.extend(v.get('target') if isinstance(v, dict) else v for v in branches)
            if any(not isinstance(target, str) or target not in nodes for target in targets + extra):
                raise WorkerError('WORKFLOW_EDGE_INVALID', 'Workflow edge targets an unknown node', 422)
            if kind == 'end' and extra:
                raise WorkerError('WORKFLOW_EDGE_INVALID', 'End nodes cannot have outgoing edges', 422)
            if kind == 'condition' and (not isinstance(node.get('expression'), str) or not node['expression'] or not node.get('onTrue') or not node.get('onFalse')):
                raise WorkerError('WORKFLOW_CONDITION_INVALID', 'Condition requires FEEL expression and both branches', 422)
            if kind == 'parallel' and (not branches or not node.get('join')):
                raise WorkerError('WORKFLOW_PARALLEL_INVALID', 'Parallel requires branches and explicit join', 422)
            if kind == 'wait':
                duration = node.get('durationSeconds', node.get('seconds'))
                if isinstance(duration, bool) or not isinstance(duration, (float, int)) or not math.isfinite(duration) or not 0 <= duration <= 604800:
                    raise WorkerError('WORKFLOW_WAIT_INVALID', 'Wait duration must be 0..604800 seconds', 422)
            if kind == 'batch':
                bound = node.get('maxItems')
                if not node.get('body') or not node.get('join') or isinstance(bound, bool) or not isinstance(bound, int) or not 1 <= bound <= 10000:
                    raise WorkerError('WORKFLOW_BATCH_INVALID', 'Batch requires body, join and maxItems 1..10000', 422)
            iterations = node.get('maxIterations', 1)
            if isinstance(iterations, bool) or not isinstance(iterations, int) or not 1 <= iterations <= 1000:
                raise WorkerError('WORKFLOW_BOUND_INVALID', 'Node maxIterations must be 1..1000', 422)
            if 'requiresApproval' in node and not isinstance(node['requiresApproval'], bool):
                raise WorkerError('WORKFLOW_APPROVAL_INVALID', 'requiresApproval must be a boolean', 422)
            if 'inputSchema' in node:
                check_schema(node['inputSchema'], 'Human task inputSchema')
            if 'reviewPolicy' in node:
                policy = node['reviewPolicy']
                if not isinstance(policy, dict) or set(policy) - {'roles', 'distinctFromSubmitter', 'distinctFromPrevious'}:
                    raise WorkerError('WORKFLOW_REVIEW_POLICY_INVALID', 'Review policy contains unsupported fields', 422)
                roles = _strings(policy.get('roles', []), 'Review roles', 4)
                if set(roles) - {'ADMIN', 'BUILDER', 'OPERATOR', 'REVIEWER'} or any(not isinstance(policy[k], bool) for k in ('distinctFromSubmitter', 'distinctFromPrevious') if k in policy):
                    raise WorkerError('WORKFLOW_REVIEW_POLICY_INVALID', 'Review policy roles or separation flags are invalid', 422)
            edges[node['id']] = targets + extra
        reached, pending = set(), [next(n['id'] for n in nodes.values() if n['type'] == 'start')]
        while pending:
            nid = pending.pop()
            if nid not in reached:
                reached.add(nid)
                pending.extend(edges[nid])
        if reached != set(nodes):
            raise WorkerError('WORKFLOW_UNREACHABLE', 'Workflow has unreachable nodes', 422)
    return {'valid': True, 'capabilities': manifest, 'limitations': ['Definition validation verifies schemas, references and grants; it does not claim live source connectivity or workflow acceptance.']}
