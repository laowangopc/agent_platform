"""Checkpointed real Core/Semantic checks on explicitly synthetic, separate file-ABox assets."""
from pathlib import Path
import argparse,hashlib,json
from verify_reasoning_delivery import Client

BASE='urn:abox:acceptance:'
PACKAGE='file-abox-acceptance'
SCHEMA='''@prefix :<urn:abox:acceptance:>. @prefix owl:<http://www.w3.org/2002/07/owl#>. @prefix rdfs:<http://www.w3.org/2000/01/rdf-schema#>.
:Party a owl:Class;rdfs:label "客户". :Company a owl:Class;rdfs:subClassOf :Party;rdfs:label "企业客户". :Device a owl:Class;owl:disjointWith :Party.
:related a owl:ObjectProperty,owl:TransitiveProperty;rdfs:label "关联". :amount a owl:DatatypeProperty;rdfs:label "金额". :name a owl:DatatypeProperty;rdfs:label "名称".
'''
FACTS='''<urn:abox:acceptance:alice> a <urn:abox:acceptance:Company>; <urn:abox:acceptance:related> <urn:abox:acceptance:bob>; <urn:abox:acceptance:amount> 12.50; <urn:abox:acceptance:name> "合成企业甲".
<urn:abox:acceptance:bob> <urn:abox:acceptance:related> <urn:abox:acceptance:carol>.
'''
SHAPES='@prefix sh:<http://www.w3.org/ns/shacl#>. <urn:abox:acceptance:Shape> a sh:NodeShape;sh:targetClass <urn:abox:acceptance:Party>;sh:property [sh:path <urn:abox:acceptance:amount>;sh:minCount 1].'
def canonical(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def locked(path,text,**extra):return {'path':path,'content':text,'sha256':hashlib.sha256(text.encode()).hexdigest(),**extra}
def fixtures():
    graph=BASE+'selected';trig='<'+graph+'> {'+FACTS+'}\n<'+BASE+'research> {<'+BASE+'alice> a <'+BASE+'Device>.}'
    context={'id':'@id','type':'@type','Company':BASE+'Company','name':BASE+'name','amount':{'@id':BASE+'amount','@type':'http://www.w3.org/2001/XMLSchema#decimal'}}
    doc={'@id':graph,'@graph':[{'id':BASE+'json-client','type':'Company','name':'合成客户乙','amount':'123456789012345678.123456789'}]}
    local={'id':'abox-context','version':'1.0.0','context':context,'digest':hashlib.sha256(canonical(context).encode()).hexdigest()}
    return [('file-abox-trig',{'asOf':'2026-11-10','source':{'classification':'TEST_ONLY_SYNTHETIC','businessReview':'NOT_BUSINESS_ACCEPTANCE'},'files':[locked('schema/core.ttl',SCHEMA),locked('shapes/required.ttl',SHAPES),locked('abox/facts.trig',trig)],'projection':{'abox':{'version':'1','graphs':[graph]}}}),('file-abox-jsonld',{'asOf':'2026-11-10','source':{'classification':'TEST_ONLY_SYNTHETIC','businessReview':'NOT_BUSINESS_ACCEPTANCE'},'files':[locked('schema/core.ttl',SCHEMA),locked('abox/facts.jsonld',canonical(doc),contextId='abox-context')],'jsonLdContexts':[local],'projection':{'abox':{'version':'1','graphs':[graph]}}})]

def main():
    p=argparse.ArgumentParser();p.add_argument('--config');p.add_argument('--live',action='store_true');p.add_argument('--phase',choices=['prepare','review','verify'],required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True);c=Client(a.config,a.live);checks=[]
    def save(name,value):(a.output/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');return value
    def checkpoint(name,fn):
        f=a.output/name
        return json.loads(f.read_text(encoding='utf-8')) if f.exists() else save(name,fn())
    def check(name,value):
        checks.append({'case':name,'passed':bool(value)})
        if not value:raise AssertionError(name)
    if a.phase=='prepare':
        me=c.request('/me');save('identity-author.json',{k:me[k] for k in ['subject','externalSubject','tenantId','roles']})
        for ident,definition in fixtures():
            path='/ontology-bundles/'+ident+'/versions/1.0.0';records=c.request('/ontology-bundles');exists=next((x for x in records if x['id']==ident),None)
            record=c.request(path) if exists else checkpoint(ident+'-create.json',lambda:c.request('/ontology-bundles',{'id':ident,'name':'TEST_ONLY 文件实例 '+('TriG' if ident.endswith('trig') else 'JSON-LD'),'version':'1.0.0','definition':definition}))
            if not record.get('validation'):record=checkpoint(ident+'-validation.json',lambda:c.request(path+'/validate',{'expectedRevision':record['revision']}))
            check(ident+' actual semantic compile passes',record['validation']['valid'] is True and record['validation']['controlGate']['gateDecision']=='eligible');check(ident+' selected facts and original hashes retained',record['validation']['aboxProjection']['factCount']>0 and len(record['validation']['aboxProjection']['sources'])==1)
            if record['status']=='DRAFT':record=checkpoint(ident+'-submit.json',lambda:c.request(path+'/submit',{'expectedRevision':record['revision']}))
            save(ident+'-current.json',record)
        save('PREPARE.json',{'status':'PASS','checks':checks,'classification':'REAL_HTTP_REAL_COMPILER_TEST_ONLY'});print(json.dumps({'status':'PREPARED','checks':len(checks)}));return
    if a.phase=='review':
        assert not a.live,'This phase uses an isolated independent developer identity, never impersonates a production reviewer'
        me=c.request('/me');author=json.loads((a.output/'identity-author.json').read_text());check('independent test reviewer is a different subject',me['subject']!=author['subject']);save('identity-reviewer.json',{k:me[k] for k in ['subject','externalSubject','tenantId','roles']})
        for ident,_ in fixtures():
            path='/ontology-bundles/'+ident+'/versions/1.0.0';record=c.request(path)
            if record['status']=='REVIEW':record=checkpoint(ident+'-review.json',lambda:c.request(path+'/review',{'expectedRevision':record['revision'],'decision':'approve','note':'TEST_ONLY isolated technical review of fixed synthetic instances; no business approval'}))
            check(ident+' actual lifecycle released',record['status']=='RELEASED' and record['review']['subject']==me.get('externalSubject',me['subject']))
        save('REVIEW.json',{'status':'PASS','checks':checks,'classification':'REAL_API_DIFFERENT_ISOLATED_DEV_SUBJECTS_NOT_HUMAN_REVIEW'});print(json.dumps({'status':'REVIEWED','checks':len(checks)}));return
    records=[]
    for ident,_ in fixtures():
        r=c.request('/ontology-bundles/'+ident+'/versions/1.0.0');check(ident+' fixed available release',r['status']=='RELEASED');records.append(r)
    pkg={'id':PACKAGE,'version':'1.0.0','name':'TEST_ONLY 文件实例推理验收','classification':'TEST_ONLY_SYNTHETIC','ontology':{'turtle':'','shapes':''},'ontologyReferences':[{'bundleId':r['id'],'version':r['version'],'digest':r['digest']} for r in records],'objectTypes':[{'id':'Company','name':'临时合成客户','classIri':BASE+'Company','fields':[{'name':'amount','type':'number','propertyIri':BASE+'amount'},{'name':'name','type':'string','propertyIri':BASE+'name'}]}],'seedObjects':[],'rules':[],'skills':[],'agents':[],'actions':[],'workflows':[],'tests':[]}
    packages=c.request('/packages');existing=next((x for x in packages if x['id']==PACKAGE and x['version']=='1.0.0'),None)
    if existing is None:existing=checkpoint('package-create.json',lambda:c.request('/packages',pkg))
    if existing['status']!='PUBLISHED':checkpoint('package-publish.json',lambda:c.request('/packages/'+PACKAGE+'/versions/1.0.0/publish',{}))
    snapshot=checkpoint('snapshot.json',lambda:c.request('/snapshots',{'packageId':PACKAGE,'version':'1.0.0'}));check('zero database objects can coexist with selected file instances',snapshot['status']=='READY' and snapshot['objectCount']==0 and len(snapshot['aboxManifest'])==2)
    vocabulary=c.request('/semantic/reasoning/vocabulary?snapshotId='+snapshot['id']);save('vocabulary.json',vocabulary);check('file instance appears in actual vocabulary',any(x['iri']==BASE+'alice' for x in vocabulary['individuals']))
    tests=[('classification',{'kind':'type','subject':BASE+'alice','object':BASE+'Party'}),('transitive',{'kind':'objectProperty','subject':BASE+'alice','predicate':BASE+'related','object':BASE+'carol'}),('decimal',{'kind':'dataProperty','subject':BASE+'alice','predicate':BASE+'amount','literal':{'value':'12.50','datatype':'http://www.w3.org/2001/XMLSchema#decimal'}}),('jsonld',{'kind':'type','subject':BASE+'json-client','object':BASE+'Party'}),('jsonld-precision',{'kind':'dataProperty','subject':BASE+'json-client','predicate':BASE+'amount','literal':{'value':'123456789012345678.123456789','datatype':'http://www.w3.org/2001/XMLSchema#decimal'}})]
    runs=[]
    for name,query in tests:
        request={'questionType':'entails',**query,'snapshotId':snapshot['id'],'clientRequestId':('live' if a.live else 'candidate')+'-abox-'+name+'-20261110'};record=checkpoint('run-'+name+'.json',lambda:c.request('/semantic/reasoning',request));result=record['result'];check(name+' real reasoner truth',record['status']=='COMPLETED' and result['truth']=='TRUE' and result['inputQuality']=='VERIFIED');explanation=result['explanation'];check(name+' actual original-source mapping',explanation['status']=='AVAILABLE' and explanation['sourceCoverage']=='PINNED_DOCUMENTS');sources=[s for g in explanation['justifications'] for axiom in g['axioms'] for s in axiom['sources']];check(name+' file hash retained in explanation',any(s.get('originalSha256') and s.get('graphIris') for s in sources));artifact=record['artifact'];raw=c.download(artifact['downloadPath']);check(name+' original evidence digest',hashlib.sha256(raw).hexdigest()==artifact['sha256'] and len(raw)==artifact['bytes']);(a.output/('evidence-'+name+'.json')).write_bytes(raw);check(name+' original run reused',c.request('/semantic/reasoning',request)['artifact']==artifact);runs.append({'case':name,'runId':record['runId'],'truth':result['truth'],'artifact':artifact})
    objects=c.request('/objects/Company?packageId='+PACKAGE+'&version=1.0.0')
    if not any(x['id']=='missing-amount' for x in objects):checkpoint('invalid-object.json',lambda:c.request('/objects/Company?packageId='+PACKAGE+'&version=1.0.0',{'id':'missing-amount','values':{'name':'合成缺资料客户'}}))
    invalid=checkpoint('invalid-snapshot.json',lambda:c.request('/snapshots',{'packageId':PACKAGE,'version':'1.0.0'}));check('file and database facts jointly receive constraint checks',invalid['status']=='INVALID');request={'questionType':'entails','kind':'type','subject':BASE+'alice','object':BASE+'Party','snapshotId':invalid['id'],'clientRequestId':('live' if a.live else 'candidate')+'-abox-invalid-20261110'};diagnostic=checkpoint('run-invalid.json',lambda:c.request('/semantic/reasoning',request));check('invalid quality retains truthful diagnostic only result',diagnostic['result']['truth']=='TRUE' and diagnostic['result']['diagnosticOnly'] is True and diagnostic['result']['businessUseEligible'] is False)
    save('ACCEPTANCE.json',{'status':'PASS','classification':'REAL_CORE_SEMANTIC_AND_DOWNLOAD_TEST_ONLY_SYNTHETIC','environment':'LIVE' if a.live else 'ISOLATED','packageId':PACKAGE,'snapshotId':snapshot['id'],'invalidSnapshotId':invalid['id'],'runs':runs,'checks':checks,'realModelCalls':0,'formalBusinessAcceptance':False});print(json.dumps({'status':'PASS','checks':len(checks),'runs':[r['runId'] for r in runs]}))

if __name__=='__main__':main()
