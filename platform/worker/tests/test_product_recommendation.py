import copy,json
from pathlib import Path
from unittest.mock import AsyncMock
import pytest
from uap_worker import tool_gates as gates
from uap_worker.common import WorkerError
from uap_worker.recommendation_runtime import Bank12ConditionEngine,assets,graph_for
from uap_worker.bank_recommendation import T,U

ROOT=Path(__file__).resolve().parents[3]/'resources/product-recommendation-20261112'
PACKAGE=json.loads((ROOT/'patch-1.1.4/package.json').read_text('utf-8'))  # current release: executor and condition bindings pinned

@pytest.fixture
def context(tmp_path,monkeypatch):
 monkeypatch.setenv('UAP_WORKER_DATA',str(tmp_path));monkeypatch.setenv('UAP_RELEASE_MODE','local');monkeypatch.delenv('UAP_SECRET_KEY',raising=False)
 return {'tenantId':'t','subject':'u','runId':'r','packageId':'p','version':'1.0.0','packageDigest':'d','snapshotId':'s','snapshotDigest':'e','recommendationAssets':copy.deepcopy(PACKAGE['metadata']['recommendationAssets'])}

@pytest.mark.asyncio
async def test_tool_gate_enforces_real_predecessor_bound_inputs_and_original_result(context):
 args={'mode':'loan','intent':{}}
 with pytest.raises(WorkerError) as error:await gates.execute(context,args,'rank',AsyncMock(return_value={}))
 assert error.value.code=='TOOL_GATE_REQUIRED'
 operation=AsyncMock(return_value={'sourceRevision':7});one=await gates.execute(context,args,'prepare',operation);again=await gates.execute(context,args,'prepare',operation)
 assert one==again and operation.await_count==1
 with pytest.raises(WorkerError) as changed:await gates.execute(context,{'mode':'wealth','intent':{}},'prepare',operation)
 assert changed.value.code=='TOOL_GATE_BINDING_CHANGED'
 with pytest.raises(WorkerError):gates.load({**context,'runId':'other'},args,'prepare')

@pytest.mark.asyncio
async def test_policy_cannot_change_after_preparation_and_validation(context):
 args={'mode':'wealth','intent':{}};await gates.execute(context,args,'prepare',AsyncMock(return_value={'x':1}))
 altered=copy.deepcopy(context);altered['recommendationAssets']['strategy']['config']['rollout']['percent']=100
 with pytest.raises(WorkerError):assets(altered)
 with pytest.raises(WorkerError):gates.load(altered,args,'prepare')

def row(typ,id,data,mode='TEST_ONLY_BANK_RECORDS'):
 return {'data':{'id':id,**data},'meta':{'entity_type':typ,'version':1,'quality':'CURRENT','data_mode':mode,'expires_at':'2099-01-01T00:00:00Z'}}

def test_current_sale_state_supersedes_null_historical_audience_and_ambiguous_policy(context):
 doc=row('product_document','doc',{});sale=row('sale_state','sale',{'product_id':'p','product_share_id':'share','natural_person_allowed':True,'evidence':[{'entity_type':'product_document','entity_id':'doc','version':1}]})
 old=row('loan_policy','old',{'product_id':'p','allowed_purposes':['other']},mode='PUBLIC_RESEARCH_SNAPSHOT');old['meta']['quality']='STALE'
 current=row('loan_policy','current',{'product_id':'p','allowed_purposes':['decoration'],'evidence':[{'entity_type':'product_document','entity_id':'doc','version':1}]})
 model=json.loads((ROOT/'model.json').read_text('utf-8'));product=row('product','p',{'kind':'loan','personal_audience_confirmed':None},mode='PUBLIC_RESEARCH_SNAPSHOT');product['meta']['quality']='STALE';share=row('product_share','share',{'product_id':'p'})
 e=Bank12ConditionEngine(model,{'product_document':[doc],'sale_state':[sale],'loan_policy':[old,current]}, {'channel':'mobile'},product,share,mode='loan')
 assert e.atom('A11')==T and e.policy['data']['id']=='current'
 conflicting=row('loan_policy','conflict',{**current['data'],'allowed_purposes':['business']});e=Bank12ConditionEngine(model,{'product_document':[doc],'loan_policy':[current,conflicting]}, {'channel':'mobile'},product,share,mode='loan');assert e.policy is None

def test_a94_reads_bank_income_record_and_remains_educational():
 model=json.loads((ROOT/'model.json').read_text('utf-8'));customer=row('customer','c',{'monthly_income':{'amount_minor':1000000,'currency':'CNY','scale':2}});income=row('bank_record','income',{'record_type':'income','facts':{'monthly_debt_payment_yuan':6000}})
 e=Bank12ConditionEngine(model,{'customer':[customer],'bank_record':[income]}, {},row('product','p',{'kind':'loan'}),mode='loan');assert e.atom('A94')==T and 'EDUCATIONAL' in e.atoms['A94']['reasonCode']

