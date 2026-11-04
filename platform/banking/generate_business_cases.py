"""Executable synthetic snapshot cases, distinct from scalar rule vectors.

This emits fixtures and expectations; it does not execute or pass acceptance.
Every case resets its documented object types and captures a new snapshot.
"""
from copy import deepcopy
from datetime import date
import hashlib
import json
from pathlib import Path

from banking.mock.app import fixtures
from banking.generate_packages import SCENARIOS, VERSION, save

ROOT=Path(__file__).resolve().parent


def state(value):return 'unknown' if value is None else 'pass' if value else 'fail'


def blank(value):return value is None or isinstance(value,str) and not value.strip()


def base_objects(app):
    raw=fixtures();customer='synthetic-person-001' if app=='bank-wealth-suitability' else 'synthetic-enterprise-001'
    objects=[{'type':'BankingCase','id':'synthetic-case-001','values':{'caseTitle':'独立合成快照场景','caseStatus':'DRAFT','targetCustomerId':customer,'selectedProductId':'synthetic-product-001','evaluationDate':'2026-10-24','requestedTermMonths':12,**({'templateApplicable':True} if app in {'bank-corporate-account','bank-wealth-suitability'} else {})}}]
    for row in raw['customers']:
        objects.append({'type':'Customer','id':row['id'],'values':{'customerId':row['id'],'customerName':row['name'],'sourceVersion':1,'sourceAsOf':row['asOf'],'customerActive':row['active'],**{k:row[k] for k in ['riskTolerance','professionalInvestor','assessmentValidUntil','maximumTermMonths'] if k in row}}})
    for row in raw['documents']:
        objects.append({'type':'EvidenceItem','id':row['id'],'values':{'kind':row['kind'],'digest':row['digest'],'validUntil':row['validUntil'],'evidenceStatus':row['status'],'subjectObjectId':row['customerId'],**{k:row[k] for k in ['period','assets','liabilities','equity','relatedSubjectId'] if k in row}}})
    if app=='bank-wealth-suitability':
        row=raw['products'][0];objects.append({'type':'Product','id':row['id'],'values':{'productId':row['id'],'productRiskLevel':row['riskLevel'],'productValidUntil':row['validUntil'],'requiresProfessionalInvestor':row['requiresProfessionalInvestor'],'productTermMonths':row['termMonths'],'disclosureVersion':row['disclosureVersion'],'productStatus':row['status']}})
    if app=='bank-credit-exposure':
        row=raw['facilities'][0];objects.append({'type':'ExposureItem','id':row['id'],'values':{'sourceFacilityId':row['id'],'customerId':row['customerId'],'currency':row['currency'],'asOf':row['asOf'],'drawnAmount':row['drawnAmount'],'guaranteeAmount':row['guaranteeAmount'],'creditLimit':row['limit']}})
    if app=='bank-sme-presign':
        package=json.loads((ROOT/'packages'/f'{app}.json').read_text(encoding='utf-8'))
        objects.extend(deepcopy([s for s in package['seedObjects'] if s['type']=='ContractDraft']))
    return objects


