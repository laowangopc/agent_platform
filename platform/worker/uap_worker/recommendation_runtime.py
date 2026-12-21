"""Bank domain adapter + independent SHACL/ranking/delivery tools behind receipts."""
from __future__ import annotations
import copy,hashlib,json,os
from datetime import datetime,timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote
import httpx
from .common import WorkerError,digest
from .bank_data import client,profile,instant
from .bank_recommendation import ConditionEngine,T,F,U,truth,money,fresh,combine,aggregate,validate_bindings
from .bank_intent import normalize
from . import tool_gates,ranking,strategy_grants

BASE='urn:uap:recommendation:'
TOOLS=('bank.recommend.prepare','semantic.shacl.validate','strategy.rank','recommendation.deliver')

def assets(context):
    value=context.get('recommendationAssets')
    if not isinstance(value,dict) or value.get('version')!='1.0' or value.get('executionClass')!='BANK_SCENARIO':raise WorkerError('RECOMMENDATION_ASSETS_REQUIRED','需要固定域包资产和明确场景范围',403)
    for key in ('shape','strategy','atomBindings'):
        ref=value.get(key,{})
        if not ref.get('id') or not ref.get('version'):raise WorkerError('RECOMMENDATION_ASSET_INVALID','资产缺少固定标识或版本',422)
    if digest(value['strategy']['config'])!=value['strategy']['sha256'] or digest(value['atomBindings']['content'])!=value['atomBindings']['sha256'] or hashlib.sha256(value['shape']['content'].encode()).hexdigest()!=value['shape']['sha256']:raise WorkerError('RECOMMENDATION_ASSET_CHANGED','规则或排序资产摘要变化',409)
    for name,expected in value.get('executor',{}).get('files',{}).items():
        if '/' in name or '\\' in name or not name.endswith('.py') or hashlib.sha256((Path(__file__).parent/name).read_bytes()).hexdigest()!=expected:raise WorkerError('RECOMMENDATION_EXECUTOR_CHANGED','当前执行器与域包固定版本不一致',409)
    return value

def diversity_keys(product,entities):
    """Diversity-constraint keys of a product, read as the bank data contract defines them (2026-12-21).

    The issuer comes from the product's fresh registered_product record (matched by registration_id) and, failing that,
    from product.issuer; several matching registrations naming different issuers leave it unknown rather than guessed.
    The contract has no product family yet: product.product_family is passed through so it takes effect once the bank adds it.
    """
    data=product.get('data',{});registration=data.get('registration_id');issuer=None;source=None
    if registration:
        named={row['data'].get('issuer_id') for row in entities.get('registered_product',[]) if fresh(row) and row.get('data',{}).get('registration_id')==registration}
        named.discard(None);named.discard('')
        if len(named)==1:issuer=named.pop();source='registered_product'
        elif len(named)>1:return {'issuer_id':None,'product_family':data.get('product_family'),'issuerSource':'AMBIGUOUS_REGISTRATION'}
    if issuer is None and isinstance(data.get('issuer'),str) and data['issuer'].strip():issuer=data['issuer'].strip();source='product'
    return {'issuer_id':issuer,'product_family':data.get('product_family'),'issuerSource':source}

def accepted(row):
    return fresh(row) and row.get('meta',{}).get('data_mode') in {'TEST_ONLY_BANK_RECORDS','UPSTREAM','VERIFIED_SERVICE'} and bool(row.get('data',{}).get('evidence'))

def proven_references(row,entities):
    for ref in row.get('data',{}).get('evidence',[]):
        found=[r for r in entities.get(ref.get('entity_type'),[]) if r['data'].get('id')==ref.get('entity_id') and (not ref.get('version') or r['meta'].get('version')==ref['version']) and fresh(r)]
        if not found:return False
    return bool(row.get('data',{}).get('evidence'))

