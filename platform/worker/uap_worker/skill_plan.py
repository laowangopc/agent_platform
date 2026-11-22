"""Versioned, bounded Skill plans. Instructions never grant executable authority.

The journal is an execution checkpoint, not a second business workflow. Only
read operations run here; human waits and writes remain governed workflow actions.
"""
from __future__ import annotations

import asyncio
import base64
from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, Inexact, ROUND_HALF_EVEN, ROUND_HALF_UP, localcontext
import json
import re
import time
import uuid
from typing import Awaitable, Callable

from . import capabilities
from .authorization import reauthorize
from .common import WorkerError, canonical, digest
from . import state_db
from .schemas import check_schema, validate_value
from .storage_crypto import StorageCipher

STEP_TYPES = {'validate', 'bind', 'tool', 'rule', 'condition', 'skill', 'assert', 'return'}
NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z')
PATH = re.compile(r'(?:input|steps\.[A-Za-z0-9][A-Za-z0-9_-]{0,127})(?:\.[A-Za-z0-9_-]+)*\Z')
MISSING = object()
UNIT_SCALES = {
    'length': {'mm': '0.001', 'cm': '0.01', 'm': '1', 'km': '1000'},
    'mass': {'mg': '0.000001', 'g': '0.001', 'kg': '1', 't': '1000'},
    'time': {'ms': '0.001', 's': '1', 'min': '60', 'h': '3600', 'd': '86400'},
    'ratio': {'ratio': '1', '%': '0.01', 'permille': '0.001', 'basis_point': '0.0001'},
    'count': {'one': '1', 'thousand': '1000', 'ten_thousand': '10000', 'million': '1000000'},
    'amount': {'one': '1', 'thousand': '1000', 'ten_thousand': '10000', 'million': '1000000', 'hundred_million': '100000000'},
}


def enabled(package: dict) -> bool:
    return package.get('protocolVersion') == '2.0'


def entry_skills(skills: dict, package: dict) -> list[str]:
    if not enabled(package): return list(skills)
    nested = {step.get('skillId') for skill in skills.values() for step in skill.get('skillSpec', {}).get('steps', []) if step.get('type') == 'skill'}
    return [sid for sid in skills if sid not in nested]


def fail(code: str, message: str, status: int = 422):
    raise WorkerError(code, message, status)


def reference(value: object) -> None:
    if not isinstance(value, dict) or len(value) != 1 or not ({'$literal', '$path'} & set(value)):
        fail('SKILL_REFERENCE_INVALID', 'A Skill value must be an explicit $literal or $path reference')
    if '$path' in value and (not isinstance(value['$path'], str) or not PATH.fullmatch(value['$path'])):
        fail('SKILL_REFERENCE_INVALID', 'Skill references may read only input or previous step outputs')


def lookup(root: object, path: str, default=MISSING):
    current = root
    for part in path.split('.') if path else []:
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            return default
    return current


def resolve(value: dict, inputs: dict, outputs: dict):
    reference(value)
    if '$literal' in value:
        return deepcopy(value['$literal'])
    result = lookup({'input': inputs, 'steps': outputs}, value['$path'])
    if result is MISSING:
        fail('SKILL_REQUIRED_DATA_MISSING', 'A required Skill input or predecessor output is missing')
    return deepcopy(result)


def argument_map(values: dict, inputs: dict, outputs: dict) -> dict:
    return {name: resolve(value, inputs, outputs) for name, value in values.items()}


def conversion_decimal(value: object, *, positive: bool = False) -> Decimal:
    text = str(value)
    if isinstance(value, bool) or not isinstance(value, (str, int, float)) or len(text) > 128 or not re.fullmatch(r'-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?', text):
        fail('SKILL_CONVERSION_VALUE_INVALID', 'Conversions require a bounded finite decimal value')
    result = Decimal(text)
    if positive and result <= 0:
        fail('SKILL_CONVERSION_FACTOR_INVALID', 'A conversion factor must be positive')
    return result


def validate_conversions(step: dict) -> None:
    conversions, fields = step.get('conversions', []), set()
    if not isinstance(conversions, list) or len(conversions) > 32:
        fail('SKILL_CONVERSION_INVALID', 'Bind conversions must be a bounded array')
    for item in conversions:
        if not isinstance(item, dict) or set(item) - {'field', 'kind', 'from', 'to', 'factor', 'dimension', 'evidence', 'scale', 'rounding'}:
            fail('SKILL_CONVERSION_INVALID', 'Unsupported conversion fields')
        field, kind = item.get('field'), item.get('kind')
        if not isinstance(field, str) or not NAME.fullmatch(field) or field not in step['values'] or field in fields or not isinstance(kind, str) or kind not in {'unit', 'currency'}:
            fail('SKILL_CONVERSION_INVALID', 'Each conversion targets one declared bind field exactly once')
        fields.add(field)
        if any(not isinstance(item.get(key), str) or not item[key] or len(item[key]) > 80 for key in ('from', 'to')) or item['from'] == item['to']:
            fail('SKILL_CONVERSION_INVALID', 'Conversions require explicit distinct source and target units')
        reference(item.get('factor'))
        if 'evidence' in item: reference(item['evidence'])
        if ('scale' in item) != ('rounding' in item) or ('scale' in item and (isinstance(item['scale'], bool) or not isinstance(item['scale'], int) or not 0 <= item['scale'] <= 18 or not isinstance(item['rounding'], str) or item['rounding'] not in {'half_even', 'half_up'})):
            fail('SKILL_CONVERSION_INVALID', 'Rounding requires an explicit scale from zero to eighteen and rounding mode')
        if kind == 'unit':
            scales = UNIT_SCALES.get(item.get('dimension'), {}) if isinstance(item.get('dimension'), str) else {}
            if item['from'] not in scales or item['to'] not in scales or set(item['factor']) != {'$literal'} or not isinstance(item['factor']['$literal'], str):
                fail('SKILL_CONVERSION_DIMENSION_INVALID', 'Unit conversion requires a supported dimension and explicit decimal factor')
            factor = conversion_decimal(item['factor']['$literal'], positive=True)
            with localcontext() as ctx:
                ctx.prec = 512
                if factor * Decimal(scales[item['to']]) != Decimal(scales[item['from']]):
                    fail('SKILL_CONVERSION_FACTOR_INVALID', 'Declared factor does not match the registered physical unit scales')
        elif not all(re.fullmatch(r'[A-Z]{3}', item[key]) for key in ('from', 'to')) or 'dimension' in item or '$path' not in item['factor'] or '$path' not in item.get('evidence', {}):
            fail('SKILL_CURRENCY_BASIS_REQUIRED', 'Currency conversion requires explicit currencies and tool-derived rate and evidence references')


