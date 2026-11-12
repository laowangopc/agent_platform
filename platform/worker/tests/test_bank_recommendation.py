import json
from pathlib import Path
from decimal import Decimal
import pytest
from uap_worker.bank_recommendation import ConditionEngine,money,combine,aggregate,fresh,T,F,U,rank_and_dedupe

def test_money_retains_integer_cents_null_zero_and_currency_boundaries():
 assert money({'amount_minor':10000001,'currency':'CNY','scale':2})==Decimal('100000.01')
 assert money({'amount_minor':0,'currency':'CNY','scale':2})==0
 for v in [None,{'amount_minor':True,'currency':'CNY','scale':2},{'amount_minor':10,'currency':'USD','scale':2},{'amount_minor':9007199254740992,'currency':'CNY','scale':2}]:
  with pytest.raises(ValueError):money(v)
@pytest.mark.parametrize('op,values,expected',[('and',[T,F,U],F),('and',[T,U],U),('or',[F,T,U],T),('or',[F,U],U)])
def test_three_valued_operators_keep_unknown_and_actual_failures(op,values,expected):assert combine(op,values)==expected
@pytest.mark.parametrize('confirmed,unknown,complete,expected',[(0,0,False,'NEED_DATA'),(0,2,True,'NEED_DATA'),(0,0,True,'NO_MATCH'),(1,1,False,'RECOMMENDED')])
def test_no_match_requires_complete_known_failure_scope(confirmed,unknown,complete,expected):assert aggregate(confirmed,unknown,complete)==expected
def test_field_specific_expiry_beats_a_current_parent_record():
 row={'data':{'fact_provenance':{'civil_capacity':{'expires_at':'2020-01-01T00:00:00Z'}}},'meta':{'quality':'CURRENT'}}
 assert fresh(row) is True and fresh(row,'civil_capacity') is False
def test_product_class_must_match_this_requests_mode():
 m={'atoms':{'A03':{'名称':'产品与请求一致','核验定义代码':'','字段路径':'product.kind'}}};p={'data':{'id':'loan1','kind':'loan'},'meta':{}}
 assert ConditionEngine(m,{}, {},p,mode='wealth').atom('A03')==F
 assert ConditionEngine(m,{}, {},p,mode='loan').atom('A03')==T
def test_condition_tree_executes_original_if_branch_without_guessing_unknown():
 model={'atoms':{'A1':{'名称':'条件','字段路径':'request.x','判断公式':'x','核验定义代码':''}},'decisions':{'D1':{'ruleId':'R1','name':'test','clause':'test','nodes':[{'节点':'root','父节点':'','序号':'0','运算':'如果，否则分支'},{'节点':'cond','父节点':'root','序号':'1','分支':'判断条件','运算':'检查单项条件','条件':'A1'},{'节点':'yes','父节点':'root','序号':'2','分支':'满足时','运算':'固定结果','固定值':'满足'},{'节点':'no','父节点':'root','序号':'3','分支':'不满足时','运算':'固定结果','固定值':'不满足'}]}}}
 product={'data':{'id':'p','kind':'loan'},'meta':{}};e=ConditionEngine(model,{}, {},product);e.atoms['A1']={'truth':U};assert e.decision('D1')==U
def test_fixed_source_trees_have_forty_decisions_and_both_recommendation_roots():
 p=Path(__file__).resolve().parents[3]/'resources/wealth-loan-runtime-20261112/model.json';m=json.loads(p.read_text(encoding='utf-8'));assert len(m['decisions'])==40 and len(m['atoms'])==132;assert m['decisions']['D17']['ruleId']=='R66' and m['decisions']['D27']['ruleId']=='R76'
def test_sorting_keeps_only_confirmed_results_and_deduplicates_before_top_three():
 products=[{'data':{'id':x,'registration_id':'same' if x in {'a','b'} else x,'fee_terms':'known'},'meta':{}} for x in ['a','b','c','d']];eligible=[{'product_id':p['data']['id'],'product_share_id':p['data']['id'],'kind':'bank_wealth','atoms':[]} for p in products];r=rank_and_dedupe(eligible,products,{},'wealth');assert [x['product_id'] for x in r]==['a','c','d']
def test_html_scope_is_bounded_while_original_tool_evidence_is_untouched():
 from uap_worker.execution import banking_report_scope
 detail={'protocolVersion':'uap.banking-recommendation/1','state':'NEED_DATA','summary':'缺资料','product_indices':[],'evaluations':[{'largeEvidence':'x'*1000000}]};fact={'id':'bank.recommend.evaluate','values':detail};result={'facts':[fact],'skills':[{'skillId':'recommend-products','output':detail}]};evidence={'toolExecution':[{'capabilityId':'bank.recommend.evaluate','result':detail}]};scope={'result':result,'facts':[fact],'objects':[fact],'evidence':evidence}
 original=json.dumps(scope);rendered=banking_report_scope(scope);assert len(json.dumps(rendered))<10000;assert json.dumps(scope)==original;assert rendered['evidence']['completeJsonEvidenceRetained'] is True
def test_credit_bonus_is_not_assigned_to_an_ordinary_guarantee_path():
 products=[{'data':{'id':k},'meta':{}} for k in ['a','b']];items=[{'product_id':k,'product_share_id':None,'kind':'loan','atoms':[{'id':'A71','truth':T}],'rankingInputs':{'guarantee':g}} for k,g in [('a','guarantee'),('b','credit')]];r=rank_and_dedupe(items,products,{},'loan');assert r[0]['product_id']=='b' and r[0]['score']=='55' and r[1]['score']=='50'