class Bank12ConditionEngine(ConditionEngine):
    def _choose(self,key,**filters):
        rows=[]
        for row in self.entities.get(key,[]):
            d=row['data']
            if not fresh(row) or not all(v is None or d.get(k)==v for k,v in filters.items()):continue
            if d.get('channel') not in {None,self.intent.get('channel')} or d.get('guarantee') not in {None,self.intent.get('guarantee')}:continue
            if d.get('channel_ids') and self.intent.get('channel') not in d['channel_ids']:continue
            rows.append(row)
        authoritative=[r for r in rows if accepted(r) and proven_references(r,self.entities)]
        if authoritative:rows=authoritative
        if len(rows)!=1:return None
        return rows[0]

    def atom(self,aid):
        if aid in self.atoms:return self.atoms[aid]['truth']
        b=self.bindings.get('runtimeOverrides',{}).get(aid)
        if not b:return super().atom(aid)
        reason='FACT_MISSING_OR_STALE';value=U;refs=[];kind=b['kind']
        if kind=='sale_state_audience':
            row=self._choose('sale_state',product_id=self.pid,product_share_id=self.sid)
            if row and accepted(row) and proven_references(row,self.entities):value=truth(row['data'].get(b['field']));reason=b['reason'];refs=[row]
        elif kind=='risk_mapping_comparable':
            assessment=self.assessment;capacity=self.fact(assessment,'grade');pd=self.product['data'];matches=[]
            for row in self.entities.get('risk_scheme_mapping',[]):
                d=row['data']
                if not accepted(row) or not proven_references(row,self.entities) or d.get('approval_status') not in set(b['approvalStatuses']) or not d.get('approval_document_id'):continue
                if d.get('customer_scheme')!=self.fact(assessment,'scheme') or d.get('seller_scheme')!=pd.get('seller_risk_scheme') or d.get('manager_scheme')!=pd.get('manager_risk_scheme'):continue
                for mapping in d.get('mappings',[]):
                    if mapping.get('customer_grade')==capacity and mapping.get('seller_grade')==pd.get('seller_risk_grade') and mapping.get('manager_grade')==pd.get('manager_risk_grade') and isinstance(mapping.get('comparable_grade'),int):matches.append((mapping['comparable_grade'],row))
            if matches and isinstance(capacity,int) and len({v for v,_ in matches})==1:
                applicable=matches[0][0];value=truth(applicable<=capacity);reason=b['reason'];refs=[assessment,*[r for _,r in matches]];self.applicable_risk=applicable
            elif matches:reason='CONFLICT'
        elif kind=='intent_equals':value=truth(self.intent.get(b['field'])==b['value']) if self.intent.get(b['field']) is not None else U;reason=b['reason']
        elif kind=='income_record_debt_ratio':
            rows=[r for r in self.entities.get('bank_record',[]) if r['data'].get('record_type')=='income' and fresh(r)];income=self.fact(self.customer,b['incomeField'])
            if len(rows)==1:
                debt=rows[0]['data'].get('facts',{}).get(b['debtFact'])
                try:
                    if income is not None and debt is not None and not isinstance(debt,bool) and money(income)>0:value=truth(Decimal(str(debt))/money(income)>Decimal(b['threshold']));reason=b['reason'];refs=[self.customer,rows[0]]
                except (ValueError,TypeError,ArithmeticError):reason='MISSING_OR_INVALID_VALUE'
        spec=self.model['atoms'][aid];self.atoms[aid]={'id':aid,'name':spec['名称'],'truth':value,'reasonCode':reason,'sourcePaths':spec.get('字段路径'),'checkCode':None,'sources':[{'id':r['data']['id'],'meta':r['meta'],'sha256':digest(r)} for r in refs if r],'requestDigest':digest(self.intent)}
        return value

def model_for(context,asset):
    cfg=profile();path=Path(cfg.get('recommendationRuntimeFile',''));raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=asset['model']['sha256']:raise WorkerError('RECOMMENDATION_MODEL_CHANGED','本体适配模型摘要变化',409)
    model=json.loads(raw);ref=asset['sourceOntology'];bound=next((b for b in context.get('sourceOntologyBindings',[]) if b.get('bundleId')==ref['bundleId'] and b.get('version')==ref['version'] and b.get('digest')==ref['digest']),None)
    if not bound or not any(f['path'].endswith('/rules/rule_clauses.json') and f['sha256']==model['ruleFileSha256'] for f in bound.get('sourceFiles',[])):raise WorkerError('BANK_ONTOLOGY_SOURCE_BINDING_REQUIRED','实际运行未绑定新版固定本体和规则原件',409)
    return model,bound

