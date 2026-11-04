"""Bounded, extractive context packing; omitted material keeps evidence references."""
from __future__ import annotations

import json
import re

from ..common import WorkerError, digest, redact


def size(value) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(',', ':')))


def preview(value, maximum: int = 1800):
    text = json.dumps(redact(value), ensure_ascii=False, separators=(',', ':'))
    if len(text) <= maximum:
        return redact(value)
    return {'excerpt': text[:maximum], 'truncated': True, 'digest': digest(value),
            'note': 'Extractive excerpt only. Inspect the original evidence before relying on omitted details.'}


def _compact_repeated_inputs(value, objects_by_key, counters):
    """Replace exact snapshot-object copies in inputs with evidence references.

    Core already supplies the immutable objects as ``sourceObjects``. Keeping a
    second full copy in skill inputs wastes context and can hide the mandatory
    rules/schema behind the budget floor. A reference retains identity, revision
    and a value digest; the full value remains available only through the
    selected source object or its omitted-evidence digest.
    """
    if isinstance(value, list):
        return [_compact_repeated_inputs(item, objects_by_key, counters) for item in value]
    if isinstance(value, dict):
        identifier = value.get('id')
        kind = value.get('type')
        source_record = objects_by_key.get((identifier, kind)) if isinstance(identifier, str) and isinstance(kind, str) else None
        source = source_record[0] if source_record else None
        if source is not None and isinstance(value.get('values'), dict) and digest(value) == digest(source):
            # The citation points to the immutable snapshot fact. Its full
            # value or omitted digest is carried once by sourceObjects, rather
            # than repeated for every input list that references it.
            reference = {'citationId': f'fact-{source_record[1] + 1}'}
            counters[0] += 1
            return reference
        return {key: _compact_repeated_inputs(item, objects_by_key, counters) for key, item in value.items()}
    return value


def _compact_completed(items, maximum, digest_only=False):
    result = []
    for item in items:
        if not isinstance(item, dict):
            result.append(preview(item, maximum))
            continue
        output = item.get('output')
        item_result = {key: item[key] for key in ('skillId', 'status', 'outputCitationIds') if key in item}
        item_result['outputDigest'] = digest(output)
        if not digest_only:
            item_result['output'] = preview(output, maximum)
        result.append(item_result)
    return result


def pack(body: dict, skills: list[dict], completed: list[dict], budget: int) -> tuple[dict, dict]:
    harness = body.get('harness', {})
    policy = harness.get('contextPolicy', {})
    maximum = min(int(policy.get('maxCharacters', 24000)), max(4000, budget - 3500), 80000)
    if maximum < 4000:
        raise WorkerError('HARNESS_CONTEXT_BUDGET', 'Insufficient context budget', 422)
    keep_turns = max(1, min(int(policy.get('recentTurns', 6)), 20))
    history = harness.get('history', [])
    objects = redact(body.get('objects', []))
    terms = set(re.findall(r'[\w\u4e00-\u9fff]{2,}', body.get('prompt', '').lower()))
    def score(obj):
        text = json.dumps(obj, ensure_ascii=False).lower()
        return sum(1 for term in terms if term in text)
    ranked = sorted(enumerate(objects), key=lambda p: (-score(p[1]), p[0]))
    objects_by_key = {(item.get('id'), item.get('type')): (item, index) for index, item in enumerate(objects)
                      if isinstance(item, dict) and item.get('id') and item.get('type')}
    repeated_inputs = [0]
    compact_inputs = _compact_repeated_inputs(redact(body.get('inputs', {})), objects_by_key, repeated_inputs)
    mandatory = {
        'request': body.get('prompt', ''),
        'agentInstructions': harness.get('agentInstructions', ''),
        'ruleDecisions': redact(body.get('decisions', [])),
        'inputs': compact_inputs,
        'skills': [{k: s.get(k) for k in ('id', 'name', 'description', 'inputSchema')} for s in skills],
        'memoryNotes': [{'id': m.get('id'), 'kind': 'user_note_not_verified_fact', 'content': str(m.get('content', ''))[:2000]}
                        for m in harness.get('memories', [])[:20]],
        'recentConversation': [preview(m, 1600) for m in history[-keep_turns * 2:]],
        'completedSkills': _compact_completed(completed, 1600),
        'sourceObjects': [],
        'omittedEvidence': [],
    }
    if size(mandatory) > maximum:
        mandatory['recentConversation'] = [preview(m, 500) for m in history[-4:]]
        mandatory['completedSkills'] = _compact_completed(completed, 500)
        mandatory['memoryNotes'] = mandatory['memoryNotes'][:5]
    if size(mandatory) > maximum:
        # Preserve skill identity/status and a digest while shrinking prior
        # outputs. The original result remains in the evidence journal.
        mandatory['completedSkills'] = _compact_completed(completed, 80)
    if size(mandatory) > maximum:
        mandatory['completedSkills'] = _compact_completed(completed, 0, digest_only=True)
    if size(mandatory) > maximum:
        raise WorkerError('HARNESS_CONTEXT_REQUIRED_TOO_LARGE', 'Required instructions, rules and schemas exceed the context budget; narrow this application scope', 413)
    included, omitted = [], []
    for index, obj in ranked:
        fact = {**obj, 'citationId': f'fact-{index + 1}'}
        if size(mandatory) + size(fact) + 256 <= maximum:
            mandatory['sourceObjects'].append(fact)
            included.append(index)
        else:
            omitted.append({'id': obj.get('id'), 'type': obj.get('type'), 'citationId': f'fact-{index + 1}', 'digest': digest(obj)})
    mandatory['omittedEvidence'] = omitted[:30]
    while size(mandatory) > maximum and mandatory['omittedEvidence']:
        mandatory['omittedEvidence'].pop()
    report = {'strategy': 'extractive-relevance-and-recent-turns-v2', 'characters': size(mandatory),
              'limitCharacters': maximum, 'sourceObjectsIncluded': len(included), 'sourceObjectsOmitted': len(omitted),
              'inputObjectReferences': repeated_inputs[0],
              'historyTurnsIncluded': len(mandatory['recentConversation']), 'historyMessagesOriginal': len(history),
              'originalDigest': digest({'history': history, 'objects': objects, 'completed': completed}),
              'semanticSummaryGenerated': False, 'factsAndRulesUnchanged': True,
              'memoryIsUntrustedUserNotes': True}
    return mandatory, report