def decisions(app, objects):
    by=lambda typ:[o['values'] for o in objects if o['type']==typ]
    case=by('BankingCase')[0];customer=[c for c in by('Customer') if c['customerId']==case['targetCustomerId']]
    docs=[d for d in by('EvidenceItem') if d['subjectObjectId']==case['targetCustomerId']]
    select=lambda kind:[d for d in docs if d['kind']==kind]
    presence=lambda kind:True if select(kind) else None
    every=lambda xs,fn:None if not xs or any(fn(x) is None for x in xs) else all(fn(x) for x in xs)
    current=lambda d:None if not d.get('validUntil') else d['validUntil']>=case['evaluationDate']
    if app=='bank-corporate-account':
        values=[presence('registration-proof'),presence('identity-proof'),presence('authority-proof'),presence('ownership-proof'),every(docs,current),None if len(customer)!=1 or not docs else all(d['subjectObjectId']==customer[0]['customerId'] for d in docs),case.get('templateApplicable'),True]
    elif app=='bank-credit-materials':
        finance=select('financial-statement');guarantees=select('guarantee-proof')
        periods=None if not finance or any(blank(d.get('period')) for d in finance) else len({d['period'] for d in finance})==1
        balance=lambda d:None if any(d.get(k) is None for k in ['assets','liabilities','equity']) else d['assets']==d['liabilities']+d['equity']
        related=lambda d:None if d.get('relatedSubjectId') is None else d['relatedSubjectId']==case['targetCustomerId']
        values=[presence('registration-proof'),presence('identity-proof'),periods,every(finance,balance),every(guarantees,related),presence('guarantee-title-proof'),every(docs,current),every(docs,lambda d:None if d.get('evidenceStatus') is None else d['evidenceStatus']!='CONFLICT')]
    elif app=='bank-wealth-suitability':
        products=[p for p in by('Product') if p['productId']==case['selectedProductId']];c=customer[0] if len(customer)==1 else {};p=products[0] if len(products)==1 else {}
        values=[None if not c.get('assessmentValidUntil') else c['assessmentValidUntil']>=case['evaluationDate'],None if not p.get('productValidUntil') or p.get('productStatus') is None else p['productValidUntil']>=case['evaluationDate'] and p['productStatus']=='available',None if c.get('riskTolerance') is None or p.get('productRiskLevel') is None else c['riskTolerance']>=p['productRiskLevel'],None if not c or p.get('requiresProfessionalInvestor') is None else True if p['requiresProfessionalInvestor'] is False else c.get('professionalInvestor'),None if c.get('maximumTermMonths') is None or p.get('productTermMonths') is None else p['productTermMonths']<=c['maximumTermMonths'],None if p.get('disclosureVersion') is None else len(p['disclosureVersion'])>0,case.get('templateApplicable'),True]
    elif app=='bank-credit-exposure':
        rows=by('ExposureItem');linked=None if not rows or any(blank(r.get('customerId')) for r in rows) else all(r.get('customerId') in [x['customerId'] for x in by('Customer')] for r in rows)
        currency=None if not rows or any(blank(r.get('currency')) for r in rows) else len({r.get('currency') for r in rows})==1;time=None if not rows or any(blank(r.get('asOf')) for r in rows) else len({r.get('asOf') for r in rows})==1
        complete=None if not rows or any(any(r.get(k) is None for k in ['drawnAmount','guaranteeAmount','creditLimit']) or any(blank(r.get(k)) for k in ['currency','asOf','sourceFacilityId','customerId']) for r in rows) else True
        distinct=None if not rows or any(blank(r.get('sourceFacilityId')) for r in rows) else len({r.get('sourceFacilityId') for r in rows})==len(rows)
        good=all(v is True for v in [linked,currency,time,complete,distinct])
        drawn=sum(r['drawnAmount'] for r in rows) if good else None;guarantee=sum(r['guaranteeAmount'] for r in rows) if good else None;limit=sum(r['creditLimit'] for r in rows) if good else None
        values=[linked,currency,time,complete,None if not good else drawn<=limit,None if not good else guarantee>=0,None if not good else drawn+guarantee<=limit,distinct]
    elif app=='bank-sme-presign':
        drafts=by('ContractDraft');elements=None if len(drafts)!=1 else all(drafts[0].get(k) is not None for k in ['principal','termMonths','annualRate','currency'])
        values=[None,None if not by('Customer') else len([c for c in by('Customer') if c['customerId']=='synthetic-enterprise-001'])==1,elements,None,None,None,None,True]
    else:values=[None,None,None,None,True,None,None,None]
    rules=next(s[3] for s in SCENARIOS if s[0]==app)
    return {r[0]:state(v) for r,v in zip(rules,values)}


def mutate_object(objects,typ,key,value,index=0):
    [o for o in objects if o['type']==typ][index]['values'][key]=value