def literal(value):return json.dumps(value,ensure_ascii=False)

async def select_candidates(entities,mode,context):
    """Actual local graph query on the version-pinned type/fact projection."""
    base=os.getenv('UAP_SEMANTIC_BASE_URL','').rstrip('/');token=os.getenv('UAP_SERVICE_TOKEN')
    if not base or not token:raise WorkerError('SEMANTIC_NOT_CONFIGURED','候选图谱查询服务未配置',503)
    turtle='@prefix r:<'+BASE+'>. @prefix owl:<http://www.w3.org/2002/07/owl#>. @prefix rdf:<http://www.w3.org/1999/02/22-rdf-syntax-ns#>. @prefix rdfs:<http://www.w3.org/2000/01/rdf-schema#>. r:FinancialProduct a owl:Class. r:WealthProduct a owl:Class;rdfs:subClassOf r:FinancialProduct. r:LoanProduct a owl:Class;rdfs:subClassOf r:FinancialProduct. r:kind a owl:DatatypeProperty. r:sourceVersion a owl:DatatypeProperty. r:saleStatus a owl:DatatypeProperty.\n'
    for product in entities['product']:
        d=product['data'];kind=d.get('kind');cls={'bank_wealth':'WealthProduct','loan':'LoanProduct'}.get(kind,'FinancialProduct');iri=BASE+'product/'+quote(d['id'],safe='');turtle+=f'<{iri}> a r:{cls};r:kind {literal(kind or "unknown")};r:sourceVersion {product["meta"]["version"]} .\n'
        for sale in entities.get('sale_state',[]):
            if sale['data'].get('product_id')==d['id'] and fresh(sale):turtle+=f'<{iri}> r:saleStatus {literal(sale["data"].get("sale_status","UNKNOWN"))} .\n'
    cls='WealthProduct' if mode=='wealth' else 'LoanProduct';query='SELECT ?product WHERE { ?product a <'+BASE+cls+'> } ORDER BY ?product'
    from .capabilities import query_projection
    value=await query_projection(turtle,query,context);found={row['product']['value'] for row in value.get('rows',[])};selected=[p for p in entities['product'] if BASE+'product/'+quote(p['data']['id'],safe='') in found]
    if len(selected)!=len(found):raise WorkerError('CANDIDATE_GRAPH_SCOPE_INVALID','图谱返回了未绑定源事实的对象',502)
    return selected,{'engine':'Apache Jena local SPARQL','query':query,'tboxProjection':'Versioned bank product classification adapter, not a full OWL conversion of all source JSON','aboxSourceRevision':'Bound snapshot below','graphSha256':hashlib.sha256(turtle.encode()).hexdigest(),'projectionSnapshotId':value['projectionSnapshotId'],'projectionSnapshotDigest':value['projectionSnapshotDigest'],'resultCount':len(selected),'resultDigest':digest(value)}

def readable_document(row):
    d=row.get('data',{})
    if not fresh(row) or d.get('status')!='READABLE_VERIFIED' or not d.get('identity_confirmed'):return False
    return d.get('content_text') is not None and hashlib.sha256(d['content_text'].encode()).hexdigest()==d.get('sha256')

def decisive_unknowns(engine,did):
    children={}
    for node in engine.model['decisions'][did]['nodes']:children.setdefault(node['父节点'],[]).append(node)
    traced={x['nodeId']:x['truth'] for x in engine.nodes}
    def visit(node):
        op=node['运算'];rows=sorted(children.get(node['节点'],[]),key=lambda r:int(r['序号']))
        if op=='检查单项条件':return {node['条件']} if engine.atom(node['条件'])==U else set()
        if op=='调用子组合':return decisive_unknowns(engine,node['子组合']) if engine.decisions[node['子组合']]['truth']==U else set()
        if op=='固定结果':return set()
        if op=='如果，否则分支':
            branches={r['分支']:r for r in rows};condition=branches.get('判断条件');unknown=visit(condition) if condition else set()
            if unknown:return unknown
            chosen=branches.get('满足时' if traced.get(condition['节点'])==T else '不满足时')
            return visit(chosen) if chosen else set()
        result=set()
        for row in rows:
            if traced.get(row['节点'])==U:result|=visit(row)
        return result
    return visit(children[''][0]) if children.get('') else set()

