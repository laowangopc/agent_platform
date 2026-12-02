"""Controlled execution of fixed source condition trees; no LLM can certify a business atom."""
from __future__ import annotations
import json,os,re,copy,hashlib
from datetime import datetime,timezone
from decimal import Decimal
from pathlib import Path
from .bank_data import instant,sha
from .common import WorkerError

T='TRUE';F='FALSE';U='UNKNOWN'
def truth(value):return T if value is True else F if value is False else U
def money(value):
    if not isinstance(value,dict) or set(value)!={'amount_minor','currency','scale'} or isinstance(value['amount_minor'],bool) or not isinstance(value['amount_minor'],int) or abs(value['amount_minor'])>9007199254740991 or value['currency']!='CNY' or value['scale']!=2:raise ValueError('金额单位或安全整数无效')
    return Decimal(value['amount_minor'])/100
def combine(op,values):
    if op=='and':return F if F in values else U if U in values else T
    if op=='or':return T if T in values else U if U in values else F
    raise ValueError('unsupported operator')
def aggregate(confirmed,unknown,complete):return 'RECOMMENDED' if confirmed else 'NEED_DATA' if unknown or not complete else 'NO_MATCH'
def rank_and_dedupe(eligible,products,entities,mode):
    ranked=[]
    for item in eligible:
        original=next(x['data'] for x in products if x['data']['id']==item['product_id']);score=Decimal(50)
        docs=[x for x in entities.get('product_document',[]) if x['data'].get('product_id')==item['product_id'] and fresh(x)]
        if mode=='wealth':
            if docs:score+=15
            # An approved comparable grade is required; never compare unapproved cross-system ordinal numbers.
            approved=[x['data'] for x in entities.get('risk_scheme_mapping',[]) if fresh(x) and x['data'].get('approval_status')=='APPROVED' and x['data'].get('approval_document_id')]
            grade=next((m.get('mappings',{}).get(str(original.get('risk_grade'))) for m in approved if isinstance(m.get('mappings'),dict)),None)
            assessment=(entities.get('risk_assessment') or [{}])[0].get('data',{}).get('grade')
            if isinstance(grade,(int,float)) and isinstance(assessment,(int,float)):score+=2*max(Decimal(0),Decimal(str(assessment))-Decimal(str(grade)))
        else:
            if any(a['id']=='A43' and a['truth']==T for a in item['atoms']):score+=20
            if item.get('rankingInputs',{}).get('guarantee')=='credit' and any(a['id']=='A71' and a['truth']==T for a in item['atoms']):score+=5
        extra=original.get('ranking_score')
        if extra is not None:score+=Decimal(str(extra))
        liquid=[x['data'].get('cash_available_at') for x in entities.get('liquidity_quote',[]) if x['data'].get('product_id')==item['product_id'] and fresh(x) and x['data'].get('cash_available_at')]
        key=original.get('registration_id') if mode=='wealth' else item['product_id']
        if key:ranked.append((-score,not bool(original.get('fee_terms')),min(liquid) if liquid else '9999',item['product_id'],key,item,score))
    seen=set();out=[]
    for _,_,_,_,key,item,score in sorted(ranked,key=lambda x:x[:4]):
        if key in seen:continue
        seen.add(key);out.append({'kind':item['kind'],'product_id':item['product_id'],'product_share_id':item['product_share_id'],'rank':len(out)+1,'score':str(score)})
        if len(out)==3:break
    return out
def fresh(envelope,field=None,now=None):
    if not envelope:return False
    now=now or datetime.now(timezone.utc);m=envelope.get('meta',{});d=envelope.get('data',{})
    m={**m,**d.get('fact_provenance',{}).get(field,{})} if field else m
    if m.get('deleted') or m.get('quality') in {'STALE','UNKNOWN','CONFLICT'} or m.get('status') in {'DATED_TEST_ONLY_SOURCE','UNKNOWN_NO_EXPLICIT_BUSINESS_EVIDENCE'}:return False
    for key in ['expires_at','effective_to','valid_through']:
        end=instant(m.get(key))
        if end and end<=now:return False
    start=instant(m.get('effective_from'))
    return not start or start<=now
