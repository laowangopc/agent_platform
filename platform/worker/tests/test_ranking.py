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


# Phase 4 slice 2: no marketing score, every candidate accounted for, diversity constraints.
import importlib.util,random,sys
from uap_worker import ranking as ranking_module

def load_before():
 """The pre-slice-2 ranking.py, byte for byte, imported as a sibling so its relative import resolves."""
 path=Path(__file__).resolve().parent/'fixtures/recommendation_baseline/ranking_before.py.txt'
 module=importlib.util.module_from_spec(importlib.util.spec_from_loader('uap_worker._baseline_ranking',loader=None));module.__package__='uap_worker'
 sys.modules['uap_worker._baseline_ranking']=module;exec(compile(path.read_text('utf-8'),str(path),'exec'),module.__dict__);return module

BEFORE=load_before()

def test_a_marketing_metric_is_refused_as_non_utility():
 policy=copy.deepcopy(CONFIG['profiles']['wealth']);policy['components'].append({'metric':'marketing_priority','weight':'0.2','missing':'exclude'})
 with pytest.raises(WorkerError) as error:rank([],policy)
 assert error.value.code=='STRATEGY_INVALID' and '营销' in error.value.message
 assert 'marketing_priority' not in ranking_module.METRICS
 for profile in CONFIG['profiles'].values():assert all(c['metric']!='marketing_priority' for c in profile['components'])

def test_a_marketing_value_on_the_candidate_never_changes_the_score():
 policy=CONFIG['profiles']['wealth-candidate'];plain=rank([candidate('a',yield_score='0.5',term_match='0.5')],policy)
 marked=rank([candidate('a',yield_score='0.5',term_match='0.5',marketing_priority='1000')],policy)
 assert plain['product_indices']==marked['product_indices']

def accounted(result,candidates):
 ranked=[x['product_id'] for x in result['ranked']];left=[x['product_id'] for x in result['notRanked']]
 assert sorted(ranked+left)==sorted(c['product_id'] for c in candidates) and not set(ranked)&set(left)
 assert result['product_indices']==result['ranked'][:3] and [x['rank'] for x in result['ranked']]==list(range(1,len(ranked)+1))

def test_every_candidate_is_ranked_or_has_a_reason():
 rows=[candidate('a','same',document_available=1),candidate('b','same',document_available=1),candidate('c',document_available=1),candidate('d',document_available=0),candidate('e',document_available=0)]
 rows.append({**candidate('f',document_available=1),'registration_id':None})
 result=rank(rows,CONFIG['profiles']['wealth']);accounted(result,rows)
 assert [x['product_id'] for x in result['ranked']]==['a','c','d','e']
 assert {x['product_id']:x['reason'] for x in result['notRanked']}=={'b':'DUPLICATE','f':'DEDUPE_ID_MISSING'}
 assert next(x for x in result['notRanked'] if x['product_id']=='b')['duplicateOf']=='a'
 missing=rank([candidate('m',yield_score=None,term_match='1')],CONFIG['profiles']['wealth-candidate']);accounted(missing,[candidate('m')])
 assert missing['notRanked']==[{'product_id':'m','reason':'RANKING_METRIC_MISSING'}]==missing['excluded']

def diverse(pid,issuer=None,family=None,**metrics):return {**candidate(pid,**metrics),'issuer_id':issuer,'product_family':family}

def test_diversity_limit_per_issuer_and_family():
 policy=copy.deepcopy(CONFIG['profiles']['wealth']);policy['diversityConstraints']=[{'key':'issuer_id','maxPerKey':1,'missing':'ignore'},{'key':'product_family','maxPerKey':2,'missing':'ignore'}]
 rows=[diverse('a','i1','f1',document_available=3),diverse('b','i1','f2',document_available=2),diverse('c','i2','f1',document_available=1),diverse('d','i3','f1',document_available=0),diverse('e',None,'f2',document_available=0)]
 result=rank(rows,policy);accounted(result,rows)
 assert [x['product_id'] for x in result['product_indices']]==['a','c','e']
 assert {x['product_id']:(x['reason'],x['constraintKey']) for x in result['notRanked']}=={'b':('DIVERSITY_LIMIT','issuer_id'),'d':('DIVERSITY_LIMIT','product_family')}