def decisive_atoms(engine,did,value):
    """Conditions that produced a decision's FALSE (or TRUE) result: the matching conditions along the nodes that carried
    that result, plus, for a chosen if/else branch, the conditions that selected it. Used to explain a rejected candidate."""
    children={}
    for node in engine.model['decisions'][did]['nodes']:children.setdefault(node['父节点'],[]).append(node)
    traced={x['nodeId']:x['truth'] for x in engine.nodes}
    def visit(node,v):
        op=node['运算'];rows=sorted(children.get(node['节点'],[]),key=lambda r:int(r['序号']))
        if op=='检查单项条件':return {node['条件']} if engine.atom(node['条件'])==v else set()
        if op=='调用子组合':return decisive_atoms(engine,node['子组合'],v) if engine.decisions[node['子组合']]['truth']==v else set()
        if op=='固定结果':return set()
        if op=='如果，否则分支':
            branches={r['分支']:r for r in rows};condition=branches.get('判断条件')
            if not condition:return set()
            selected=traced.get(condition['节点']);chosen=branches.get('满足时' if selected==T else '不满足时')
            return (visit(chosen,v) if chosen else set())|(visit(condition,selected) if selected in {T,F} else set())
        result=set()
        for row in rows:
            if traced.get(row['节点'])==v:result|=visit(row,v)
        return result
    return visit(children[''][0],value) if children.get('') else set()

def graph_for(evaluations,revision,mode):
    prefix='@prefix r:<'+BASE+'>. @prefix owl:<http://www.w3.org/2002/07/owl#>. @prefix xsd:<http://www.w3.org/2001/XMLSchema#>.\nr:Candidate a owl:Class. r:EligibleCandidate a owl:Class.\n'
    for name in ['ruleSatisfied','saleable','audienceAllowed','channelAllowed','amountEligible','riskEligible','requestConstraintsSatisfied']:prefix+='r:'+name+' a owl:DatatypeProperty.\n'
    prefix+='r:sourceRevision a owl:DatatypeProperty. r:productId a owl:DatatypeProperty.\n'
    for name in ['minimumAmountMinor','requestAmountMinor','applicableRisk','customerCapacity']:prefix+='r:'+name+' a owl:DatatypeProperty.\n'
    rows=[];targets=[]
    for e in evaluations:
        iri=BASE+'candidate/'+quote(e['product_id'],safe='');eligible=e['truth']==T
        if eligible:targets.append(iri)
        flags=e['gateFlags'];values=[f'<{iri}> a r:{"EligibleCandidate" if eligible else "Candidate"} ; r:productId {literal(e["product_id"])} ; r:sourceRevision {revision}']
        for key,v in flags.items():
            if v is not None:values.append('r:'+key+' '+('true' if v else 'false'))
        for key,v in e.get('numericGateFacts',{}).items():
            if isinstance(v,int) and not isinstance(v,bool):values.append('r:'+key+' '+str(v))
        rows.append(' ; '.join(values)+' .')
    return prefix+'\n'.join(rows),targets

