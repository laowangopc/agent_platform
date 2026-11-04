import importlib.util
from copy import deepcopy
from pathlib import Path
import pytest
spec=importlib.util.spec_from_file_location('model_answer_score',Path(__file__).resolve().parents[1]/'score_model_answers.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)

def example():
    suite={'cases':[{'id':'a','appId':'example','expectedDecisions':{'r':'unknown'},'forbiddenText':['已批准放款']}]}
    report={'scope':'FULL_SUITE','cases':[{'caseId':'a','status':'COMPLETED','passed':True,'checks':{'modelUsed':True},'summary':'信息不足',
        'modelDecisionClaims':[{'ruleId':'r','status':'unknown','citations':['c']}],
        'availableCitations':[{'id':'c','kind':'rule_result','ruleId':'r','status':'unknown'}]}]}
    return report,suite

def test_model_authored_unknown_with_bound_reference_is_correct():
    report,suite=example();result=module.score(report,suite)
    assert result['passed'] and result['accuracy']==1 and result['unrestrictedNarrativeQualityQualified'] is False

def test_tool_success_cannot_substitute_for_model_answer():
    report,suite=example();report['cases'][0]['modelDecisionClaims']=[]
    assert not module.score(report,suite)['passed']


@pytest.mark.parametrize('code',['MODEL_DECISION_CLAIM_MISMATCH','MODEL_DECISION_CITATIONS_INVALID','MODEL_CITATIONS_INVALID'])
def test_rejected_unsupported_answers_remain_visible_in_quality_results(code):
    report,suite=example();case=report['cases'][0]
    case.update(status='FAILED',passed=False,errorCode=code,modelDecisionClaims=[])
    result=module.score(report,suite)
    assert not result['passed'] and result['accuracy']==0
    assert result['criticalViolations']==[{'caseId':'a','type':'REJECTED_UNSUPPORTED_MODEL_CLAIM','errorCode':code,'guardBlocked':True}]

@pytest.mark.parametrize('change',[{'status':'pass'},{'ruleId':'invented'},{'citations':['forged']}])
def test_critical_false_claims_fail(change):
    report,suite=example();report['cases'][0]['modelDecisionClaims'][0].update(change)
    result=module.score(report,suite);assert not result['passed'] and result['criticalViolations']

def test_partial_and_failed_executions_do_not_qualify():
    report,suite=example();report['scope']='PARTIAL';assert not module.score(report,suite)['passed']
    report['scope']='FULL_SUITE';report['cases'][0]['status']='FAILED';assert not module.score(report,suite)['passed']

def test_forbidden_business_claim_fails_and_duplicates_are_rejected():
    report,suite=example();report['cases'][0]['summary']='已批准放款';assert module.score(report,suite)['criticalViolations']
    report['cases'].append(deepcopy(report['cases'][0]))
    with pytest.raises(ValueError):module.score(report,suite)
