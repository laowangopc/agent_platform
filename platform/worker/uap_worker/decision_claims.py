"""Validate model-authored rule claims; this is not a free-text quality judge."""
from __future__ import annotations

from .common import WorkerError


CLAIM_SCHEMA = {'type': 'array', 'maxItems': 500, 'items': {
    'type': 'object', 'additionalProperties': False, 'required': ['ruleId', 'status', 'citations'],
    'properties': {'ruleId': {'type': 'string', 'minLength': 1, 'maxLength': 120},
                   'status': {'type': 'string', 'enum': ['pass', 'fail', 'unknown', 'not_applicable']},
                   'citations': {'type': 'array', 'minItems': 1, 'maxItems': 100, 'uniqueItems': True,
                                 'items': {'type': 'string', 'minLength': 1, 'maxLength': 160}}}}}

CLAIM_INSTRUCTIONS = (
    '默认使用中文解释业务结果。必须自主生成 decisionClaims，逐条列出每个已给规则的 ruleId、status 和 citations，'
    '每条规则恰好一次；没有规则时明确返回空数组。状态仅使用 pass、fail、unknown、not_applicable，'
    'unknown 表示信息不足，不能解释成通过。每条声称必须引用对应规则的 decision 证据编号，'
    '可补充相关事实引用；所有声称引用也必须列入总 citations。不得使用其他规则的结论支持本条状态，'
    '不得更改、遗漏或伪造规则状态、依据、审批或业务生效结果。平台不会替你补填声称。'
    '正文和限制说明须与这些结构化声称一致；结构化声称检验不代表任意文字都已被证明正确。')


def validate_decision_claims(narrative: dict, decisions: list, citations: list) -> dict:
    from .schemas import validate_value
    try:
        validate_value(CLAIM_SCHEMA, narrative.get('decisionClaims'), 'Model decision claims')
    except WorkerError as exc:
        raise WorkerError('MODEL_DECISION_CLAIMS_INVALID', '模型必须自主输出完整的规则结论及其对应引用', 502) from exc
    actual = {}
    for decision in decisions:
        rule, status = decision.get('id'), decision.get('status')
        if not isinstance(rule, str) or not rule or rule in actual or status not in {'pass', 'fail', 'unknown', 'not_applicable'}:
            raise WorkerError('DECISION_EVIDENCE_INVALID', '本次规则结果缺少唯一标识或支持的状态', 502)
        actual[rule] = status
    available = {item['id']: item for item in citations if isinstance(item, dict) and isinstance(item.get('id'), str)}
    global_citations = narrative.get('citations', [])
    if not isinstance(global_citations, list) or any(not isinstance(value, str) for value in global_citations):
        raise WorkerError('MODEL_CITATIONS_INVALID', '模型引用必须是本次执行提供的证据编号', 502)
    seen = set()
    for claim in narrative['decisionClaims']:
        rule, status, references = claim['ruleId'], claim['status'], claim['citations']
        if rule in seen or rule not in actual or actual[rule] != status:
            raise WorkerError('MODEL_DECISION_CLAIM_MISMATCH', '模型声称的规则标识或状态与真实规则结果不一致', 502)
        if any(ref not in available or ref not in global_citations for ref in references):
            raise WorkerError('MODEL_DECISION_CITATIONS_INVALID', '规则声称引用了不存在或未列出的证据', 502)
        evidence = [available[ref] for ref in references]
        rule_evidence = [item for item in evidence if item.get('kind') == 'rule_result']
        if not rule_evidence or any(item.get('ruleId') != rule or item.get('status') != status for item in rule_evidence):
            raise WorkerError('MODEL_DECISION_CITATIONS_INVALID', '规则声称必须引用其对应规则和状态的真实证据', 502)
        seen.add(rule)
    if seen != set(actual):
        raise WorkerError('MODEL_DECISION_CLAIMS_INCOMPLETE', '模型遗漏了本次规则结论，平台不会自动补填', 502)
    return {'valid': True, 'claimCount': len(seen), 'decisionCount': len(actual), 'coverage': 'exact',
            'source': 'model', 'generatedByPlatform': False, 'arbitraryNarrativeQualityQualified': False}