def test_a_missing_diversity_key_is_excluded_or_ignored_as_configured():
 policy=copy.deepcopy(CONFIG['profiles']['wealth']);rows=[diverse('a','i1',document_available=1),diverse('b',document_available=1)]
 policy['diversityConstraints']=[{'key':'issuer_id','maxPerKey':1,'missing':'exclude'}];strict=rank(rows,policy);accounted(strict,rows)
 assert [x['product_id'] for x in strict['ranked']]==['a'] and strict['notRanked']==[{'product_id':'b','reason':'DIVERSITY_KEY_MISSING','constraintKey':'issuer_id'}]
 policy['diversityConstraints'][0]['missing']='ignore';assert [x['product_id'] for x in rank(rows,policy)['ranked']]==['a','b']

def test_a_duplicate_does_not_use_up_a_diversity_slot():
 policy=copy.deepcopy(CONFIG['profiles']['wealth']);policy['diversityConstraints']=[{'key':'issuer_id','maxPerKey':1,'missing':'ignore'}]
 rows=[diverse('a','i1',registration='same',document_available=2),diverse('b','i2',registration='same',document_available=1),diverse('c','i2',document_available=0)]
 result=rank(rows,policy);accounted(result,rows);assert [x['product_id'] for x in result['ranked']]==['a','c']

@pytest.mark.parametrize('constraints',[[],[{'key':'issuer_id','maxPerKey':1}],[{'key':'manager_id','maxPerKey':1,'missing':'ignore'}],[{'key':'issuer_id','maxPerKey':4,'missing':'ignore'}],
 [{'key':'issuer_id','maxPerKey':True,'missing':'ignore'}],[{'key':'issuer_id','maxPerKey':1,'missing':'drop'}],[{'key':'issuer_id','maxPerKey':1,'missing':'ignore'}]*2,
 [{'key':'issuer_id','maxPerKey':1,'missing':'ignore'},{'key':'product_family','maxPerKey':1,'missing':'ignore'},{'key':'issuer_id','maxPerKey':2,'missing':'ignore'}]])
def test_invalid_diversity_constraints_are_refused(constraints):
 policy=copy.deepcopy(CONFIG['profiles']['wealth']);policy['diversityConstraints']=constraints
 with pytest.raises(WorkerError):rank([],policy)

def random_candidates(seed):
 rng=random.Random(seed);rows=[]
 for index in range(rng.randint(0,9)):
  metrics={name:rng.choice([None,0,1,2,'0.5','1.5']) for name in ['document_available','risk_headroom','purpose_match','credit_path','yield_score','term_match']}
  item={**candidate('p%d'%index,rng.choice(['r1','r2','r3',None,'p%d'%index]),**metrics),'fee_description':rng.random()<0.5,'cash_available_at':rng.choice([None,'2026-01-01','2026-02-01'])}
  if item['registration_id'] is None:item['registration_id']=None
  rows.append(item)
 return rows

def baseline_policies():
 for name,profile in CONFIG['profiles'].items():
  policy=copy.deepcopy(profile);policy.pop('diversityConstraints',None)
  for dedupe in ['registered_product','product']:
   for top in [1,2,3]:yield name,{**policy,'dedupe':dedupe,'topK':top}

@pytest.mark.parametrize('seed',range(150))
def test_without_diversity_the_result_matches_the_previous_implementation(seed):
 rows=random_candidates(seed)
 for name,policy in baseline_policies():
  new=rank(copy.deepcopy(rows),policy);old=BEFORE.rank(copy.deepcopy(rows),policy)
  assert {k:new[k] for k in old}==old,(name,policy['dedupe'],policy['topK'])
  accounted({**new,'product_indices':new['ranked'][:3]},rows)