def test_shacl_targets_only_declared_eligible_nodes_and_records_other_candidates():
 flags={name:True for name in ['ruleSatisfied','saleable','audienceAllowed','channelAllowed','amountEligible','riskEligible','requestConstraintsSatisfied']}
 text,targets=graph_for([{'product_id':'ok','truth':T,'gateFlags':flags},{'product_id':'unknown','truth':U,'gateFlags':{**flags,'riskEligible':None}}],7,'wealth')
 assert targets==['urn:uap:recommendation:candidate/ok'] and 'candidate/unknown' in text and 'r:EligibleCandidate' in text

def test_finish_without_mandatory_tool_evidence_is_rejected():
 from uap_worker.execution import required_tools
 with pytest.raises(WorkerError):required_tools(PACKAGE,[])
 required_tools(PACKAGE,[{'capabilityId':x} for x in PACKAGE['metadata']['requiredToolSequence']])

@pytest.mark.asyncio
async def test_failed_shacl_and_zero_focus_cannot_authorize_ranking(context,monkeypatch):
 from uap_worker import recommendation_runtime as runtime
 args={'mode':'loan','intent':{}};prepared={'state':'RECOMMENDED','expectedTargets':['urn:uap:recommendation:candidate/p'],'dataGraph':'test','eligibleCandidates':[{'product_id':'p'}]}
 await gates.execute(context,args,'prepare',AsyncMock(return_value=prepared));monkeypatch.setattr(runtime,'current_authorization',AsyncMock(return_value=[]));monkeypatch.setenv('UAP_SEMANTIC_BASE_URL','http://127.0.0.1:1');monkeypatch.setenv('UAP_SERVICE_TOKEN','TEST_ONLY')
 class Response:
  status_code=200
  def json(self):return {'valid':True,'shapeValidation':{'coverageComplete':False,'checkedFocusCount':0}}
 class Http:
  def __init__(self,**kwargs):pass
  async def __aenter__(self):return self
  async def __aexit__(self,*args):pass
  async def post(self,*args,**kwargs):return Response()
 monkeypatch.setattr(runtime.httpx,'AsyncClient',Http)
 with pytest.raises(WorkerError) as error:await gates.execute(context,args,'validate',lambda:runtime.validate(args,context))
 assert error.value.code=='SHACL_COMPLIANCE_BLOCKED'
 with pytest.raises(WorkerError):gates.load(context,args,'validate')

@pytest.mark.asyncio
async def test_model_intent_routing_cannot_choose_to_skip_mandatory_skill(context,monkeypatch):
 from uap_worker.harness import graph
 monkeypatch.setattr(graph,'safe_boundary',AsyncMock());monkeypatch.setattr(graph.store,'event',lambda *a,**k:None)
 parsed={'mode':'wealth','intent':{'amount':{'amount_minor':5000000,'currency':'CNY','scale':2},'max_term_days':90,'preference':'yield'},'questions':[]};model=AsyncMock(return_value=parsed);monkeypatch.setattr(graph,'model_call',model)
 payload={'body':{'package':PACKAGE,'context':context,'mode':'model','inputs':{'mode':'auto','intent':{},'message':'我有5万元，想买90天以内的高收益产品'}},'skills':{s['id']:s for s in PACKAGE['skills']},'skillResults':[],'steps':0,'trace':[],'budget':{'maxSteps':6}}
 result=(await graph.plan({'payload':payload}))['payload'];assert result['next']=='tool' and result['pendingSkills'][0]['skillId']=='recommend-products'
 assert result['pendingSkills'][0]['arguments']['intent']['max_term_days']==90 and model.await_count==1
 assert '平台工作技能作业指引' in model.call_args.args[3]

@pytest.mark.asyncio
async def test_expired_live_facts_cannot_be_used_by_a_later_tool(context):
 from uap_worker.recommendation_runtime import current_authorization
 with pytest.raises(WorkerError) as error:await current_authorization({'evidenceExpiresAt':'2020-01-01T00:00:00Z'},context)
 assert error.value.code=='RECOMMENDATION_FACT_EXPIRED'