async def prepare(args,context):
    asset=assets(context);normalized=normalize(args);model,bound=model_for(context,asset);bindings=validate_bindings(asset['atomBindings']['content'],model)
    base={'protocolVersion':'uap.recommendation-prepared/1','mode':normalized['mode'],'intent':normalized['intent'],'missingQuestions':normalized['missingQuestions'],'state':normalized['state'],'evaluations':[],'eligibleCandidates':[],'candidateCount':0,'unknownCount':0,'candidateScopeComplete':False,'sourceRevision':0,'toolRecords':[],'businessApproval':False,'sourceOntologyBinding':bound,'assetBindings':{k:{a:asset[k][a] for a in ['id','version','sha256']} for k in ['shape','strategy']}}
    if normalized['state']=='NEED_INPUT':base.update(dataGraph='',expectedTargets=[],authorizationRevision=None);return base
    c=client();intent=normalized['intent'];mode=normalized['mode'];root=bindings['decisionRoots'][mode];await c.access(context)
    # Ask the bank to evaluate the source atoms required by this task. The bank's
    # default check set is deliberately smaller than the ontology's full set.
    check_codes=sorted({a['核验定义代码'] for a in model['atoms'].values() if a.get('核验定义代码')})
    excluded={'fast_redemption_enabled','fast_redemption_remaining','redemption_quantity_ok','remaining_shares_ok','lot_holding_rollover_plan_ok'} if not intent.get('requires_redemption') and not intent.get('uses_existing_lots') else set()
    if intent.get('stage') not in {'application','signing'}:excluded|={'loan_materials','loan_application_evidence_complete'}
    if not intent.get('compares_actual_cost'):excluded|={'pricing_quote','comparable_actual_quote_available','annual_cost_disclosure_complete'}
    check_codes=[x for x in check_codes if x not in excluded]
    initial=(await c.snapshot(['product','product_share','account','sale_state'],context))['data']['entities'];kind='bank_wealth' if mode=='wealth' else 'loan'
    if not intent.get('account_id'):
        accounts=[x for x in initial['account'] if fresh(x) and x['data'].get('currency')=='CNY' and x['data'].get('status')=='ACTIVE']
        if len(accounts)==1:intent['account_id']=accounts[0]['data']['id']
    candidates,graph_query=await select_candidates(initial,mode,context)
    checked_by_product={}
    for product in candidates:
        pid=product['data']['id'];request={k:v for k,v in intent.items() if k in c.operations['bank.facts.query']['inputSchema']['properties']};request.update(product_id=pid,checks=check_codes);shares=[x for x in initial['product_share'] if x['data'].get('product_id')==pid]
        if len(shares)==1:request['product_share_id']=shares[0]['data']['id']
        await c.call('bank.facts.query',request,context,validate_access=False)
        checked_by_product[pid]=(await c.call('bank.facts.check',request,context,validate_access=False))['data']
    kinds=['customer','account','risk_assessment','product','product_share','product_terms','loan_policy','product_document','qualification','risk_scheme_mapping','holding','holding_lot','limit_check','liquidity_quote','calendar','quote','registered_product','check_definition','housing_exception','loan_application_evidence','bank_record','sale_state']
    snapshot=(await c.snapshot(kinds,context))['data'];entities=snapshot['entities'];revision=snapshot['revision'];coverage=snapshot['domain_coverage'];products=[x for x in entities['product'] if x['data'].get('kind')==kind]
    if {x['data']['id'] for x in products}!={x['data']['id'] for x in candidates}:raise WorkerError('BANK_REVISION_CONFLICT','候选范围在取数期间变化',409)
    evaluations=[];eligible=[]
    for product in products:
        pid=product['data']['id'];shares=[x for x in entities['product_share'] if x['data'].get('product_id')==pid];share=shares[0] if len(shares)==1 else None
        checked=checked_by_product[pid]
        # /checks can materialize contextual records. Bind its positive evidence
        # by exact entity versions to the final post-query snapshot, rather than
        # falsely claiming all earlier query revisions were the same revision.
        for check in checked.get('checks',[]):
            if check.get('status')!='PASS':continue
            for ref in check.get('evidence',[]):
                matches=[r for r in entities.get(ref.get('entity_type'),[]) if r['data']['id']==ref.get('entity_id') and r['meta'].get('version')==ref.get('version')]
                if not matches:raise WorkerError('BANK_EVIDENCE_VERSION_CONFLICT','核验引用与最终固定版本事实不一致',409)
        engine=Bank12ConditionEngine(model,entities,intent,product,share,{x['check']:x for x in checked.get('checks',[])},coverage,mode=mode,bindings=bindings);conclusion=engine.decision(root)
        constrained=T
        if intent.get('max_term_days') is not None:
            days=product['data'].get('term_days');constrained=truth(days<=intent['max_term_days']) if isinstance(days,int) and not isinstance(days,bool) else U
        conclusion=combine('and',[conclusion,constrained]);atoms=list(engine.atoms.values());byid={x['id']:x['truth'] for x in atoms};boolean=lambda key:True if byid.get(key)==T else False if byid.get(key)==F else None
        metric=lambda name:int(all(intent.get(k)==v for k,v in bindings['rankingMetrics'][name].get('intent',{}).items()) and byid.get(bindings['rankingMetrics'][name]['atom'])==T)
        gate=bindings['gateFlags'];flags={'ruleSatisfied':conclusion==T,'saleable':boolean(gate['saleable']),'channelAllowed':boolean(gate['channelAllowed']),'audienceAllowed':boolean(gate['audienceAllowed']),'amountEligible':conclusion==T,'riskEligible':boolean(gate['riskEligible']) if mode=='wealth' else True,'requestConstraintsSatisfied':True if constrained==T else False if constrained==F else None}
        evaluation={'product_id':pid,'product_share_id':share['data']['id'] if share else None,'productName':product['data'].get('name'),'kind':kind,'truth':conclusion,'atoms':atoms,'decisions':list(engine.decisions.values()),'conditionTrace':engine.nodes,'bankCheckStatus':checked['status'],'bankCheckSourceRevision':checked.get('source_revision'),'consistencyMode':'EVIDENCE_VERSIONS_BOUND_TO_FINAL_SNAPSHOT','gateFlags':flags,'unknownAtoms':[x for x in atoms if x['truth']==U],'failedAtoms':[x for x in atoms if x['truth']==F]};evaluations.append(evaluation)
        minimum=(engine.terms if mode=='wealth' else engine.policy) or {};minimum=minimum.get('data',{}).get('minimum' if mode=='wealth' else 'minimum_amount')
        evaluation['numericGateFacts']={'requestAmountMinor':intent['amount']['amount_minor'],'minimumAmountMinor':minimum.get('amount_minor') if isinstance(minimum,dict) else None,'applicableRisk':getattr(engine,'applicable_risk',None) if mode=='wealth' else 0,'customerCapacity':(engine.assessment or {}).get('data',{}).get('grade') if mode=='wealth' else 0}
        influential=decisive_unknowns(engine,root) if conclusion==U else set();evaluation['decisiveUnknownAtoms']=[x for x in atoms if x['id'] in influential]
        decisive=decisive_atoms(engine,root,F) if conclusion==F else set();evaluation['decisiveFalseAtoms']=[x for x in atoms if x['id'] in decisive]
        if conclusion==T:
            docs=[x for x in entities['product_document'] if x['data'].get('product_id')==pid and readable_document(x)];pd=product['data'];available=[x['data'].get('cash_available_at') for x in entities['liquidity_quote'] if x['data'].get('product_id')==pid and fresh(x) and x['data'].get('cash_available_at')]
            eligible.append({'product_id':pid,'product_share_id':evaluation['product_share_id'],'kind':kind,'registration_id':pd.get('registration_id'),**diversity_keys(product,entities),'fee_description':bool(pd.get('fee_terms')),'cash_available_at':min(available) if available else None,'metrics':{'document_available':int(bool(docs)),'risk_headroom':max(0,(engine.assessment or {}).get('data',{}).get('grade',0)-getattr(engine,'applicable_risk',0)) if mode=='wealth' else 0,'purpose_match':metric('purpose_match'),'credit_path':metric('credit_path'),'term_match':None if pd.get('term_days') is None else str(Decimal(1)/(1+abs(Decimal(pd['term_days'])-Decimal(intent.get('max_term_days',pd['term_days']))))),'yield_score':None}})
    await c.access(context);graph,targets=graph_for(evaluations,revision,mode);unknown=[e for e in evaluations if e['truth']==U]
    complete=coverage.get('product',{}).get('complete') is True
    base.update(state=aggregate(len(eligible),len(unknown),complete),intent=intent,missingQuestions=sorted({a['name'] for e in unknown for a in e['decisiveUnknownAtoms']}),evaluations=evaluations,eligibleCandidates=eligible,candidateCount=len(products),unknownCount=len(unknown),candidateScopeComplete=complete,sourceRevision=revision,authorizationRevision=c.authorization,toolRecords=c.calls,dataGraph=graph,expectedTargets=targets,quality={'classification':'BANK_SCENARIO_RULE_EVALUATION','dataModes':sorted({x['meta'].get('data_mode','UNKNOWN') for rows in entities.values() for x in rows}),'coverage':coverage},ontologyBinding={'id':model['id'],'version':model['version'],'sourceBundle':model['sourceBundle'],'sourceZipSha256':model['sourceZipSha256'],'runtimeSha256':asset['model']['sha256'],'ruleFileSha256':model['ruleFileSha256'],'platformSourceBindings':[bound],'businessApproval':False})
    expiries=[]
    for rows in entities.values():
        for row in rows:
            if not fresh(row):continue
            for raw in [row['meta'].get('expires_at'),row['meta'].get('effective_to'),row['data'].get('valid_through')]:
                end=instant(raw)
                if end:expiries.append(end)
    base['evidenceExpiresAt']=min(expiries).isoformat() if expiries else None
    base['graphQuery']={**graph_query,'sourceRevision':revision};return base