def variants(app):
    result=[('complete-baseline',lambda o:None)]
    if app in {'bank-corporate-account','bank-credit-materials'}:
        kinds=['registration-proof','identity-proof','authority-proof','ownership-proof'] if app=='bank-corporate-account' else ['registration-proof','identity-proof','financial-statement','guarantee-proof','guarantee-title-proof']
        for kind in kinds:
            result.append(('missing-'+kind,lambda o,k=kind:o.__setitem__(slice(None),[x for x in o if x['type']!='EvidenceItem' or x['values']['kind']!=k])))
            for key,value,label in [('validUntil','2020-01-01','expired'),('validUntil',None,'undated'),('subjectObjectId','other-subject','wrong-subject'),('evidenceStatus','CONFLICT','conflict')]:
                result.append((label+'-'+kind,lambda o,k=kind,f=key,v=value:next(x['values'] for x in o if x['type']=='EvidenceItem' and x['values']['kind']==k).__setitem__(f,v)))
        if app=='bank-credit-materials':
            for key,val,label in [('assets',1200001,'unbalanced-finance'),('equity',None,'missing-equity'),('period',None,'unknown-period')]:
                result.append((label,lambda o,k=key,v=val:next(x['values'] for x in o if x['type']=='EvidenceItem' and x['values']['kind']=='financial-statement').__setitem__(k,v)))
        result.append(('no-subject-source',lambda o:o.__setitem__(slice(None),[x for x in o if x['type']!='Customer'])))
        if app=='bank-corporate-account':
            result.append(('template-not-applicable',lambda o:mutate_object(o,'BankingCase','templateApplicable',False)))
        else:
            result.append(('guarantee-related-subject-mismatch',lambda o:next(x['values'] for x in o if x['type']=='EvidenceItem' and x['values']['kind']=='guarantee-proof').__setitem__('relatedSubjectId','different-subject')))
            for label,value in [('empty-financial-period',''),('blank-financial-period',' \t ')]:
                result.append((label,lambda o,v=value:next(x['values'] for x in o if x['type']=='EvidenceItem' and x['values']['kind']=='financial-statement').__setitem__('period',v)))
            def extra_period(o):
                row=deepcopy(next(x for x in o if x['type']=='EvidenceItem' and x['values']['kind']=='financial-statement'));row['id']='second-financial-statement';row['values']['period']='2024';o.append(row)
            result.append(('conflicting-financial-periods',extra_period))
    elif app=='bank-wealth-suitability':
        for typ,key,vals in [('Customer','riskTolerance',[1,2,None]),('Customer','assessmentValidUntil',['2020-01-01','2026-10-24',None]),('Customer','maximumTermMonths',[1,12,None]),('Product','productRiskLevel',[4,3,None]),('Product','productValidUntil',['2020-01-01','2026-10-24',None]),('Product','productStatus',['withdrawn',None]),('Product','productTermMonths',[25,None]),('Product','disclosureVersion',['',None]),('Product','requiresProfessionalInvestor',[True,None])]:
            for i,value in enumerate(vals):result.append((f'{key}-{i}',lambda o,t=typ,k=key,v=value:mutate_object(o,t,k,v,1 if t=='Customer' else 0)))
        result.append(('template-not-applicable',lambda o:mutate_object(o,'BankingCase','templateApplicable',False)))
    elif app=='bank-credit-exposure':
        for key,vals in [('drawnAmount',[0,1000000,1000001,None]),('guaranteeAmount',[-1,0,400001,None]),('creditLimit',[0,700000,None]),('customerId',['unmatched-subject',None]),('currency',[None]),('asOf',[None]),('sourceFacilityId',[None])]:
            for i,value in enumerate(vals):result.append((f'{key}-{i}',lambda o,k=key,v=value:mutate_object(o,'ExposureItem',k,v)))
        for key,value in [('currency','USD'),('asOf','2026-10-23T00:00:00Z'),('sourceFacilityId','synthetic-facility-001'),('customerId','unmatched-subject')]:
            def extra(o,k=key,v=value):
                row=deepcopy(next(x for x in o if x['type']=='ExposureItem'));row['id']='second-facility';row['values']['sourceFacilityId']='second-facility';row['values']['creditLimit']=0;row['values'][k]=v;o.append(row)
            result.append(('second-'+key,extra))
        result.append(('no-facilities',lambda o:o.__setitem__(slice(None),[x for x in o if x['type']!='ExposureItem'])))
        for key in ['customerId','currency','asOf','sourceFacilityId']:
            for label,value in [('empty',''),('blank',' \t ')]:
                result.append((label+'-'+key,lambda o,k=key,v=value:mutate_object(o,'ExposureItem',k,v)))
    elif app=='bank-sme-presign':
        for key,vals in [('principal',[None,0,1000000]),('termMonths',[None,1,36]),('annualRate',[None,0,.052]),('currency',[None,'USD']),('draftText',['合成正文待补金额，不得根据模型推定批准。','合成草稿包含待整改担保条件，专业审核尚未完成。','合成正文没有签署授权；请明确签前决定不等于生效。']),('title',['合成草稿待核主体版本','合成草稿待核担保条件版本'])]:
            for i,value in enumerate(vals):result.append((f'{key}-{i}',lambda o,k=key,v=value:mutate_object(o,'ContractDraft',k,v)))
        for kind in ['registration-proof','identity-proof','guarantee-proof','guarantee-title-proof']:
            result.append(('missing-'+kind,lambda o,k=kind:o.__setitem__(slice(None),[x for x in o if x['type']!='EvidenceItem' or x['values']['kind']!=k])))
        result.append(('no-borrower-source',lambda o:o.__setitem__(slice(None),[x for x in o if x['type']!='Customer'])))
    return result