def apply_conversions(step: dict, output: dict, inputs: dict, outputs: dict, step_lineage: dict, input_lineage: dict | None, lineage: dict) -> list[dict]:
    records = []
    for item in step.get('conversions', []):
        field, kind = item['field'], item['kind']
        original = deepcopy(output[field])
        quantity = output[field]
        marker = 'unit' if kind == 'unit' else 'currency'
        if isinstance(quantity, dict):
            if 'value' not in quantity or quantity.get(marker) != item['from']:
                fail('SKILL_CONVERSION_SOURCE_MISMATCH', 'A quantity must state the configured source unit or currency')
            number = quantity['value']
        else:
            number = quantity
        amount = conversion_decimal(number)
        factor = conversion_decimal(resolve(item['factor'], inputs, outputs), positive=True)
        basis_sources, basis = [], {}
        if 'evidence' in item:
            basis = resolve(item['evidence'], inputs, outputs)
            basis_sources = lineage_sources(reference_lineage(item['evidence'], step_lineage, input_lineage), '')
        if kind == 'currency':
            if not isinstance(basis, dict) or basis.get('from') != item['from'] or basis.get('to') != item['to'] or conversion_decimal(basis.get('rate'), positive=True) != factor:
                fail('SKILL_CURRENCY_BASIS_INVALID', 'Rate evidence must match the exact currency pair and declared rate')
            as_of = basis.get('asOf')
            try:
                if not isinstance(as_of, str): raise ValueError('missing date')
                if re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', as_of): date.fromisoformat(as_of)
                elif datetime.fromisoformat(as_of.replace('Z', '+00:00')).tzinfo is None: raise ValueError('timezone required')
            except (ValueError, TypeError):
                fail('SKILL_CURRENCY_BASIS_INVALID', 'Rate evidence requires its real ISO business date or timezone-aware timestamp')
            basis_sources = [source for source in basis_sources if re.fullmatch(r'[a-f0-9]{64}', str(source.get('sourceDigest', '')))]
            if not basis_sources or ('sourceDigest' in basis and basis['sourceDigest'] not in {source['sourceDigest'] for source in basis_sources}):
                fail('SKILL_CURRENCY_SOURCE_REQUIRED', 'A model value or literal cannot certify an exchange rate source')
        with localcontext() as ctx:
            ctx.prec = 512
            ctx.traps[Inexact] = True
            try:
                result = amount * factor
                if 'scale' in item:
                    ctx.traps[Inexact] = False
                    result = result.quantize(Decimal(1).scaleb(-item['scale']), rounding=ROUND_HALF_EVEN if item['rounding'] == 'half_even' else ROUND_HALF_UP)
            except (InvalidOperation, Inexact):
                fail('SKILL_CONVERSION_PRECISION_INVALID', 'Conversion cannot be represented within the declared precision')
        value = format(result, 'f')
        if len(value) > 256: fail('SKILL_CONVERSION_VALUE_INVALID', 'Converted decimal exceeds the bounded result size')
        if isinstance(quantity, dict):
            output[field] = {**quantity, 'value': value, marker: item['to']}
        else:
            output[field] = value
        # Rate provenance proves the rate, never the independently supplied amount.
        # Preserve the amount's original lineage so a literal cannot borrow it.
        record = {'field': field, 'kind': kind, 'from': item['from'], 'to': item['to'], 'factor': format(factor, 'f'),
                  'inputDigest': digest(original), 'outputDigest': digest(output[field]),
                  'inputSourceReferences': sorted({source['sourceDigest'] for source in lineage_sources(lineage, field) if source.get('sourceDigest')}),
                  'sourceReferences': sorted({source['sourceDigest'] for source in basis_sources})}
        for key in ('dimension', 'scale', 'rounding'):
            if key in item: record[key] = item[key]
        if kind == 'currency': record.update(asOf=basis['asOf'], evidenceDigest=digest(basis))
        records.append(record)
    return records


