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
# Evaluation kinds a binding may use (atom-bindings asset). Anything else is refused when the asset is loaded.
ATOM_KINDS={'fact_equals','fact_truthy','fact_present','mode_known','product_kind_for_mode','assessment_valid_through','intent_amount_positive',
            'intent_positive_int','terms_minimum','terms_increment','account_available','risk_scheme_mapping','intent_truthy','limit_check',
            'not_provided','debt_ratio','executor_control','options_contains','upper_bound','product_name_in','intent_in'}
OVERRIDE_KINDS={'sale_state_audience','risk_mapping_comparable','intent_equals','income_record_debt_ratio'}
DEFAULT_BINDINGS=Path(__file__).parent/'data'/'wealth-loan-atom-bindings.json'
def validate_bindings(value,model=None):
    """Structural check of an atom-bindings asset; with a model, every referenced condition must exist in it."""
    if not isinstance(value,dict) or not isinstance(value.get('atoms'),dict) or not isinstance(value.get('decisionRoots'),dict):raise WorkerError('BANK_RULE_BINDINGS_INVALID','条件绑定资产结构无效',422)
    for aid,b in value['atoms'].items():
        if not isinstance(b,dict) or b.get('kind') not in ATOM_KINDS:raise WorkerError('BANK_RULE_BINDINGS_INVALID','条件绑定使用了未支持的评估类型',422)
    for aid,b in value.get('runtimeOverrides',{}).items():
        if not isinstance(b,dict) or b.get('kind') not in OVERRIDE_KINDS:raise WorkerError('BANK_RULE_BINDINGS_INVALID','运行时覆盖使用了未支持的评估类型',422)
    if model is not None:
        atoms=set(value['atoms'])|set(value.get('runtimeOverrides',{}))|set(value.get('qualificationExistenceAtoms',[]))|{v for v in value.get('gateFlags',{}).values()}|{m['atom'] for m in value.get('rankingMetrics',{}).values()}|{x['atom'] for rows in value.get('legacyRankingBonuses',{}).values() for x in rows}
        if not atoms<=set(model['atoms']) or not set(value['decisionRoots'].values())<=set(model['decisions']):raise WorkerError('BANK_RULE_BINDINGS_INVALID','条件绑定引用了模型中不存在的条件或组合',422)
    return value
_default=None
def default_bindings():
    """The bindings the legacy bank.recommend.evaluate tool uses (a copy of the package asset, checked by a test)."""
    global _default
    if _default is None:_default=validate_bindings(json.loads(DEFAULT_BINDINGS.read_text(encoding='utf-8')))
    return _default