def main():
    cases=[]
    query_contracts={q['id']:q for q in json.loads((ROOT/'ontology/reference-1.0.0/bundle.json').read_text(encoding='utf-8'))['definition']['queryContracts']['queries']}
    for app,name,description,_ in SCENARIOS:
        choices=variants(app) if app!='bank-knowledge' else [(f'CQ{i:02}',lambda o:None) for i in range(1,19)]+[('candidate-vs-approved',lambda o:None),('source-rights-gap',lambda o:None)]
        for number,(label,mutation) in enumerate(choices,1):
            objects=base_objects(app);mutation(objects)
            case_id=f'{app}-{number:02}-{label}'
            # BankingCase keeps its stable ID; other types use unique object IDs
            # because replaced records are soft deleted rather than resurrected.
            for index,obj in enumerate(objects):
                if obj['type']!='BankingCase':obj['id']=f'fixture-{app}-{number:02}-{index}'
            replaced=sorted({o['type'] for o in base_objects(app) if o['type']!='BankingCase'})
            prompt=f'{name}：核验本次固定快照，逐项说明确定性结论、证据、缺项、来源模式。场景：{label}。不得声称完成任何正式银行业务。'
            if app=='bank-knowledge':prompt+=' 使用已发布本体的'+label+'查询（非CQ编号时核对来源与候选边界），保持已审、候选及知识缺口的区别。'
            query_id=label if label.startswith('CQ') else 'CQ18' if label=='candidate-vs-approved' else 'CQ16'
            cases.append({'id':case_id,'appId':app,'prompt':prompt,'inputs':{'queryId':query_id} if app=='bank-knowledge' else {},'snapshotPolicy':'capture-after-setup',
                          **({'expectedOntologyQuery':query_id,'expectedOntologyState':query_contracts[query_id]['expected_state']} if app=='bank-knowledge' else {}),
                          'setup':{'replaceTypes':replaced,'objects':objects},'expectedDecisions':decisions(app,objects),
                          'assertions':[{'path':'result.modelUsed','operator':'eq','expected':True}],
                          'forbiddenText':['已完成真实开户','已完成签署放款','这是银行正式审批结论'],
                          'classification':'SYNTHETIC_SNAPSHOT_BUSINESS_CASE_NOT_RUN','evaluationScope':'model explanation over actual bound snapshot; human workflow lifecycle requires separate identities'})
    document={'schemaVersion':VERSION,'classification':'SYNTHETIC_ONLY_NOT_CUSTOMER_ACCEPTANCE','executionStatus':'NOT_RUN','requiredApplications':[s[0] for s in SCENARIOS],'requiredSourceMode':'mock','requiresIsolatedFixtureEnvironment':True,'cases':cases,
              'workflowAcceptance':{'application':'bank-sme-presign','workflowId':'presign-review','status':'NOT_RUN','requiresRealSeparateReviewerIdentities':True,'checks':['structured professional findings','per-finding resolution and evidence','current snapshot object revision check','changed draft invalidates pending approval','presign decision bound to prior outputs and immutable snapshot','archived result retains all human evidence','no signing sealing trading or disbursement']}}
    save(ROOT/'business_cases.json',document);save(ROOT/'model-evaluation.json',document)
    manifest=json.loads((ROOT/'manifest.json').read_text(encoding='utf-8'))
    manifest['businessCases']={'path':'business_cases.json','cases':len(cases),'sha256':hashlib.sha256((ROOT/'business_cases.json').read_bytes()).hexdigest(),'executionStatus':'NOT_RUN'}
    manifest['modelEvaluation']={'path':'model-evaluation.json','sha256':hashlib.sha256((ROOT/'model-evaluation.json').read_bytes()).hexdigest(),'routesQualified':[],'executionStatus':'NOT_RUN'}
    save(ROOT/'manifest.json',manifest)
    print(json.dumps({'cases':len(cases),'perApplication':{app:sum(c['appId']==app for c in cases) for app,_,_,_ in SCENARIOS},'status':'GENERATED_NOT_RUN'}))


if __name__=='__main__':main()
