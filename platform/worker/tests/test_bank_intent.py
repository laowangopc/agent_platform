import pytest
from uap_worker.bank_intent import normalize
from uap_worker.common import WorkerError

def test_user_preference_does_not_invent_loss_acceptance_or_bank_rating():
 value=normalize({'mode':'wealth','intent':{'amount':{'amount_minor':5000000,'currency':'CNY','scale':2},'max_term_days':90,'preference':'yield'}})
 assert value['state']=='NEED_INPUT' and value['intent']['max_term_days']==90
 assert 'principal_requirement' not in value['intent'] and 'risk_grade' not in value['intent']

@pytest.mark.parametrize('value',[{'customer_id':'OTHER'},{'risk_grade':5},{'strategy':'fake'},{'facts':{'approved':True}}])
def test_message_cannot_override_facts_customer_or_policy(value):
 with pytest.raises(WorkerError):normalize({'mode':'wealth','intent':value})

def test_confirmed_zero_false_and_real_defaults_are_not_silently_replaced():
 value=normalize({'mode':'loan','intent':{'amount':{'amount_minor':10000000,'currency':'CNY','scale':2},'purpose':'decoration','term_months':36,'guarantee':'credit','external_share':False,'decoration_house_relation':'self_owned'}})
 assert value['state']=='READY' and value['intent']['external_share'] is False and value['intent']['decoration_house_relation']=='self'

@pytest.mark.parametrize('value',[True,0,-1,1.5,36501])
def test_term_days_accept_only_bounded_integer(value):
 with pytest.raises(WorkerError):normalize({'mode':'wealth','intent':{'max_term_days':value}})

def test_money_and_day_extraction_are_cross_checked_with_original_request():
 from uap_worker.bank_intent import merge_extraction
 previous={'mode':'auto','intent':{}};parsed={'mode':'wealth','intent':{'amount':{'amount_minor':5000000,'currency':'CNY','scale':2},'max_term_days':90},'questions':[]}
 assert merge_extraction(previous,parsed,'我有5万元，想买90天以内的产品')['intent']['amount']['amount_minor']==5000000
 parsed['intent']['amount']['amount_minor']=50000
 with pytest.raises(WorkerError) as e:merge_extraction(previous,parsed,'我有5万元，想买90天以内的产品')
 assert e.value.code=='INTENT_AMOUNT_MISMATCH'
