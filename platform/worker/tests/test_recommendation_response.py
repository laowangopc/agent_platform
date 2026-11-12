from copy import deepcopy
import pytest
from uap_worker.common import WorkerError
from uap_worker.recommendation_response import explanation_projection, checked_explanation, gate_complete


TOOLS=['bank.recommend.prepare','semantic.shacl.validate','strategy.rank','recommendation.deliver']
def outcomes(state='RECOMMENDED'):
    decision={'state':state,'intent':{'amount':{'amount_minor':1000000,'currency':'CNY','scale':2}},'product_indices':[{'product_id':'PN_TEST','product_share_id':'PN_TEST','rank':1,'score':'65'}] if state=='RECOMMENDED' else [],'candidateCount':50,'confirmedCount':1 if state=='RECOMMENDED' else 0,'unknownCount':5,'candidateScopeComplete':False,'missingQuestions':['适用产品等级待核验'],'businessApproval':False,'ontologyBinding':{'sourceFiles':[{'path':'x','sha256':'a'*64}]*100}}
    return [{'capabilityId':t,'status':'COMPLETED','argumentsDigest':'a'*64,'result':{'status':'PASSED'} if t!='recommendation.deliver' else decision} for t in TOOLS]


def test_projection_keeps_verified_counts_and_indices_without_huge_ontology_files():
    original=outcomes();saved=deepcopy(original);value=explanation_projection(original)
    assert value['recommendation']['candidateCount']==50 and value['recommendation']['unknownCount']==5
    assert value['recommendation']['product_indices'][0]['product_id']=='PN_TEST'
    assert 'sourceFiles' not in str(value) and len(str(value))<4000
    assert original==saved


def test_bad_numeric_model_prose_is_rejected_and_archived_then_uses_tool_derived_text():
    rejected={'summary':'推荐收益为999%。','citations':['tool-4'],'limitations':[]}
    text,record=checked_explanation(outcomes(),rejected,None,['tool-1','tool-2','tool-3','tool-4'])
    assert record['degraded'] is True and record['reasonCode']=='NARRATIVE_NUMBER_UNSUPPORTED'
    assert record['rejectedNarrative']==rejected and '999' not in text
    assert record['origin']=='DETERMINISTIC_VERIFIED_TOOL_RESULT' and '1' in text


@pytest.mark.parametrize('state',['NEED_INPUT','NEED_DATA','NO_MATCH'])
def test_model_failure_does_not_promote_business_state_or_invent_recommendations(state):
    tools=outcomes(state);text,record=checked_explanation(tools,None,WorkerError('MODEL_TIMEOUT','fixture',504),['tool-4'])
    assert record['businessState']==state and record['degraded'] is True
    assert '1款' not in text


def test_incomplete_tool_chain_or_tool_error_cannot_be_downgraded_to_success():
    with pytest.raises(WorkerError):gate_complete(outcomes()[:-1])
    tools=outcomes();tools[2]['status']='FAILED'
    with pytest.raises(WorkerError):checked_explanation(tools,None,WorkerError('MODEL_TIMEOUT','fixture',504),['tool-4'])


def test_invalid_citation_is_not_accepted_as_verified_model_explanation():
    text,record=checked_explanation(outcomes(),{'summary':'已检查。','citations':['invented'],'limitations':[]},None,['tool-4'])
    assert record['degraded'] and record['reasonCode']=='MODEL_CITATIONS_INVALID'


def test_valid_explanation_retains_model_response_and_never_rewrites_tool_decision():
    tools=outcomes();text,record=checked_explanation(tools,{'summary':'本次核验了50个候选，5项仍需资料，当前按已核验范围展示1款。','citations':['tool-4'],'limitations':[]},None,['tool-4'])
    assert record['degraded'] is False and record['origin']=='VALIDATED_MODEL_EXPLANATION'
    assert tools[-1]['result']['candidateScopeComplete'] is False


@pytest.mark.asyncio
@pytest.mark.parametrize('state',['RECOMMENDED','NEED_INPUT','NEED_DATA','NO_MATCH'])
async def test_actual_response_renderer_keeps_tool_result_and_rejected_narrative_without_rerun(tmp_path,monkeypatch,state):
    from unittest.mock import AsyncMock
    from uap_worker.harness import graph,store
    monkeypatch.setenv('UAP_WORKER_DATA',str(tmp_path));monkeypatch.setattr(graph,'safe_boundary',AsyncMock())
    model=AsyncMock(return_value={'summary':'收益999%。','citations':['tool-4'],'limitations':[]});monkeypatch.setattr(graph,'model_call',model)
    tools=outcomes(state);original=deepcopy(tools);body={'context':{'tenantId':'t','subject':'s','runId':'run-'+state,'snapshotId':'snap','sourceMode':'synthetic'},'package':{'id':'fixture','version':'1.0.0','metadata':{'taskContract':'product-recommendation/1','requiredToolSequence':TOOLS},'report':{'template':'<html><body>{{ result.summary }}</body></html>'}},'mode':'model','inputs':{},'objects':[],'decisions':[]}
    store.register(body)
    payload={'body':body,'toolResults':tools,'skillResults':[{'skillId':'recommend-products','status':'COMPLETED','output':tools[-1]['result']}],'omittedWriteSkills':[],'budget':{'maxTokens':20000},'tokens':100,'trace':[],'modelRoutes':[],'contextReports':[],'steps':1,'tools':4,'elapsedSeconds':1}
    result=(await graph.respond({'payload':payload}))['payload']['output']
    assert result['status']==('COMPLETED' if state in {'RECOMMENDED','NO_MATCH'} else 'PARTIAL')
    assert result['result']['facts'][-1]['values']==original[-1]['result']
    assert result['evidence']['explanation']['rejectedNarrative']['summary']=='收益999%。'
    assert result['evidence']['explanation']['degraded'] is True and '999' not in result['reportHtml']
    assert tools==original and model.await_count==1
    assert any(e['type']=='explanation-degraded' for e in store.events(body['context'])['events'])