async def current_authorization(prepared,context):
    expiry=instant(prepared.get('evidenceExpiresAt'))
    if expiry and expiry<=datetime.now(timezone.utc):raise WorkerError('RECOMMENDATION_FACT_EXPIRED','本次银行事实已过期；原运行保留，不自动改用新事实',409)
    c=client();await c.access(context)
    if c.authorization!=prepared.get('authorizationRevision'):raise WorkerError('BANK_AUTHORIZATION_CHANGED','当前授权已变化，禁止使用原事实继续推荐',403)
    await c.call('bank.product.list',{'limit':1,'expected_revision':prepared['sourceRevision']},context,validate_access=False)
    return c.calls

async def validate(args,context):
    prepared=tool_gates.load(context,args,'prepare');asset=assets(context)
    if prepared['state']=='NEED_INPUT':return {'status':'NOT_RUN_NEED_INPUT','approvedIds':[],'checkedFocusCount':0,'preparationDigest':digest(prepared),'businessApproval':False}
    auth_checks=await current_authorization(prepared,context)
    base=os.getenv('UAP_SEMANTIC_BASE_URL','').rstrip('/');token=os.getenv('UAP_SERVICE_TOKEN')
    if not base or not token:raise WorkerError('SHACL_NOT_CONFIGURED','平台SHACL服务未配置',503)
    targets=prepared['expectedTargets'];request={'turtle':prepared['dataGraph'],'shapes':asset['shape']['content'],'validationPlan':{'version':'1','defaultView':'asserted','shapes':[{'shapeIri':BASE+'EligibleCandidateShape','expectedFocusNodes':targets,'minimumTargets':len(targets)}]}}
    async with httpx.AsyncClient(timeout=55,trust_env=False,follow_redirects=False) as http:
        response=await http.post(base+'/validate',headers={'X-UAP-Service-Token':token},json=request)
    if response.status_code!=200:raise WorkerError('SHACL_EXECUTION_FAILED','实际SHACL执行失败，禁止进入排序',502)
    value=response.json();quality=value.get('shapeValidation',{});count=quality.get('checkedFocusCount',0)
    if targets and (value.get('valid') is not True or quality.get('coverageComplete') is not True or count!=len(targets)):raise WorkerError('SHACL_COMPLIANCE_BLOCKED','银行候选校验或目标覆盖未通过，禁止进入排序',422)
    return {'status':'PASSED' if targets else 'NOT_APPLICABLE_NO_ELIGIBLE_CANDIDATES','approvedIds':[c['product_id'] for c in prepared['eligibleCandidates']] if targets else [],'checkedFocusCount':count,'preparationDigest':digest(prepared),'shapeId':asset['shape']['id'],'shapeVersion':asset['shape']['version'],'shapeDigest':asset['shape']['sha256'],'dataGraphDigest':hashlib.sha256(prepared['dataGraph'].encode()).hexdigest(),'engineResult':value,'authorizationChecks':auth_checks,'businessApproval':False}