def compile_plan(skill: dict, package: dict) -> dict:
    """Validate at publish/runtime; legacy tool lists compile without result changes."""
    spec = skill.get('skillSpec')
    if spec is None:
        for field in ('inputSemanticBindings', 'outputSemanticBindings'):
            validate_semantic_definitions(skill.get(field, []))
        steps = [{'id': f'tool_{i}', 'type': 'tool', 'toolId': tid, 'legacy': True,
                  'next': f'tool_{i+1}' if i + 1 < len(skill.get('toolIds', [])) else 'result'}
                 for i, tid in enumerate(skill.get('toolIds', []))]
        steps.append({'id': 'result', 'type': 'return', 'legacy': True})
        return {'schemaVersion': '1.0', 'skillId': skill['id'], 'legacy': True,
                'entryStepId': steps[0]['id'], 'steps': steps, 'planDigest': digest(skill),
                'inputSemanticBindings': skill.get('inputSemanticBindings', []), 'outputSemanticBindings': skill.get('outputSemanticBindings', [])}
    if not enabled(package):
        fail('SKILL_PROTOCOL_REQUIRED', 'Executable Skill specifications require protocolVersion 2.0')
    if not isinstance(spec, dict) or spec.get('schemaVersion') != '1.0' or set(spec) - {
            'schemaVersion', 'entryStepId', 'steps', 'inputSemanticBindings', 'outputSemanticBindings'}:
        fail('SKILL_SPEC_INVALID', 'Unsupported executable Skill specification')
    steps = spec.get('steps')
    if not isinstance(steps, list) or not 1 <= len(steps) <= 64:
        fail('SKILL_STEP_LIMIT', 'A Skill plan requires 1 to 64 bounded steps')
    index, edges, refs = {}, {}, {}
    rules = {r['id'] for r in package.get('rules', [])}
    skills = {s['id'] for s in package.get('skills', [])}
    allowed_tools = set(skill.get('toolIds', []))
    fields = {
        'validate': {'schema', 'value'}, 'bind': {'values', 'conversions'}, 'tool': {'toolId'},
        'rule': {'ruleId'}, 'condition': {'expression', 'onTrue', 'onFalse', 'onUnknown'},
        'skill': {'skillId'}, 'assert': {'expression', 'onUnknown'}, 'return': {'value'}}
    for step in steps:
        if not isinstance(step, dict):
            fail('SKILL_STEP_INVALID', 'Skill steps must be objects')
        sid, kind = step.get('id'), step.get('type')
        if not isinstance(sid, str) or not NAME.fullmatch(sid) or sid in index or not isinstance(kind, str) or kind not in STEP_TYPES:
            fail('SKILL_STEP_INVALID', 'Skill step identifiers must be unique and types supported')
        if set(step) - ({'id', 'type', 'name', 'inputs', 'next'} | fields[kind]):
            fail('SKILL_STEP_INVALID', 'Unsupported Skill step fields')
        index[sid] = step
        values = step.get('inputs', {})
        if not isinstance(values, dict):
            fail('SKILL_INPUT_BINDING_INVALID', 'Step inputs must be a field/reference map')
        for value in values.values(): reference(value)
        refs[sid] = list(values.values())
        if kind == 'bind':
            if not isinstance(step.get('values'), dict): fail('SKILL_STEP_INVALID', 'Bind requires values')
            for value in step['values'].values(): reference(value)
            refs[sid].extend(step['values'].values())
            validate_conversions(step)
            for conversion in step.get('conversions', []):
                refs[sid].append(conversion['factor'])
                if 'evidence' in conversion: refs[sid].append(conversion['evidence'])
        if kind in {'return', 'validate'} and 'value' in step:
            reference(step['value']); refs[sid].append(step['value'])
        if kind == 'return' and 'value' not in step: fail('SKILL_STEP_INVALID', 'Return requires an explicit value')
        if kind == 'validate': check_schema(step.get('schema'), 'Skill validation step')
        if kind == 'tool' and (not isinstance(step.get('toolId'), str) or step.get('toolId') not in allowed_tools):
            fail('SKILL_TOOL_DENIED', 'Every Skill step tool must be declared in its allowlist', 403)
        if kind == 'rule' and (not isinstance(step.get('ruleId'), str) or step.get('ruleId') not in rules):
            fail('SKILL_RULE_INVALID', 'Skill rule must reference a fixed package rule')
        if kind == 'skill' and (not isinstance(step.get('skillId'), str) or step.get('skillId') not in skills or step.get('skillId') not in skill.get('dependencies', [])):
            fail('SKILL_DEPENDENCY_INVALID', 'Nested Skill must be an explicit fixed dependency')
        if kind in {'condition', 'assert'} and (not isinstance(step.get('expression'), str) or not step['expression'].strip() or len(step['expression']) > 16000):
            fail('SKILL_CONDITION_INVALID', 'Skill conditions require a fixed FEEL expression')
        if kind == 'condition':
            if not all(isinstance(step.get(k), str) for k in ('onTrue', 'onFalse')) or 'next' in step:
                fail('SKILL_BRANCH_INVALID', 'Condition requires true/false branches and no implicit next')
            edges[sid] = [step[k] for k in ('onTrue', 'onFalse', 'onUnknown') if k in step]
        elif kind == 'return':
            if 'next' in step: fail('SKILL_BRANCH_INVALID', 'Return is terminal')
            edges[sid] = []
        else:
            if not isinstance(step.get('next'), str): fail('SKILL_BRANCH_INVALID', 'Non-terminal step requires next')
            edges[sid] = [step['next']] + ([step['onUnknown']] if kind == 'assert' and 'onUnknown' in step else [])
    entry = spec.get('entryStepId')
    if not isinstance(entry, str) or entry not in index or any(not isinstance(target, str) or target not in index for targets in edges.values() for target in targets):
        fail('SKILL_BRANCH_INVALID', 'Skill entry and branch targets must exist')
    visited, active, predecessors = set(), set(), {sid: set() for sid in index}
    for sid, targets in edges.items():
        for target in targets: predecessors[target].add(sid)
    def walk(sid):
        if sid in active: fail('SKILL_PLAN_CYCLE', 'Skill steps must form a bounded acyclic graph')
        if sid in visited: return
        active.add(sid)
        for target in edges[sid]: walk(target)
        active.remove(sid); visited.add(sid)
    walk(entry)
    if visited != set(index): fail('SKILL_STEP_UNREACHABLE', 'Every declared Skill step must be reachable')
    # Only dominating outputs exist on every route; a prior textual index is insufficient.
    dominators = {sid: ({sid} if sid == entry else set(index)) for sid in index}
    changed = True
    while changed:
        changed = False
        for sid in index:
            if sid == entry: continue
            common = set.intersection(*(dominators[p] for p in predecessors[sid])) if predecessors[sid] else set()
            current = {sid} | common
            if current != dominators[sid]: dominators[sid] = current; changed = True
    for sid, values in refs.items():
        for value in values:
            if '$path' in value and value['$path'].startswith('steps.'):
                target = value['$path'].split('.')[1]
                if target == sid or target not in dominators[sid]:
                    fail('SKILL_REFERENCE_ORDER', 'Step output references must be available on every incoming route')
    for field in ('inputSemanticBindings', 'outputSemanticBindings'):
        validate_semantic_definitions(spec.get(field, skill.get(field, [])))
    return {**deepcopy(spec), 'inputSemanticBindings': spec.get('inputSemanticBindings', skill.get('inputSemanticBindings', [])),
            'outputSemanticBindings': spec.get('outputSemanticBindings', skill.get('outputSemanticBindings', [])),
            'skillId': skill['id'], 'legacy': False, 'planDigest': digest(skill)}


