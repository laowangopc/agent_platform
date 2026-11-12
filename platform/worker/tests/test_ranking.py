import copy,json
from pathlib import Path
import pytest
from uap_worker.ranking import rank,select_policy
from uap_worker.common import WorkerError

CONFIG=json.loads((Path(__file__).resolve().parents[3]/'resources/product-recommendation-20261112/strategy_config.json').read_text('utf-8'))

def candidate(pid,registration=None,**metrics):return {'product_id':pid,'product_share_id':pid,'kind':'bank_wealth','registration_id':registration or pid,'compliancePassed':True,'metrics':metrics}

def test_strategy_weights_are_data_and_explain_each_score_contribution():
 policy=copy.deepcopy(CONFIG['profiles']['wealth-candidate']);rows=[candidate('a',yield_score='0.9',term_match='0.2',marketing_priority='0.1'),candidate('b',yield_score='0.2',term_match='0.9',marketing_priority='0.5')]
 first=rank(rows,policy);assert first['product_indices'][0]['product_id']=='a'
 policy['version']='1.0.1';policy['components'][0]['weight']='0.1';policy['components'][1]['weight']='0.8';second=rank(rows,policy)
 assert second['product_indices'][0]['product_id']=='b';assert first['strategyDigest']!=second['strategyDigest'];assert first['product_indices'][0]['scoreComponents'][0]['contribution']=='0.45'

def test_sort_never_admits_noncompliant_candidate_and_missing_metric_is_explicit():
 bad=candidate('a');bad['compliancePassed']=False
 with pytest.raises(WorkerError):rank([bad],CONFIG['profiles']['wealth'])
 result=rank([candidate('a',yield_score=None,term_match='1',marketing_priority='1')],CONFIG['profiles']['wealth-candidate'])
 assert result['product_indices']==[] and result['excluded'][0]['reason']=='RANKING_METRIC_MISSING'

def test_deduplication_is_before_top_three_and_ties_are_stable():
 rows=[candidate('b','same',document_available=1),candidate('a','same',document_available=1),candidate('c',document_available=1),candidate('d',document_available=1),candidate('e',document_available=1)]
 result=rank(rows,CONFIG['profiles']['wealth']);assert [x['product_id'] for x in result['product_indices']]==['a','c','d']

def test_gray_assignment_is_stable_and_selects_fixed_versions():
 ctx={'tenantId':'t','subject':'customer'};a,proof=select_policy(CONFIG,'wealth',ctx);b,again=select_policy(CONFIG,'wealth',ctx);assert proof==again and a['id']=='wealth-source-ranking'
 changed=copy.deepcopy(CONFIG);changed['rollout']['percent']=100;c,proof=select_policy(changed,'wealth',ctx);assert c['id']=='wealth-weighted-example' and proof['selected']=='candidate' and proof['strategyDigest']

@pytest.mark.parametrize('weight',['NaN','Infinity','-1','1001'])
def test_invalid_weights_fail_before_computation(weight):
 policy=copy.deepcopy(CONFIG['profiles']['wealth']);policy['components'][0]['weight']=weight
 with pytest.raises(WorkerError):rank([],policy)