def not_eligible(prepared):
    """Candidates that never reached ranking, with codes only (condition ids and reason codes, never fact values)."""
    codes=lambda rows:[{'id':a['id'],'reasonCode':a.get('reasonCode')} for a in rows]
    rejected=[];unknown=[]
    for e in prepared.get('evaluations') or []:
        if e['truth']==F:
            reasons=(['RULE_NOT_SATISFIED'] if e['gateFlags'].get('ruleSatisfied') is False and e.get('decisiveFalseAtoms') else [])+(['REQUEST_CONSTRAINT_NOT_MET'] if e['gateFlags'].get('requestConstraintsSatisfied') is False else [])
            rejected.append({'product_id':e['product_id'],'reasons':reasons or ['RULE_NOT_SATISFIED'],'decisiveConditions':codes(e.get('decisiveFalseAtoms',[]))})
        elif e['truth']==U:unknown.append({'product_id':e['product_id'],'reasons':['RULE_UNKNOWN'],'decisiveConditions':codes(e.get('decisiveUnknownAtoms',[]))})
    return {'rejected':rejected,'unknown':unknown}

async def rank(args,context):
    prepared=tool_gates.load(context,args,'prepare');verified=tool_gates.load(context,args,'validate');asset=assets(context)
    auth_checks=[] if prepared['state']=='NEED_INPUT' else await current_authorization(prepared,context)
    if verified['preparationDigest']!=digest(prepared):raise WorkerError('STRATEGY_RECEIPT_MISMATCH','校验回执与当前事实不一致',409)
    if prepared['eligibleCandidates'] and verified['status']!='PASSED':raise WorkerError('STRATEGY_COMPLIANCE_REQUIRED','不得跳过校验进行排序',403)
    candidates=[{**c,'compliancePassed':True} for c in prepared['eligibleCandidates'] if c['product_id'] in verified['approvedIds']]
    # The strategy comes from the signed grant of the registry's active, approved version, never from the package alone.
    granted=strategy_grants.verify(context,asset['strategy']['id'])
    mode=prepared['mode'] if prepared['mode'] in {'wealth','loan'} else 'wealth';policy,assignment=ranking.select_policy(granted['config'],mode,context);assignment={**assignment,'grant':granted['proof']};result=ranking.rank(candidates,policy)
    return {**result,**not_eligible(prepared),'assignment':assignment,'validationDigest':digest(verified),'preparationDigest':digest(prepared),'authorizationChecks':auth_checks}