def validate_semantic_definitions(bindings: object) -> None:
    if not isinstance(bindings, list) or len(bindings) > 128:
        fail('SKILL_SEMANTIC_INVALID', 'Skill semantic bindings must be a bounded array')
    for binding in bindings:
        if not isinstance(binding, dict) or not isinstance(binding.get('path'), str) or not re.fullmatch(r'[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*', binding['path']):
            fail('SKILL_SEMANTIC_INVALID', 'Semantic binding requires a local data path')
        if set(binding) - {'path', 'conceptIri', 'propertyIri', 'mappingId', 'unit', 'currency', 'asOf', 'required', 'sourceRequired'}:
            fail('SKILL_SEMANTIC_INVALID', 'Unsupported semantic binding fields')
        for key in ('conceptIri', 'propertyIri'):
            if key in binding and (not isinstance(binding[key], str) or not re.match(r'^(?:urn:|https?://)\S+$', binding[key])):
                fail('SKILL_SEMANTIC_INVALID', 'Semantic identifiers must be stable absolute IRIs')
        for key in ('required', 'sourceRequired'):
            if key in binding and not isinstance(binding[key], bool): fail('SKILL_SEMANTIC_INVALID', 'Semantic flags must be boolean')
        for key in ('mappingId', 'unit', 'currency', 'asOf'):
            if key in binding and (not isinstance(binding[key], str) or not binding[key].strip() or len(binding[key]) > 256):
                fail('SKILL_SEMANTIC_INVALID', 'Semantic mapping, unit, currency and time identifiers must be bounded strings')


def mapping_entries(context: dict) -> list[dict]:
    records = context.get('resolvedSemanticMappings', [])
    if isinstance(records, dict): records = records.get('mappings', records.get('entries', []))
    result = []
    for record in records if isinstance(records, list) else []:
        if isinstance(record, dict):
            if 'definition' not in record: result.append(record)
            definition = record.get('definition', record)
            result.extend(x for x in definition.get('mappings', definition.get('entries', [])) if isinstance(x, dict))
    return result


def semantic_check(value: object, bindings: list, context: dict, sources: list[dict], lineage: dict | None = None) -> list[dict]:
    trusted_sources = [x for x in sources if isinstance(x, dict) and x.get('sourceDigest')]
    evidence = []
    for binding in bindings:
        relevant = trusted_sources if lineage is None else lineage_sources(lineage, binding['path'])
        actual = lookup(value, binding['path'])
        if actual is MISSING or actual is None:
            if binding.get('required', True): fail('SKILL_REQUIRED_DATA_MISSING', 'A required semantic value is missing')
            continue
        if binding.get('mappingId'):
            candidates = [x for x in mapping_entries(context) if x.get('id', x.get('mappingId')) == binding['mappingId']]
            if not candidates: fail('SKILL_MAPPING_UNRESOLVED', 'Skill semantic mapping is absent from the pinned assembly')
            if len(candidates) != 1: fail('SKILL_MAPPING_AMBIGUOUS', 'Semantic mapping identifiers must resolve uniquely in the pinned assembly')
            for item in candidates:
                status = str(item.get('reviewStatus', item.get('status', ''))).upper()
                if status not in {'APPROVED', 'RELEASED', 'REVIEWED'}:
                    fail('SKILL_MAPPING_UNREVIEWED', 'Semantic mappings require an approved pinned definition')
                mapped = {item.get(k) for k in ('sourceIri', 'targetIri', 'localIri', 'externalIri', 'conceptIri', 'propertyIri')}
                anchor = binding.get('propertyIri', binding.get('conceptIri'))
                if anchor and anchor not in mapped:
                    fail('SKILL_MAPPING_MISMATCH', 'Semantic mapping does not describe the declared concept or property')
        metadata = actual if isinstance(actual, dict) else lookup(value, '.'.join(binding['path'].split('.')[:-1]), {})
        if isinstance(metadata, dict):
            for key in ('unit', 'currency', 'asOf', 'conceptIri', 'propertyIri'):
                if key in binding and key in metadata and metadata[key] != binding[key]:
                    fail('SKILL_SEMANTIC_CONFLICT', 'Skill value conflicts with its declared unit, currency, time or semantic identifier')
        if binding.get('sourceRequired') and not relevant:
            fail('SKILL_SOURCE_REQUIRED', 'Untrusted input or model output cannot certify its own source')
        evidence.append({**binding, 'valueDigest': digest(actual), 'sourceReferences': sorted({x['sourceDigest'] for x in relevant}),
                         'mappingManifestDigest': digest(context.get('resolvedSemanticMappings', []))})
    return evidence