def value_at(data,path):
    for k in path.split('.'):
        if not isinstance(data,dict) or k not in data:return None
        data=data[k]
    return data

class ConditionEngine:
    def __init__(self,model,entities,intent,product,share=None,source_checks=None,coverage=None,mode=None):
        self.model=model;self.entities=entities;self.intent=intent;self.product=product;self.share=share;self.source_checks=source_checks or {};self.coverage=coverage or {};self.atoms={};self.decisions={};self.nodes=[]
        self.pid=product['data']['id'];self.sid=share['data']['id'] if share else None;self.mode=mode
        self.customer=(entities.get('customer') or [None])[0];self.assessment=self._choose('risk_assessment');self.policy=self._choose('loan_policy',product_id=self.pid);self.terms=self._choose('product_terms',product_id=self.pid,purchase_stage=intent.get('purchase_stage'),product_share_id=self.sid)
    def _choose(self,key,**filters):
        rows=[x for x in self.entities.get(key,[]) if all(v is None or x['data'].get(k)==v for k,v in filters.items())]
        if len(rows)!=1:return None
        return rows[0]
    def fact(self,e,key):return e['data'].get(key) if fresh(e,key) else None
    def qualification(self,code,existence=False):
        rows=[]
        for e in self.entities.get('qualification',[]):
            d=e['data'];ctx=d.get('context') or {}
            if d.get('check')!=code or d.get('product_id') not in {None,self.pid}:continue
            actual={**self.intent,'product_id':self.pid,'product_share_id':self.sid}
            if any(v is not None and actual.get(k)!=v for k,v in ctx.items()):continue
            if fresh(e) and d.get('status',d.get('check_status')) not in {'STALE','UNKNOWN'}:rows.append(e)
        values=[]
        for e in rows:
            d=e['data'];v=d.get('value');v=v.get('boolean_value') if isinstance(v,dict) else v
            if v is None:v=True if d.get('status')=='PASS' else False if d.get('status')=='FAIL' else None
            if isinstance(v,bool) and d.get('evidence'):values.append((v,e))
        if len(values)>1 and len({v for v,_ in values})>1:return U,'CONFLICT',rows
        if len(values)==1:return (T if existence else truth(values[0][0])),'QUALIFICATION_RECORD',rows
        check=self.source_checks.get(code)
        if check and check.get('evidence') and check.get('status') in {'PASS','FAIL'}:
            return (T if existence else T if check['status']=='PASS' else F),'BANK_LOCAL_CHECK',[check]
        return U,(check or {}).get('reason_code','FACT_MISSING_OR_STALE'),rows
    def atom(self,aid):
        if aid in self.atoms:return self.atoms[aid]['truth']
        spec=self.model['atoms'][aid];code=spec.get('核验定义代码');refs=[];reason='FACT_MISSING_OR_STALE';v=U;n=int(aid[1:]);i=self.intent;p=self.product;pd=p['data'];c=self.customer
        try:
            if code:v,reason,refs=self.qualification(code,126<=n<=132)
            elif n in {1,2,3}:
                if n==1:x=self.fact(c,'subject_type');v=truth(x=='natural_person') if x is not None else U
                elif n==2:v=truth(self.mode in {'wealth','loan'}) if self.mode else U
                else:v=truth(pd.get('kind')=={'wealth':'bank_wealth','loan':'loan'}.get(self.mode)) if self.mode else U
                refs=[c] if n==1 else [p]
            elif n in {12,13,57}:x=self.fact(c,'civil_capacity');v=truth(x==('limited' if n==13 else 'full')) if x is not None else U;refs=[c]
            elif n in {11}:e=self.share or p;x=self.fact(e,'personal_audience_confirmed');v=truth(x);refs=[e]
            elif n==16:x=self.fact(self.assessment,'state');v=truth(x=='VALID') if x is not None else U;refs=[self.assessment]
            elif n==17:
                x=self.fact(self.assessment,'valid_through');v=truth(instant(x+'T23:59:59+08:00')>datetime.now(timezone.utc)) if x and instant(x+'T23:59:59+08:00') else U;refs=[self.assessment]
            elif n in {22,44}:v=truth(money(i.get('amount'))>0)
            elif n==45:v=truth(i['term_months']>0) if isinstance(i.get('term_months'),int) else U
            elif n in {24,25}:
                amount=money(i['amount']);minimum=self.fact(self.terms,'minimum');increment=self.fact(self.terms,'increment');anchor=self.fact(self.terms,'increment_anchor')
                if n==24 and minimum is not None:v=truth(amount>=money(minimum))
                elif n==25 and increment is not None and anchor is not None:v=truth(money(increment)>0 and (amount-money(anchor))%money(increment)==0)
                refs=[self.terms]
            elif n==30:
                account=self._choose('account',id=i.get('account_id')) if i.get('account_id') else None;x=self.fact(account,'available');v=truth(money(x)>=money(i.get('amount'))) if x is not None else U;refs=[account]
            elif n==21:
                rows=[x for x in self.entities.get('risk_scheme_mapping',[]) if fresh(x) and x['data'].get('approval_status')=='APPROVED' and x['data'].get('approval_document_id')];customerGrade=self.fact(self.assessment,'grade');mapped=[]
                for e in rows:
                    d=e['data']
                    if d.get('target_scheme')!=self.fact(self.assessment,'scheme') or d.get('source_scheme') not in {pd.get('risk_scheme'),pd.get('seller_risk_scheme'),pd.get('manager_risk_scheme')}:continue
                    mappings=d.get('mappings',[])
                    if isinstance(mappings,list):mapped.extend(x['comparable_grade'] for x in mappings if x.get('source_grade')==pd.get('risk_grade') and isinstance(x.get('comparable_grade'),(int,float)))
                v=truth(max(mapped)<=customerGrade) if mapped and customerGrade is not None else U;refs=rows;reason='APPROVED_RISK_SCHEME_MAPPING_REQUIRED'
            elif n==80:v=truth(i.get('uses_fast_redemption'))
            elif n==82:
                row=self._choose('limit_check',product_id=self.pid,check='fast_redemption_limit');remaining=self.fact(row,'remaining');v=truth(money(i.get('fast_redemption_amount'))<=money(remaining)) if remaining is not None else U;refs=[row]
            elif n==92:reason='BANK_REQUIRED_CHECK_DEFINITION_NOT_PROVIDED'
            elif n==94:
                income=self.fact(c,'monthly_income');debt=self.fact(c,'total_monthly_debt_repayment');v=truth(money(debt)/money(income)>Decimal('0.5')) if income and debt is not None and money(income)>0 else U;refs=[c];reason='BANK_TOTAL_MONTHLY_DEBT_FIELD_REQUIRED'
            elif n in {95,96,97,98,99,100,101,102,104,105}:
                key={95:'decision_reasons_recorded',96:'card_claims_within_scope',97:'audit_record_written',98:'relevant_input_changed',99:'recomputed_from_current_inputs',100:'demo_mode',101:'mock_dependencies_labeled',102:'real_judgment_mode',104:'only_eligible_candidates_ranked',105:'existing_ranking_and_dedup_applied'}[n];v=truth(getattr(self,'system',{}).get(key));reason='EXECUTOR_CONTROL_REQUIRES_ACTUAL_COMPLETION'
            elif n in {43,46,58,74}:
                e=self.policy or p;field='supported_guarantees' if n==74 and self.policy else 'guarantees' if n==74 else 'allowed_purposes' if self.policy else 'purposes';options=self.fact(e,field);selection=i.get('guarantee' if n==74 else 'purpose');v=truth(selection in options) if options and selection is not None else U;refs=[e]
            elif n in {47,49,53,54,61,65,67,70,72}:
                field={47:'maximum_amount',49:'maximum_term_months',53:'maximum_amount',54:'maximum_term_months',61:'max_house_age_years_principle',65:'maximum_amount',67:'online_maximum_amount',70:'maximum_term_months',72:'non_mortgage_max_months'}[n];e=self.policy or p;bound=self.fact(e,field);x=i.get('house_age_years' if n==61 else 'term_months' if n in {49,54,70,72} else 'amount');v=truth((money(x) if isinstance(x,dict) else Decimal(str(x)))<=(money(bound) if isinstance(bound,dict) else Decimal(str(bound)))) if bound is not None and x is not None else U;refs=[e]
            elif n in {48,50,51,126}:
                field='civil_capacity' if n==48 else 'lawful_business_operator' if n==51 else 'stable_income';x=self.fact(c,field);v=truth(x is not None) if n==126 else truth(x=='full') if n==48 and x is not None else truth(x);refs=[c]
            elif n in {75,108,117,121,122,123,124}:
                names={75:['徽银e贷'],108:['个人住房贷款','个人二手住房贷款'],117:['装修e贷'],121:['云押贷'],122:['个人住房贷款'],123:['个人二手住房贷款'],124:['装修e贷']};v=truth(pd.get('name') in names[n]);refs=[p];reason='EXACT_PRODUCT_IDENTITY'
            elif n in {52,73,55,56,59,69,71,63,64,66,106,40,41,5,7,34,38,76,78,83,86,88,91,115}:
                field,allowed={52:('purpose',['business']),73:('purpose',['decoration']),55:('guarantee',['mortgage']),56:('guarantee',['pledge']),59:('guarantee',['mortgage']),69:('guarantee',['mortgage']),71:('guarantee',['credit','guarantee']),63:('decoration_house_relation',['self_owned']),64:('decoration_house_relation',self.fact(self.policy,'permitted_decoration_relations') or []),66:('channel',['mobile','online']),106:('channel',['mobile','online']),40:('principal_requirement',['accept_fluctuation']),41:('principal_requirement',['no_loss']),5:('external_share',[True]),7:('entry',['proactive_marketing']),34:('uses_existing_lots',[True]),38:('uses_professional_treatment',[True]),76:('requires_redemption',[True]),78:('partial_redemption',[True]),83:('new_assessment_requested',[True]),86:('special_protection_required',[True]),88:('compares_actual_cost',[True]),91:('stage',['signing']),115:('is_auction_house',[True])}[n];v=truth(i[field] in allowed) if field in i and allowed else U
            else:reason='MISSING_EXPLICIT_SOURCE_BINDING'
        except (KeyError,TypeError,ValueError,ArithmeticError):v=U;reason='MISSING_OR_INVALID_VALUE'
        if v!=U and reason=='FACT_MISSING_OR_STALE':reason='EXPLICIT_VALUE_COMPARISON'
        refs=[{'id':e.get('data',e).get('id'),'meta':e.get('meta'),'sha256':sha(e)} for e in refs if isinstance(e,dict)]
        self.atoms[aid]={'id':aid,'name':spec['名称'],'truth':v,'reasonCode':reason,'sourcePaths':spec.get('字段路径'),'checkCode':code or None,'sources':refs,'requestDigest':sha(i)};return v
    def decision(self,did,stack=()):
        if did in stack or len(stack)>40:raise WorkerError('BANK_RULE_CYCLE','组合规则循环或超出边界',422)
        if did in self.decisions:return self.decisions[did]['truth']
        d=self.model['decisions'][did];index={n['节点']:n for n in d['nodes']};children={}
        for node in d['nodes']:children.setdefault(node['父节点'],[]).append(node)
        def node(n,ancestors=()):
            ident=n['节点']
            if ident in ancestors:raise WorkerError('BANK_RULE_CYCLE','条件树包含循环',422)
            op=n['运算'];rows=sorted(children.get(ident,[]),key=lambda r:int(r['序号']));values=[node(r,ancestors+(ident,)) for r in rows]
            if op.startswith('且'):v=combine('and',values)
            elif op.startswith('或'):v=combine('or',values)
            elif op=='检查单项条件':v=self.atom(n['条件'])
            elif op=='调用子组合':v=self.decision(n['子组合'],stack+(did,))
            elif op=='固定结果':v={'满足':T,'不满足':F,'未知':U}.get(n['固定值'],U)
            elif op=='如果，否则分支':
                branches={r['分支']:v for r,v in zip(rows,values)};condition=branches.get('判断条件',U);v=branches.get('满足时',U) if condition==T else branches.get('不满足时',U) if condition==F else U
            else:raise WorkerError('BANK_RULE_OPERATOR_UNSUPPORTED','固定本体包含未支持的条件树操作',422)
            self.nodes.append({'nodeId':ident,'operator':op,'truth':v});return v
        roots=children.get('',[])
        if len(roots)!=1:raise WorkerError('BANK_RULE_TREE_INVALID','组合规则根节点无效',422)
        v=node(roots[0]);self.decisions[did]={'id':did,'ruleId':d['ruleId'],'name':d['name'],'truth':v,'sourceClause':d['clause']};return v