def aggregate(confirmed,unknown,complete):return 'RECOMMENDED' if confirmed else 'NEED_DATA' if unknown or not complete else 'NO_MATCH'
def rank_and_dedupe(eligible,products,entities,mode,bindings=None):
    bindings=bindings if bindings is not None else default_bindings()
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
            for bonus in bindings.get('legacyRankingBonuses',{}).get(mode,[]):
                if all(item.get('rankingInputs',{}).get(k)==v for k,v in bonus.get('intent',{}).items()) and any(a['id']==bonus['atom'] and a['truth']==T for a in item['atoms']):score+=bonus['bonus']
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
    def __init__(self,model,entities,intent,product,share=None,source_checks=None,coverage=None,mode=None,bindings=None):
        self.bindings=bindings if bindings is not None else default_bindings();self.model=model;self.entities=entities;self.intent=intent;self.product=product;self.share=share;self.source_checks=source_checks or {};self.coverage=coverage or {};self.atoms={};self.decisions={};self.nodes=[]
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
    def entity(self,name):
        return {'customer':self.customer,'assessment':self.assessment,'product':self.product,'terms':self.terms,'policy':self.policy,
                'share_or_product':self.share or self.product,'policy_or_product':self.policy or self.product}[name]
    def atom(self,aid):
        """Evaluate one source condition through its binding (atom-bindings asset): a fixed set of generic kinds.
        The executor holds no condition numbers; an atom without a binding stays UNKNOWN."""
        if aid in self.atoms:return self.atoms[aid]['truth']
        spec=self.model['atoms'][aid];code=spec.get('核验定义代码');refs=[];reason='FACT_MISSING_OR_STALE';v=U;i=self.intent;p=self.product;pd=p['data'];c=self.customer
        b=self.bindings['atoms'].get(aid);kind=(b or {}).get('kind')
        try:
            if code:v,reason,refs=self.qualification(code,aid in self.bindings.get('qualificationExistenceAtoms',[]))
            elif kind=='fact_equals':e=self.entity(b['entity']);x=self.fact(e,b['field']);v=truth(x==b['value']) if x is not None else U;refs=[e]
            elif kind=='fact_truthy':e=self.entity(b['entity']);x=self.fact(e,b['field']);v=truth(x);refs=[e]
            elif kind=='fact_present':e=self.entity(b['entity']);x=self.fact(e,b['field']);v=truth(x is not None);refs=[e]
            elif kind=='mode_known':v=truth(self.mode in {'wealth','loan'}) if self.mode else U;refs=[p]
            elif kind=='product_kind_for_mode':v=truth(pd.get('kind')==b['kinds'].get(self.mode)) if self.mode else U;refs=[p]
            elif kind=='assessment_valid_through':
                x=self.fact(self.assessment,b['field']);end=instant(x+b['endOfDay']) if x else None;v=truth(end>datetime.now(timezone.utc)) if x and end else U;refs=[self.assessment]
            elif kind=='intent_amount_positive':v=truth(money(i.get(b['field']))>0)
            elif kind=='intent_positive_int':v=truth(i[b['field']]>0) if isinstance(i.get(b['field']),int) else U
            elif kind=='terms_minimum':
                amount=money(i[b['amountField']]);minimum=self.fact(self.terms,b['termsField'])
                if minimum is not None:v=truth(amount>=money(minimum))
                refs=[self.terms]
            elif kind=='terms_increment':
                amount=money(i[b['amountField']]);increment=self.fact(self.terms,b['incrementField']);anchor=self.fact(self.terms,b['anchorField'])
                if increment is not None and anchor is not None:v=truth(money(increment)>0 and (amount-money(anchor))%money(increment)==0)
                refs=[self.terms]
            elif kind=='account_available':
                account=self._choose('account',id=i.get(b['accountField'])) if i.get(b['accountField']) else None;x=self.fact(account,b['availableField']);v=truth(money(x)>=money(i.get(b['amountField']))) if x is not None else U;refs=[account]
            elif kind=='risk_scheme_mapping':
                rows=[x for x in self.entities.get('risk_scheme_mapping',[]) if fresh(x) and x['data'].get('approval_status')=='APPROVED' and x['data'].get('approval_document_id')];customerGrade=self.fact(self.assessment,'grade');mapped=[]
                for e in rows:
                    d=e['data']
                    if d.get('target_scheme')!=self.fact(self.assessment,'scheme') or d.get('source_scheme') not in {pd.get('risk_scheme'),pd.get('seller_risk_scheme'),pd.get('manager_risk_scheme')}:continue
                    mappings=d.get('mappings',[])
                    if isinstance(mappings,list):mapped.extend(x['comparable_grade'] for x in mappings if x.get('source_grade')==pd.get('risk_grade') and isinstance(x.get('comparable_grade'),(int,float)))
                v=truth(max(mapped)<=customerGrade) if mapped and customerGrade is not None else U;refs=rows;reason=b['reason']
            elif kind=='intent_truthy':v=truth(i.get(b['field']))
            elif kind=='limit_check':
                row=self._choose('limit_check',product_id=self.pid,check=b['check']);remaining=self.fact(row,b['remainingField']);v=truth(money(i.get(b['intentField']))<=money(remaining)) if remaining is not None else U;refs=[row]
            elif kind=='not_provided':reason=b['reason']
            elif kind=='debt_ratio':
                income=self.fact(c,b['incomeField']);debt=self.fact(c,b['debtField']);v=truth(money(debt)/money(income)>Decimal(b['threshold'])) if income and debt is not None and money(income)>0 else U;refs=[c];reason=b['reason']
            elif kind=='executor_control':v=truth(getattr(self,'system',{}).get(b['key']));reason=b['reason']
            elif kind=='options_contains':
                e=self.policy or p;field=b['policyField'] if self.policy else b['productField'];options=self.fact(e,field);selection=i.get(b['intentField']);v=truth(selection in options) if options and selection is not None else U;refs=[e]
            elif kind=='upper_bound':
                e=self.policy or p;bound=self.fact(e,b['boundField']);x=i.get(b['intentField']);v=truth((money(x) if isinstance(x,dict) else Decimal(str(x)))<=(money(bound) if isinstance(bound,dict) else Decimal(str(bound)))) if bound is not None and x is not None else U;refs=[e]
            elif kind=='product_name_in':v=truth(pd.get('name') in b['names']);refs=[p];reason=b['reason']
            elif kind=='intent_in':
                source=b.get('allowedFrom');allowed=(self.fact(self.entity(source['entity']),source['field']) or []) if source else b['allowed'];field=b['field'];v=truth(i[field] in allowed) if field in i and allowed else U
            elif kind is None:reason='MISSING_EXPLICIT_SOURCE_BINDING'
            else:raise WorkerError('BANK_RULE_BINDING_UNSUPPORTED','条件绑定使用了未支持的评估类型',422)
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
    model=json.loads(raw);bindings=validate_bindings(default_bindings(),model);root=bindings['decisionRoots'][mode]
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
        bankChecks={c['check']:c for c in checked['data'].get('checks',[])};engine=ConditionEngine(model,entities,intent,product,share,bankChecks,coverage,mode=mode,bindings=bindings);conclusion=engine.decision(root)
        # Expired/public/display-only inputs cannot certify current admission even when a descriptive atom matches.
        quality=fresh(product) and product['meta'].get('data_mode') not in {'PUBLIC_RESEARCH_SNAPSHOT','DISPLAY_ONLY_CATALOG'} and 'TEST_ONLY' not in str(product['meta'].get('data_mode',''))
        if conclusion==T and not quality:conclusion=U
        evaluations.append({'product_id':pid,'product_share_id':share['data']['id'] if share else None,'kind':candidateKind,'truth':conclusion,'decision':root,'sourceQuality':product['meta'],'productName':product['data'].get('name'),'rankingInputs':{'guarantee':intent.get('guarantee')},'atoms':list(engine.atoms.values()),'decisions':list(engine.decisions.values()),'conditionTrace':engine.nodes,'bankCheckStatus':checked['data'].get('status'),'failedAtoms':[a for a in engine.atoms.values() if a['truth']==F],'unknownAtoms':[a for a in engine.atoms.values() if a['truth']==U]})
    complete=coverage.get('product',{}).get('complete') is True;eligible=[e for e in evaluations if e['truth']==T];unknown=[e for e in evaluations if e['truth']==U];indices=[]
    if eligible:
        # All source hard gates are required; scoring never elevates an UNKNOWN candidate.
        indices=rank_and_dedupe(eligible,products,entities,mode,bindings)
    state=aggregate(len(indices),len(unknown),complete);required=set()
    for e in unknown:
        for atom in e['unknownAtoms']:required.add(atom['name'])
    # Verify current authorization after the complete read/check cycle too.
    await client.access(context)
    documents=[{'toolId':d['toolId'],'sha256':d['sha256'],'meta':d['envelope']['meta']} for d in client.documents]
    return {'protocolVersion':'uap.banking-recommendation/1','state':state,'complete':state!='NEED_DATA','product_indices':indices,'cards':[{'kind':x['kind'],'product_id':x['product_id'],'product_share_id':x['product_share_id'],'rank':x['rank'],'nextAction':{'type':'BANK_PRODUCT_DETAIL','product_id':x['product_id'],'product_share_id':x['product_share_id']}} for x in indices],'mode':mode,'customer_id':client.customer(context),'sourceRevision':revision,'authorizationRevision':client.authorization,'candidateScopeComplete':complete,'candidateCount':len(products),'confirmedCount':len(indices),'unknownCount':len(unknown),'evaluations':evaluations,'missingQuestions':sorted(required),'toolRecords':client.calls,'evidenceDocuments':documents,'ontologyBinding':{'id':model['id'],'version':model['version'],'sourceBundle':model['sourceBundle'],'sourceZipSha256':model['sourceZipSha256'],'runtimeSha256':client.config['runtimeDigest'],'decisionTrees':len(model['decisions']),'atomicDefinitions':len(model['atoms']),'platformSourceBindings':context.get('sourceOntologyBindings',[]),'businessApproval':False},'quality':{'classification':'BANK_HTTP_ON_SOURCE_LABELLED_DATA','dataModes':sorted({x['meta'].get('data_mode','UNKNOWN') for rows in entities.values() for x in rows}),'coverage':coverage},'businessApproval':False,'summary':'当前依据不足，需补充数据；未把未知、过期或范围不完整当作推荐通过。' if state=='NEED_DATA' else '已完成固定本体条件求值；办理和审批由银行流程承接。'}