# Phase 4 slice 2: rejected and unknown candidates are reported with codes, next to the ranking.
def test_a_rejected_candidate_names_the_conditions_that_failed_it():
 from uap_worker.recommendation_runtime import decisive_atoms
 from uap_worker.bank_recommendation import F
 model=json.loads((ROOT/'model.json').read_text('utf-8'));bindings=PACKAGE['metadata']['recommendationAssets']['atomBindings']['content']
 e=Bank12ConditionEngine(model,{},{'channel':'mobile'},row('product','p',{'kind':'deposit'}),mode='wealth',bindings=bindings);root=bindings['decisionRoots']['wealth']
 assert e.decision(root)==F and decisive_atoms(e,root,F)=={'A03'} and e.atoms['A03']['truth']==F
 e=Bank12ConditionEngine(model,{},{'channel':'mobile'},row('product','p',{'kind':'loan'}),mode='loan',bindings=bindings);root=bindings['decisionRoots']['loan']
 assert e.decision(root)==F;found=decisive_atoms(e,root,F);assert found and all(e.atoms[a]['truth']==F for a in found)

def evaluation(pid,truth,**extra):
 flags={'ruleSatisfied':truth==T,'requestConstraintsSatisfied':True}
 return {'product_id':pid,'truth':truth,'gateFlags':flags,'decisiveFalseAtoms':[],'decisiveUnknownAtoms':[],**extra}

def test_not_eligible_lists_codes_only():
 from uap_worker.recommendation_runtime import not_eligible
 from uap_worker.bank_recommendation import F
 secret={'id':'A75','name':'x','truth':F,'reasonCode':'FACT_FALSE','sourcePaths':['customer.monthly_income'],'sources':[{'value':'客户月收入 12345'}]}
 constrained=evaluation('t',F);constrained['gateFlags']['ruleSatisfied']=True;constrained['gateFlags']['requestConstraintsSatisfied']=False
 out=not_eligible({'evaluations':[evaluation('ok',T),evaluation('no',F,decisiveFalseAtoms=[secret]),constrained,evaluation('maybe',U,decisiveUnknownAtoms=[{**secret,'id':'A31','truth':U,'reasonCode':'FACT_MISSING'}])]})
 assert out['rejected']==[{'product_id':'no','reasons':['RULE_NOT_SATISFIED'],'decisiveConditions':[{'id':'A75','reasonCode':'FACT_FALSE'}]},
                          {'product_id':'t','reasons':['REQUEST_CONSTRAINT_NOT_MET'],'decisiveConditions':[]}]
 assert out['unknown']==[{'product_id':'maybe','reasons':['RULE_UNKNOWN'],'decisiveConditions':[{'id':'A31','reasonCode':'FACT_MISSING'}]}]
 assert '12345' not in json.dumps(out,ensure_ascii=False)

@pytest.mark.asyncio
async def test_the_ranking_receipt_accounts_for_every_candidate(context,monkeypatch):
 from uap_worker import recommendation_runtime as runtime
 from uap_worker.common import digest
 from uap_worker.bank_recommendation import F
 eligible=[{'product_id':p,'product_share_id':p,'kind':'bank_wealth','registration_id':r,'issuer_id':'i1','product_family':None,'fee_description':True,'cash_available_at':None,'metrics':{'document_available':1,'risk_headroom':0,'yield_score':None}} for p,r in [('a','r1'),('b','r1'),('c','r2')]]
 evaluations=[evaluation(x['product_id'],T) for x in eligible]+[evaluation('x',F),evaluation('y',U)]
 prepared={'state':'RECOMMENDED','mode':'wealth','eligibleCandidates':eligible,'evaluations':evaluations,'expectedTargets':['t'],'dataGraph':'g','unknownCount':1,'candidateScopeComplete':True,'candidateCount':5}
 args={'mode':'wealth','intent':{}};await gates.execute(context,args,'prepare',AsyncMock(return_value=prepared))
 verified={'status':'PASSED','approvedIds':['a','b','c'],'preparationDigest':digest(prepared)};await gates.execute(context,args,'validate',AsyncMock(return_value=verified))
 monkeypatch.setattr(runtime,'current_authorization',AsyncMock(return_value=[]))
 from strategy_grant_support import KEY,signed_grant
 monkeypatch.setenv('UAP_STRATEGY_SIGNING_KEY',KEY)
 with pytest.raises(WorkerError) as refused:await runtime.rank(args,context)
 assert refused.value.code=='STRATEGY_NOT_APPROVED'  # phase 4 slice 3: no registry grant, no ranking
 context['strategyGrant']=signed_grant(context['recommendationAssets']['strategy']['config'])
 out=await runtime.rank(args,context)
 assert out['assignment']['grant']['approvedBy']=='risk-reviewer' and out['assignment']['strategyDigest']
 assert [x['product_id'] for x in out['product_indices']]==['a','c'] and out['notRanked']==[{'product_id':'b','reason':'DUPLICATE','duplicateOf':'a'}]
 assert [x['product_id'] for x in out['rejected']]==['x'] and [x['product_id'] for x in out['unknown']]==['y']
 seen=[x['product_id'] for x in out['ranked']+out['notRanked']+out['rejected']+out['unknown']];assert sorted(seen)==['a','b','c','x','y']==sorted(e['product_id'] for e in evaluations)