async def recommend(client,args,context):
    mode=args.get('mode','wealth');intent=copy.deepcopy(args.get('intent',{}))
    if mode not in {'wealth','loan'}:raise WorkerError('BANK_INTENT_INVALID','仅支持理财或贷款推荐',422)
    reserved={'customer_id','customerId','url','baseUrl','Authorization','client_secret','facts','atoms','overrides','judgedAt'}
    if reserved.intersection(intent):raise WorkerError('BANK_INTENT_DENIED','客户、来源与规则事实由服务端绑定',403)
    modelPath=Path(client.config['runtimeFile']);raw=modelPath.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=client.config['runtimeDigest']:raise WorkerError('BANK_RUNTIME_DIGEST_CHANGED','本体执行版本摘要变化',409)
    model=json.loads(raw)
    if context.get('runId'):
        binding=next((b for b in context.get('sourceOntologyBindings',[]) if b.get('bundleId')=='wealth-loan' and b.get('version')=='1.0.0'),None)
        if not binding or not any(f.get('path','').endswith('/rules/rule_clauses.json') and f.get('sha256')==model['ruleFileSha256'] for f in binding.get('sourceFiles',[])):
            raise WorkerError('BANK_ONTOLOGY_SOURCE_BINDING_REQUIRED','当前运行未绑定实际平台本体的固定规则原件',409)
    await client.access(context)
    kinds=['customer','account','risk_assessment','product','product_share','product_terms','loan_policy','product_document','qualification','risk_scheme_mapping','holding','holding_lot','limit_check','liquidity_quote','calendar','quote','check_definition','housing_exception','loan_application_evidence']
    candidateKind='bank_wealth' if mode=='wealth' else 'loan'
    # Bank 1.2 exposes contextual facts separately. Materialize them before the
    # final version-pinned read; early contexts are never mixed into that snapshot.
    prefetched=None
    if 'bank.facts.query' in client.operations:
        initial=(await client.snapshot(['product','product_share'],context))['data']['entities'];prefetched={x['data']['id'] for x in initial['product'] if x['data'].get('kind')==candidateKind}
        for product in initial['product']:
            pid=product['data']['id']
            if pid not in prefetched:continue
            request={'product_id':pid,**{k:v for k,v in intent.items() if k in client.operations['bank.facts.query']['inputSchema']['properties']}}
            shares=[x for x in initial['product_share'] if x['data'].get('product_id')==pid]
            if len(shares)==1:request['product_share_id']=shares[0]['data']['id']
            await client.call('bank.facts.query',request,context,validate_access=False)
    snapshot=await client.snapshot(kinds,context);source=snapshot['data'];entities=source['entities'];revision=source['revision'];coverage=source.get('domain_coverage',{});products=[x for x in entities.get('product',[]) if x['data'].get('kind')==candidateKind];evaluations=[]
    if prefetched is not None and {x['data']['id'] for x in products}!=prefetched:raise WorkerError('BANK_REVISION_CONFLICT','准备银行事实期间候选范围变化，不能合并',409)
    for product in products:
        pid=product['data']['id'];shares=[s for s in entities.get('product_share',[]) if s['data'].get('product_id')==pid];share=shares[0] if len(shares)==1 else None
        request={'customer_id':client.customer(context),'product_id':pid,**{k:v for k,v in intent.items() if k in client.operations['bank.facts.check']['inputSchema']['properties']}}
        if share:request['product_share_id']=share['data']['id']
        checked=await client.call('bank.facts.check',request,context,validate_access=False)
        if checked['data'].get('source_revision')!=revision:raise WorkerError('BANK_REVISION_CONFLICT','核验和快照不是同一银行数据版本',409)
        bankChecks={c['check']:c for c in checked['data'].get('checks',[])};engine=ConditionEngine(model,entities,intent,product,share,bankChecks,coverage,mode=mode);conclusion=engine.decision('D17' if mode=='wealth' else 'D27')
        # Expired/public/display-only inputs cannot certify current admission even when a descriptive atom matches.
        quality=fresh(product) and product['meta'].get('data_mode') not in {'PUBLIC_RESEARCH_SNAPSHOT','DISPLAY_ONLY_CATALOG'} and 'TEST_ONLY' not in str(product['meta'].get('data_mode',''))
        if conclusion==T and not quality:conclusion=U
        evaluations.append({'product_id':pid,'product_share_id':share['data']['id'] if share else None,'kind':candidateKind,'truth':conclusion,'decision':'D17' if mode=='wealth' else 'D27','sourceQuality':product['meta'],'productName':product['data'].get('name'),'rankingInputs':{'guarantee':intent.get('guarantee')},'atoms':list(engine.atoms.values()),'decisions':list(engine.decisions.values()),'conditionTrace':engine.nodes,'bankCheckStatus':checked['data'].get('status'),'failedAtoms':[a for a in engine.atoms.values() if a['truth']==F],'unknownAtoms':[a for a in engine.atoms.values() if a['truth']==U]})
    complete=coverage.get('product',{}).get('complete') is True;eligible=[e for e in evaluations if e['truth']==T];unknown=[e for e in evaluations if e['truth']==U];indices=[]
    if eligible:
        # All source hard gates are required; scoring never elevates an UNKNOWN candidate.
        indices=rank_and_dedupe(eligible,products,entities,mode)
    state=aggregate(len(indices),len(unknown),complete);required=set()
    for e in unknown:
        for atom in e['unknownAtoms']:required.add(atom['name'])
    # Verify current authorization after the complete read/check cycle too.
    await client.access(context)
    documents=[{'toolId':d['toolId'],'sha256':d['sha256'],'meta':d['envelope']['meta']} for d in client.documents]
    return {'protocolVersion':'uap.banking-recommendation/1','state':state,'complete':state!='NEED_DATA','product_indices':indices,'cards':[{'kind':x['kind'],'product_id':x['product_id'],'product_share_id':x['product_share_id'],'rank':x['rank'],'nextAction':{'type':'BANK_PRODUCT_DETAIL','product_id':x['product_id'],'product_share_id':x['product_share_id']}} for x in indices],'mode':mode,'customer_id':client.customer(context),'sourceRevision':revision,'authorizationRevision':client.authorization,'candidateScopeComplete':complete,'candidateCount':len(products),'confirmedCount':len(indices),'unknownCount':len(unknown),'evaluations':evaluations,'missingQuestions':sorted(required),'toolRecords':client.calls,'evidenceDocuments':documents,'ontologyBinding':{'id':model['id'],'version':model['version'],'sourceBundle':model['sourceBundle'],'sourceZipSha256':model['sourceZipSha256'],'runtimeSha256':client.config['runtimeDigest'],'decisionTrees':len(model['decisions']),'atomicDefinitions':len(model['atoms']),'platformSourceBindings':context.get('sourceOntologyBindings',[]),'businessApproval':False},'quality':{'classification':'BANK_HTTP_ON_SOURCE_LABELLED_DATA','dataModes':sorted({x['meta'].get('data_mode','UNKNOWN') for rows in entities.values() for x in rows}),'coverage':coverage},'businessApproval':False,'summary':'当前依据不足，需补充数据；未把未知、过期或范围不完整当作推荐通过。' if state=='NEED_DATA' else '已完成固定本体条件求值；办理和审批由银行流程承接。'}
