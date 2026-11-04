"""Structured model claims are mandatory in protocol 2, without judging all prose."""
from copy import deepcopy
from unittest.mock import AsyncMock

import pytest

from uap_worker.common import WorkerError
from uap_worker.decision_claims import validate_decision_claims
from uap_worker.execution import NARRATIVE_SCHEMA, PROTOCOL2_NARRATIVE_SCHEMA


def evidence():
    decisions = [{'id': 'check', 'status': 'unknown'}]
    citations = [{'id': 'decision-1', 'kind': 'rule_result', 'ruleId': 'check', 'status': 'unknown'},
                 {'id': 'fact-1', 'kind': 'source_object'}]
    narrative = {'summary': '材料不足，当前不能判断业务通过。', 'citations': ['decision-1'], 'limitations': [],
                 'decisionClaims': [{'ruleId': 'check', 'status': 'unknown', 'citations': ['decision-1']}]}
    return narrative, decisions, citations


def test_claims_are_required_only_by_new_protocol_schema():
    assert NARRATIVE_SCHEMA['required'] == ['summary', 'citations', 'limitations']
    assert 'decisionClaims' not in NARRATIVE_SCHEMA['properties']
    assert 'decisionClaims' in PROTOCOL2_NARRATIVE_SCHEMA['required']


def test_model_claims_exactly_cover_actual_rules_without_rewriting_model_output():
    narrative, decisions, citations = evidence()
    before = deepcopy(narrative)
    validation = validate_decision_claims(narrative, decisions, citations)
    assert narrative == before
    assert validation['valid'] and validation['coverage'] == 'exact'
    assert not validation['generatedByPlatform']
    assert not validation['arbitraryNarrativeQualityQualified']


@pytest.mark.parametrize('mutation,code', [
    (lambda n: n.pop('decisionClaims'), 'MODEL_DECISION_CLAIMS_INVALID'),
    (lambda n: n.update(decisionClaims=[]), 'MODEL_DECISION_CLAIMS_INCOMPLETE'),
    (lambda n: n['decisionClaims'][0].update(status='pass'), 'MODEL_DECISION_CLAIM_MISMATCH'),
    (lambda n: n['decisionClaims'][0].update(ruleId='invented'), 'MODEL_DECISION_CLAIM_MISMATCH'),
    (lambda n: n['decisionClaims'].append(deepcopy(n['decisionClaims'][0])), 'MODEL_DECISION_CLAIM_MISMATCH'),
    (lambda n: n['decisionClaims'][0].update(citations=['absent']), 'MODEL_DECISION_CITATIONS_INVALID'),
    (lambda n: n.update(citations=['fact-1'], decisionClaims=[{'ruleId': 'check', 'status': 'unknown', 'citations': ['fact-1']}]), 'MODEL_DECISION_CITATIONS_INVALID'),
    (lambda n: n.update(citations=[]), 'MODEL_DECISION_CITATIONS_INVALID'),
])
def test_missing_forged_or_uncited_claims_do_not_become_success(mutation, code):
    narrative, decisions, citations = evidence()
    mutation(narrative)
    with pytest.raises(WorkerError) as error: validate_decision_claims(narrative, decisions, citations)
    assert error.value.code == code


def test_wrong_rule_evidence_cannot_support_correct_status():
    narrative, decisions, citations = evidence()
    citations[0]['ruleId'] = 'other-rule'
    with pytest.raises(WorkerError) as error: validate_decision_claims(narrative, decisions, citations)
    assert error.value.code == 'MODEL_DECISION_CITATIONS_INVALID'


def test_empty_rule_set_requires_model_to_state_empty_claims():
    assert validate_decision_claims({'decisionClaims': [], 'citations': []}, [], [])['valid']
    with pytest.raises(WorkerError): validate_decision_claims({'citations': []}, [], [])


@pytest.mark.asyncio
@pytest.mark.parametrize('protocol', ['1.0', '2.0'])
async def test_execution_path_selects_protocol_schema_and_preserves_model_claims(monkeypatch, protocol):
    from uap_worker import execution
    from uap_worker.common import digest
    narrative, decisions, _ = evidence()
    if protocol == '1.0': narrative.pop('decisionClaims')
    monkeypatch.setattr(execution, 'reauthorize', AsyncMock(return_value={'allowed': True}))
    monkeypatch.setattr(execution, 'model_configured', lambda: True)
    model = AsyncMock(side_effect=[
        ({'action': 'finish', 'skillId': '', 'arguments': {}, 'reason': '已有规则证据'}, {'budgetTokens': 100}),
        (narrative, {'budgetTokens': 100})])
    monkeypatch.setattr(execution, 'model_json', model)
    body = {'context': {'tenantId': 't', 'subject': 'u', 'runId': 'r', 'snapshotId': 's', 'agentId': 'a'},
            'package': {'id': 'test', 'version': '1.0.0', 'protocolVersion': protocol, 'skills': [],
                        'agents': [{'id': 'a', 'skillIds': []}]}, 'mode': 'model', 'decisions': decisions,
            'objects': [], 'inputs': {}, 'prompt': '解释当前核验状态'}
    output = await execution.execute(body)
    assert output['status'] == 'COMPLETED'
    assert output['evidence']['resultDigest'] == digest(output['result'])
    used_schema = model.await_args.args[1]
    if protocol == '2.0':
        assert 'decisionClaims' in used_schema['required']
        assert output['result']['decisionClaims'] == narrative['decisionClaims']
        assert output['evidence']['decisionClaimsDigest'] == digest(narrative['decisionClaims'])
    else:
        assert 'decisionClaims' not in used_schema['required']
        assert 'decisionClaims' not in output['result']