async def deliver(args,context):
    prepared=tool_gates.load(context,args,'prepare');verified=tool_gates.load(context,args,'validate');ranked=tool_gates.load(context,args,'rank')
    if prepared['state']!='NEED_INPUT':await current_authorization(prepared,context)
    if ranked['validationDigest']!=digest(verified) or ranked['preparationDigest']!=digest(prepared):raise WorkerError('DELIVERY_GATE_MISMATCH','交付与校验、排序回执不一致',409)
    indices=ranked['product_indices'];state=prepared['state']
    if state!='NEED_INPUT':state='RECOMMENDED' if indices else 'NEED_DATA' if prepared['unknownCount'] or not prepared['candidateScopeComplete'] or ranked['excluded'] else 'NO_MATCH'
    return {**{k:prepared.get(k) for k in ['mode','intent','candidateCount','unknownCount','candidateScopeComplete','sourceRevision','authorizationRevision','evaluations','toolRecords','ontologyBinding','quality','missingQuestions']},'protocolVersion':'uap.banking-recommendation/1','state':state,'complete':state not in {'NEED_INPUT','NEED_DATA'},'product_indices':indices,'confirmedCount':len(indices),'cards':[{'kind':x['kind'],'product_id':x['product_id'],'product_share_id':x['product_share_id'],'rank':x['rank'],'nextAction':{'type':'BANK_PRODUCT_DETAIL','product_id':x['product_id'],'product_share_id':x['product_share_id']}} for x in indices],'compliance':verified,'ranking':ranked,'gateReceipts':{'prepare':digest(prepared),'validate':digest(verified),'rank':digest(ranked)},'businessApproval':False,'summary':'已完成本次场景规则核验与确定性排序。' if state=='RECOMMENDED' else '需要补充本次意图。' if state=='NEED_INPUT' else '已保留明确不满足、未知和缺项，未补造推荐。'}

async def execute(stage,args,context):
    assets(context)
    result=await tool_gates.execute(context,args,stage,lambda:globals()[stage](args,context))
    if stage=='prepare':
        return {k:result.get(k) for k in ['protocolVersion','state','mode','intent','candidateCount','unknownCount','candidateScopeComplete','sourceRevision','authorizationRevision','sourceOntologyBinding','assetBindings','graphQuery','missingQuestions']}|{'receiptDigest':digest(result),'completeFactsInFinalEvidence':True}
    return result
