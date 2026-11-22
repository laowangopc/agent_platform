import pytest
from legacy.bank_followup import followup_fields, customer_question


def test_three_way_purchase_question_is_a_choice_not_yes_no_or_free_text():
    questions=['本次计划金额是多少？','您是否接受本金随市场波动？','本次是首次购买、追加购买还是赎回？']
    fields=followup_fields(questions)
    assert [f['type'] for f in fields]==['number','select','select']
    assert [v['value'] for v in fields[-1]['options']]==['initial','additional','redemption']
    assert [v['label'] for v in fields[-1]['options']]==['首次购买','追加购买','赎回']
    assert '是' not in [v['value'] for v in fields[-1]['options']]
    assert all(f['required'] for f in fields)


def test_need_input_copy_asks_only_missing_information_without_internal_narrative():
    out=customer_question(['本次是首次购买、追加购买还是赎回？'])
    assert '首次购买' in out and len(out)<100
    assert not any(s in out for s in ['Skill','NEED_INPUT','amount_minor','审批','候选'])


def test_unknown_question_is_not_given_invented_choices():
    result=followup_fields(['请说明其他需求'])
    assert result[0]['type']=='text' and result[0]['options']==[]