def lineage_sources(lineage: dict, path: str) -> list[dict]:
    result = {}
    for prefix, sources in lineage.items():
        if not prefix or path == prefix or path.startswith(prefix + '.'):
            for source in sources:
                if source.get('sourceDigest'): result[source['sourceDigest']] = source
    return list(result.values())


def reference_lineage(ref: dict, step_lineage: dict, input_lineage: dict | None = None) -> dict:
    path = ref.get('$path', '')
    if path == 'input' or path.startswith('input.'):
        source, tail = input_lineage or {}, path[6:] if path.startswith('input.') else ''
    elif path.startswith('steps.'):
        parts = path.split('.')
        source, tail = step_lineage.get(parts[1], {}), '.'.join(parts[2:])
    else:
        return {}
    result = {}
    inherited = lineage_sources(source, tail)
    if inherited: result[''] = inherited
    for prefix, sources in source.items():
        if not tail or prefix.startswith(tail + '.'):
            result[prefix[len(tail) + 1:] if tail else prefix] = sources
    return result


_SQLITE = [
    'PRAGMA journal_mode=WAL',
    """CREATE TABLE IF NOT EXISTS skill_invocations (
      id TEXT PRIMARY KEY, binding TEXT NOT NULL, owner TEXT, lease_until REAL NOT NULL DEFAULT 0,
      attempts INTEGER NOT NULL DEFAULT 0, tool_attempts INTEGER NOT NULL DEFAULT 0,
      active_seconds REAL NOT NULL DEFAULT 0)""",
    """CREATE TABLE IF NOT EXISTS skill_steps (
      invocation_id TEXT NOT NULL, step_id TEXT NOT NULL, input_digest TEXT NOT NULL,
      output_digest TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(invocation_id,step_id))""",
    """CREATE TABLE IF NOT EXISTS skill_usage (
      scope_id TEXT PRIMARY KEY, tool_attempts INTEGER NOT NULL DEFAULT 0,
      active_seconds REAL NOT NULL DEFAULT 0)""",
    """CREATE TABLE IF NOT EXISTS skill_invocation_bindings (
      invocation_scope TEXT PRIMARY KEY, binding TEXT NOT NULL)""",
]
_POSTGRES = [statement.replace('REAL', 'DOUBLE PRECISION').replace('INTEGER', 'BIGINT') for statement in _SQLITE[1:]]
STORE = state_db.Store('skill-plans', 'skill-plans.sqlite3', _SQLITE, _POSTGRES,
                       ['skill_invocations', 'skill_steps', 'skill_usage', 'skill_invocation_bindings'])


def journal(lock: str | None = None):
    """One Skill journal transaction; `lock` serializes writers of that key (see uap_worker.state_db)."""
    return state_db.transaction(STORE, lock=lock)


def seal(value: object) -> str:
    cipher = StorageCipher('skill-plan-journal/v1')
    plain = canonical(value).encode('utf-8')
    return 'aes:' + base64.b64encode(cipher.encrypt(plain)).decode('ascii') if cipher.enabled else 'local:' + plain.decode('utf-8')


def unseal(value: str):
    cipher = StorageCipher('skill-plan-journal/v1')
    try:
        if value.startswith('aes:'): return json.loads(cipher.decrypt(base64.b64decode(value[4:], validate=True)))
        if not value.startswith('local:'): fail('SKILL_JOURNAL_INVALID', 'Skill checkpoint encoding is invalid', 409)
        cipher.require_plaintext_compatibility()
        return json.loads(value[6:])
    except (ValueError, UnicodeError) as exc:
        raise WorkerError('SKILL_JOURNAL_INVALID', 'Skill checkpoint is not valid encoded JSON', 409) from exc


async def trusted_decision(package: dict, step: dict, inputs: dict, outputs: dict) -> dict:
    # This calls the same actual configured semantic service as workflow nodes.
    from .workflow_engine import semantic_decide
    if step['type'] == 'rule':
        rules = [r for r in package.get('rules', []) if r['id'] == step['ruleId']]
        if len(rules) != 1: fail('SKILL_RULE_INVALID', 'Fixed decision rule is unavailable')
        result = await semantic_decide(rules, inputs, package.get('dmn'))
    else:
        result = await semantic_decide([{'id': step['id'], 'name': step.get('name', step['id']),
                                  'expression': step['expression'], 'inputs': {}}],
                                 {**inputs, 'input': inputs, 'steps': outputs}, None)
    rows = result.get('decisions') if isinstance(result, dict) else None
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict) or rows[0].get('status') not in {'pass', 'fail', 'unknown', 'not_applicable'}:
        fail('SKILL_DECISION_RESPONSE_INVALID', 'Trusted decision service returned an invalid fixed-rule result', 502)
    return result


