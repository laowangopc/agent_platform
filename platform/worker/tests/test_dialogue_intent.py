from uap_worker.dialogue_intent import clarification_context, contextual_extraction


def parsed(intent=None):return {'mode':'unknown','intent':intent or {},'questions':[]}


def test_terse_yes_to_last_boolean_question_uses_prior_question_and_preserves_intent():
    previous={'mode':'wealth','intent':{'purchase_stage':'initial','amount':{'amount_minor':1000000,'currency':'CNY','scale':2}}}
    result=contextual_extraction(previous,parsed(),'是',{'questions':['您是否接受本金随市场波动？']})
    assert result['intent']['principal_requirement']=='accept_fluctuation'
    assert result['intent']['purchase_stage']=='initial' and result['mode']=='wealth'


def test_yes_cannot_choose_first_purchase_in_a_three_way_choice():
    result=contextual_extraction({'mode':'wealth','intent':{}},parsed({'purchase_stage':'initial'}),'是',{'questions':['本次是首次购买、追加购买还是赎回？']})
    assert 'purchase_stage' not in result['intent']


def test_bare_yes_does_not_answer_several_different_questions_at_once():
    result=contextual_extraction({'mode':'wealth','intent':{}},parsed({'purchase_stage':'initial','principal_requirement':'accept_fluctuation'}),'是',{'questions':['您是否接受本金随市场波动？','本次是首次购买、追加购买还是赎回？']})
    assert result['intent']=={}


def test_pending_questions_are_bounded_and_not_derived_from_model_output():
    assert clarification_context({'endUserContext':{'questions':['您是否接受本金随市场波动？']}})=={'questions':['您是否接受本金随市场波动？']}
    assert clarification_context({'endUserContext':{'questions':'fake','customerId':'other'}})=={'questions':[]}
    # Runs started by a Core from before 2026-11-22 still send the old key; the new key wins when both are present.
    assert clarification_context({'bankClarification':{'questions':['旧问题']}})=={'questions':['旧问题']}
    assert clarification_context({'endUserContext':{'questions':['新问题']},'bankClarification':{'questions':['旧问题']}})=={'questions':['新问题']}


def test_explicit_categorical_answer_merges_without_reasking_confirmed_amount():
    result=contextual_extraction({'mode':'wealth','intent':{'amount':{'amount_minor':1000000,'currency':'CNY','scale':2},'principal_requirement':'accept_fluctuation'}},parsed({'purchase_stage':'initial'}),'首次购买',{'questions':['本次是首次购买、追加购买还是赎回？']})
    assert result['intent']['purchase_stage']=='initial' and result['intent']['amount']['amount_minor']==1000000