def decision_boolean(result: dict):
    rows = result.get('decisions', [])
    if len(rows) != 1 or rows[0].get('status') == 'unknown': return None
    value = rows[0].get('value')
    return value if isinstance(value, bool) else None


async def run_plan(skill: dict, arguments: dict, body: dict, invocation_id: str, *,
                   boundary: Callable[[], Awaitable[None]] | None = None,
                   reserve: Callable[[], Awaitable[None]] | None = None,
                   emit: Callable[[str, dict], None] | None = None,
                   call_tool: Callable | None = None,
                   max_tools: int = 32, timeout_seconds: float = 180, _path: tuple = (),
                   _input_lineage: dict | None = None, _budget_clock: dict | None = None) -> dict:
    context, package = body['context'], body['package']
    if skill['id'] in _path or len(_path) >= 16: fail('SKILL_DEPENDENCY_CYCLE', 'Skill recursion is forbidden')
    if not all(context.get(k) for k in ('tenantId', 'subject', 'runId', 'snapshotId')):
        fail('SKILL_CONTEXT_REQUIRED', 'Skill execution requires server-bound identity and snapshot', 403)
    await reauthorize(context)
    plan = compile_plan(skill, package)
    validate_value(skill.get('inputSchema', {'type': 'object'}), arguments, 'Skill input')
    # Only tool-derived provenance can certify dynamic arguments. Core sources
    # describe the snapshot, but do not prove that model-supplied values came from it.
    semantic_inputs = semantic_check(arguments, plan.get('inputSemanticBindings', []), context, [], _input_lineage or {})
    identity = {k: context.get(k) for k in ('tenantId', 'subject', 'runId', 'environmentId', 'appId',
                'deploymentRevision', 'snapshotId', 'snapshotDigest', 'packageId', 'version', 'workflowInvocationId')}
    scope = digest({'identity': identity, 'agentId': context.get('agentId', '')})
    key = digest({'identity': identity, 'invocation': invocation_id, 'skill': skill['id']})
    bound = digest({'journalVersion': 2, 'identity': identity, 'invocation': invocation_id, 'skill': skill, 'arguments': arguments,
                    'inputLineage': _input_lineage or {},
                    'packageDigest': context.get('packageDigest', digest(package)),
                    'assemblyManifest': context.get('assemblyManifest'),
                    'resolvedSemanticMappings': context.get('resolvedSemanticMappings', [])})
    # The resume locator must not include mutable snapshot/package bindings.
    # Otherwise changing one would silently create a fresh invocation and rerun
    # completed steps instead of rejecting a changed execution contract.
    invocation_scope = digest({'tenantId': context['tenantId'], 'subject': context['subject'],
                               'runId': context['runId'], 'workflowInvocationId': context.get('workflowInvocationId'),
                               'invocation': invocation_id})
    owner = uuid.uuid4().hex
    with journal(lock=key) as db:
        db.execute('INSERT INTO skill_invocation_bindings(invocation_scope,binding) VALUES (?,?) ON CONFLICT DO NOTHING',
                   (invocation_scope, bound))
        original = db.execute('SELECT binding FROM skill_invocation_bindings WHERE invocation_scope=?',
                              (invocation_scope,)).fetchone()
        if original['binding'] != bound:
            fail('SKILL_BINDING_CHANGED', 'Skill resume identity, definition, snapshot or inputs changed', 409)
        db.execute('INSERT INTO skill_usage(scope_id) VALUES (?) ON CONFLICT DO NOTHING', (scope,))
        db.execute('INSERT INTO skill_invocations(id,binding) VALUES (?,?) ON CONFLICT DO NOTHING', (key, bound))
        row = db.execute('SELECT * FROM skill_invocations WHERE id=?', (key,)).fetchone()
        if row['binding'] != bound: fail('SKILL_BINDING_CHANGED', 'Skill resume identity, definition, snapshot or inputs changed', 409)
        now = db.now()
        if db.execute('UPDATE skill_invocations SET owner=?,lease_until=? WHERE id=? AND (owner IS NULL OR lease_until<=?)',
                      (owner, now + 240, key, now)).rowcount != 1:
            fail('SKILL_BUSY', 'The same Skill invocation is already running', 409)
    outputs, step_evidence, outcomes, step_lineage, tool_calls = {}, [], [], {}, []
    index = {x['id']: x for x in plan['steps']}
    current = plan['entryStepId']
    started = time.monotonic()
    clock = _budget_clock if _budget_clock is not None else {'chargedAt': started}
    def charge_time(db):
        now = time.monotonic()
        db.execute('UPDATE skill_usage SET active_seconds=active_seconds+? WHERE scope_id=?', (now - clock['chargedAt'], scope))
        clock['chargedAt'] = now
    def remaining():
        with journal() as db:
            elapsed = db.execute('SELECT active_seconds FROM skill_usage WHERE scope_id=?', (scope,)).fetchone()['active_seconds']
        return timeout_seconds - elapsed - (time.monotonic() - clock['chargedAt'])
    def event(kind, payload):
        if emit: emit(kind, {'skillId': skill['id'], 'invocationId': invocation_id, **payload})
    async def check_boundary():
        if boundary: await boundary()
        await reauthorize(context)
        with journal() as db:
            row = db.execute('SELECT * FROM skill_invocations WHERE id=?', (key,)).fetchone()
            now = db.now()
            if row['owner'] != owner or row['lease_until'] <= now: fail('SKILL_LEASE_LOST', 'Skill invocation ownership expired', 409)
            elapsed = db.execute('SELECT active_seconds FROM skill_usage WHERE scope_id=?', (scope,)).fetchone()['active_seconds']
            if elapsed + time.monotonic() - clock['chargedAt'] >= timeout_seconds:
                fail('AGENT_TIME_BUDGET', 'Persisted Skill active-time budget exhausted', 504)
            if db.execute('UPDATE skill_invocations SET lease_until=? WHERE id=? AND owner=?', (now + 240, key, owner)).rowcount != 1:
                fail('SKILL_LEASE_LOST', 'Skill invocation ownership changed during a boundary', 409)
    try:
        while current:
            await check_boundary()
            step = index[current]; kind = step['type']
            args = argument_map(step.get('inputs', {}), arguments, outputs)
            if plan['legacy'] and kind == 'tool': args = arguments.get('tools', {}).get(step['toolId'], arguments)
            read_binding = digest({'step': step, 'arguments': args, 'inputs': arguments, 'outputs': outputs})
            with journal() as db:
                saved = db.execute('SELECT * FROM skill_steps WHERE invocation_id=? AND step_id=?', (key, current)).fetchone()
            reused = saved is not None
            if reused:
                if saved['input_digest'] != read_binding: fail('SKILL_BINDING_CHANGED', 'Completed Skill step inputs changed', 409)
                payload = unseal(saved['payload'])
                if digest(payload['output']) != saved['output_digest']: fail('SKILL_JOURNAL_INVALID', 'Skill step evidence checksum mismatch', 409)
                if len(payload.get('toolCalls', [])) != len(payload.get('toolResults', [])):
                    fail('SKILL_JOURNAL_INVALID', 'Cached tool evidence is missing its original invocation parameters', 409)
                for prior in payload.get('toolCalls', []):
                    await capabilities.validate_reuse(prior['outcome'], prior['arguments'], context, prior['idempotencyKey'])
            else:
                with journal() as db:
                    row = db.execute('SELECT * FROM skill_invocations WHERE id=?', (key,)).fetchone()
                    if row['attempts'] >= 256: fail('SKILL_STEP_BUDGET', 'Persisted Skill step attempt budget exhausted')
                    db.execute('UPDATE skill_invocations SET attempts=attempts+1 WHERE id=?', (key,))
                event('skill-step-started', {'stepId': current, 'type': kind, 'inputDigest': read_binding})
                output, next_step, step_outcomes, sources, lineage, step_calls = None, step.get('next'), [], [], {}, []
                nested_execution = None
                conversion_records = []
                input_lineage = {}
                for field, ref in step.get('inputs', {}).items():
                    for suffix, source in reference_lineage(ref, step_lineage, _input_lineage).items():
                        input_lineage[field + ('.' + suffix if suffix else '')] = source
                if kind == 'tool':
                    config = await capabilities.resolve(step['toolId'], context)
                    if config.get('effect') != 'read': fail('SKILL_WRITE_DENIED', 'Skill plans may invoke only read capabilities', 403)
                    with journal(lock='usage:' + scope) as db:
                        row = db.execute('SELECT tool_attempts FROM skill_invocations WHERE id=?', (key,)).fetchone()
                        total = db.execute('SELECT tool_attempts,active_seconds FROM skill_usage WHERE scope_id=?', (scope,)).fetchone()
                        if total['tool_attempts'] >= max_tools: fail('AGENT_TOOL_BUDGET', 'Persisted Skill tool attempt budget exhausted')
                        db.execute('UPDATE skill_invocations SET tool_attempts=tool_attempts+1 WHERE id=?', (key,))
                        db.execute('UPDATE skill_usage SET tool_attempts=tool_attempts+1 WHERE scope_id=?', (scope,))
                    if reserve: await reserve()
                    caller = call_tool or capabilities.call
                    idempotency_key = f"{context['runId']}:{invocation_id}:{skill['id']}:{current}"
                    outcome = await asyncio.wait_for(caller(step['toolId'], args, context, idempotency_key, required_effect='read'), max(.001, remaining()))
                    output = outcome['result']; step_outcomes = [outcome]
                    step_calls = [{'arguments': args, 'idempotencyKey': idempotency_key, 'outcome': outcome}]
                    sources = [outcome['sourceProvenance']] if isinstance(outcome.get('sourceProvenance'), dict) else []
                    if sources: lineage[''] = sources
                elif kind == 'bind':
                    output = argument_map(step['values'], arguments, outputs)
                    for field, ref in step['values'].items():
                        for suffix, source in reference_lineage(ref, step_lineage, _input_lineage).items():
                            lineage[field + ('.' + suffix if suffix else '')] = source
                    conversion_records = apply_conversions(step, output, arguments, outputs, step_lineage, _input_lineage, lineage)
                elif kind == 'validate':
                    output = resolve(step['value'], arguments, outputs) if 'value' in step else args if step.get('inputs') else arguments
                    validate_value(step['schema'], output, 'Skill validation step')
                    lineage = reference_lineage(step['value'], step_lineage, _input_lineage) if 'value' in step else input_lineage if step.get('inputs') else _input_lineage or {}
                elif kind in {'rule', 'condition', 'assert'}:
                    output = await asyncio.wait_for(trusted_decision(package, step, args if step.get('inputs') or kind == 'rule' else arguments, outputs), max(.001, remaining()))
                    if kind in {'condition', 'assert'}:
                        value = decision_boolean(output)
                        if value is None:
                            if 'onUnknown' not in step: fail('SKILL_DECISION_UNKNOWN', 'Skill decision is unknown; no branch was assumed')
                            next_step = step['onUnknown']
                        elif kind == 'condition': next_step = step['onTrue'] if value else step['onFalse']
                        elif not value: fail('SKILL_ASSERTION_FAILED', 'A required Skill assertion did not pass')
                elif kind == 'skill':
                    child = next(x for x in package.get('skills', []) if x['id'] == step['skillId'])
                    result = await run_plan(child, args, body, invocation_id + ':' + current, boundary=boundary, reserve=reserve, emit=emit,
                                            call_tool=call_tool, max_tools=max_tools, timeout_seconds=timeout_seconds, _path=(*_path, skill['id']),
                                            _input_lineage=input_lineage, _budget_clock=clock)
                    output = result['output']; step_outcomes = result['toolResults']; sources = result['sources']; lineage = result['lineage']
                    step_calls = result['_toolCalls']
                    nested_execution = {key: result[key] for key in ('skillId', 'status', 'planDigest', 'steps', 'semanticBindings')}
                    nested_execution['outputDigest'] = digest(output)
                elif kind == 'return':
                    if plan['legacy']:
                        legacy = [outputs[x['id']] for x in plan['steps'] if x['type'] == 'tool']
                        output = legacy[0] if len(legacy) == 1 else {'outputs': legacy}
                    else:
                        output = resolve(step['value'], arguments, outputs)
                        lineage = reference_lineage(step['value'], step_lineage, _input_lineage)
                    validate_value(skill.get('outputSchema', {}), output, 'Skill output')
                    next_step = None
                if not sources:
                    used = list(step.get('inputs', {}).values()) + list(step.get('values', {}).values())
                    for conversion in step.get('conversions', []):
                        used.append(conversion['factor'])
                        if 'evidence' in conversion: used.append(conversion['evidence'])
                    if 'value' in step: used.append(step['value'])
                    for ref in used:
                        path = ref.get('$path', '')
                        if path.startswith(('steps.', 'input')):
                            sources.extend(s for items in reference_lineage(ref, step_lineage, _input_lineage).values() for s in items)
                    if kind == 'validate' and not step.get('inputs') and 'value' not in step:
                        sources.extend(s for items in (_input_lineage or {}).values() for s in items)
                if kind in {'rule', 'condition', 'assert'} and sources: lineage[''] = sources
                if plan['legacy'] and kind == 'return':
                    for item in plan['steps']:
                        if item['type'] == 'tool':
                            prefix = '' if len(plan['steps']) == 2 else 'outputs.' + str(plan['steps'].index(item))
                            for suffix, source in step_lineage.get(item['id'], {}).items():
                                lineage[prefix + ('.' + suffix if prefix and suffix else suffix)] = source
                payload = {'output': output, 'next': next_step, 'toolResults': step_outcomes, 'toolCalls': step_calls, 'sources': sources, 'lineage': lineage}
                if nested_execution is not None: payload['skillExecution'] = nested_execution
                if conversion_records: payload['conversions'] = conversion_records
                await check_boundary()
                with journal(lock=key) as db:
                    if db.execute('SELECT 1 FROM skill_invocations WHERE id=? AND owner=? AND lease_until>?', (key, owner, db.now())).fetchone() is None:
                        fail('SKILL_LEASE_LOST', 'Skill ownership changed before result checkpoint', 409)
                    db.execute('INSERT INTO skill_steps(invocation_id,step_id,input_digest,output_digest,payload) VALUES (?,?,?,?,?)',
                               (key, current, read_binding, digest(output), seal(payload)))
                    charge_time(db)
            outputs[current] = payload['output']; step_lineage[current] = payload.get('lineage', {})
            outcomes.extend(payload['toolResults'])
            tool_calls.extend(payload.get('toolCalls', []))
            record = {'stepId': current, 'type': kind, 'status': 'COMPLETED', 'inputDigest': read_binding,
                      'outputDigest': digest(payload['output']), 'reused': reused,
                      'evidenceRefs': [{'sourceDigest': s['sourceDigest']} for s in payload['sources'] if s.get('sourceDigest')]}
            if kind in {'rule', 'condition', 'assert'}:
                record['decisionEvidence'] = {'ruleId': step.get('ruleId', current), 'result': payload['output']}
            if kind == 'skill': record['skillExecution'] = payload['skillExecution']
            if payload.get('conversions'): record['conversions'] = payload['conversions']
            step_evidence.append(record)
            event('skill-step-completed', record)
            if kind == 'return':
                semantic_outputs = semantic_check(payload['output'], plan.get('outputSemanticBindings', []), context, payload['sources'], payload.get('lineage', {}))
                return {'skillId': skill['id'], 'status': 'COMPLETED', 'output': payload['output'],
                        'planDigest': plan['planDigest'], 'steps': step_evidence, 'toolResults': outcomes,
                        'sources': payload['sources'], 'lineage': payload.get('lineage', {}), '_toolCalls': tool_calls,
                        'semanticBindings': {'input': semantic_inputs, 'output': semantic_outputs}}
            current = payload['next']
        fail('SKILL_RETURN_REQUIRED', 'Skill execution did not reach a validated return')
    except asyncio.TimeoutError as exc:
        raise WorkerError('AGENT_TIME_BUDGET', 'Skill step exceeded its remaining persisted active-time budget', 504) from exc
    finally:
        with journal() as db:
            charge_time(db)
            db.execute('UPDATE skill_invocations SET active_seconds=active_seconds+?,owner=NULL,lease_until=0 WHERE id=? AND owner=?',
                       (time.monotonic() - started, key, owner))
