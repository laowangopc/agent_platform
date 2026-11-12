"""Checkpointed actual HTTP/reasoner verification using an isolated TEST_ONLY package."""
from pathlib import Path
import argparse,hashlib,json,urllib.error
from verify_reasoning_delivery import Client

PACKAGE='semantic-controls-acceptance'
BASE='urn:uap:'+PACKAGE+':'
PREFIX='@prefix :<'+BASE+'>. @prefix owl:<http://www.w3.org/2002/07/owl#>. @prefix rdfs:<http://www.w3.org/2000/01/rdf-schema#>. '
MODEL=PREFIX+':Loan a owl:Class. :Estate a owl:Class. :Factory a owl:Class;rdfs:subClassOf :Estate. :collateral a owl:ObjectProperty. :status a owl:DatatypeProperty. :Secured a owl:Class;owl:equivalentClass [a owl:Class;owl:intersectionOf (:Loan [a owl:Restriction;owl:onProperty :collateral;owl:someValuesFrom :Estate])]. '
FACTS=':L a owl:NamedIndividual,:Loan;:collateral :P. :P a owl:NamedIndividual,:Factory. '
SHAPES='@prefix :<'+BASE+'>. @prefix sh:<http://www.w3.org/ns/shacl#>. :Registration a sh:NodeShape;sh:targetClass :Secured;sh:property [sh:path :status;sh:minCount 1].'
def locked(path,text):return {'path':path,'content':text,'sha256':hashlib.sha256(text.encode()).hexdigest()}
def main():
    p=argparse.ArgumentParser();p.add_argument('--live',action='store_true');p.add_argument('--config');p.add_argument('--empty-boundary',action='store_true');p.add_argument('--output',type=Path,required=True);args=p.parse_args();args.output.mkdir(parents=True,exist_ok=True);client=Client(args.config,args.live);checks=[]
    def save(name,value):(args.output/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');return value
    def checkpoint(name,fn):
        file=args.output/name
        return json.loads(file.read_text(encoding='utf-8')) if file.exists() else save(name,fn())
    def check(name,value):
        checks.append({'case':name,'passed':bool(value)})
        if not value:raise AssertionError(name)
    def refused(name,path,body,status):
        try:client.request(path,body)
        except RuntimeError as error:check(name,('HTTP '+str(status)) in str(error));return save(name+'.json',{'expectedStatus':status,'error':str(error)})
        raise AssertionError(name+' unexpectedly allowed')
    def bundle(name,definition):
        identifier='qc-'+name;path='/ontology-bundles/'+identifier+'/versions/1.0.0';existing=client.request('/ontology-bundles');found=next((r for r in existing if r['id']==identifier),None)
        value=client.request(path) if found else checkpoint(name+'-create.json',lambda:client.request('/ontology-bundles',{'id':identifier,'name':'TEST_ONLY '+name,'version':'1.0.0','definition':definition}))
        if not value.get('validation'):value=checkpoint(name+'-validation.json',lambda:client.request(path+'/validate',{'expectedRevision':value['revision']}))
        save(name+'-actual.json',value);return value,path
    if args.empty_boundary:
        for name,expect,valid in [('empty-columns-v2',{'required_columns':['x']},False),('explicit-empty-v2',{'comparison':'exact_set','expectedBindings':[]},True),('explicit-zero-v2',{'required_columns':['x'],'min_rows':0},True)]:
            value,path=bundle(name,{'asOf':'2026-11-10','files':[locked('schema/core.ttl',PREFIX+':A a owl:Class.'),locked('queries/cq/check.rq','SELECT ?x WHERE {VALUES ?x {}}')],'queries':[{'id':'CQ-1','file':'check.rq',**expect}]});v=value['validation'];check(name,v['valid']==valid and v['declaredQueryCount']==v['executedQueryCount']==1)
            if not valid:refused('unexpected-empty-submit-blocked',path+'/submit',{'expectedRevision':value['revision']},409)
        evidence={'status':'PASS','environment':'LIVE' if args.live else 'ISOLATED','classification':'REAL_HTTP_REAL_COMPILER_TEST_ONLY','checks':checks,'realModelCalls':0,'formalBusinessAcceptance':False};save('EMPTY-BOUNDARY-ACCEPTANCE.json',evidence);print(json.dumps({'status':'PASS','checks':len(checks)}));return
    definition={'asOf':'2026-11-10','files':[locked('schema/core.ttl',MODEL+FACTS),locked('shapes/quality.ttl',SHAPES)],'source':{'classification':'TEST_ONLY_SYNTHETIC'}}
    missing,path=bundle('derived-target',definition);quality=missing['validation']['shacl'];check('derived target selected and rejected',not missing['validation']['valid'] and quality['targetCoverage'][0]['actualFocusNodes']==[BASE+'L']);check('aggregate gate blocks missing source value',missing['validation']['controlGate']['gateDecision']=='blocked');refused('invalid-bundle-submit',path+'/submit',{'expectedRevision':missing['revision']},409)
    explicit,_=bundle('asserted-target',{**definition,'validationPlan':{'version':'1','defaultView':'asserted','shapes':[{'shapeIri':BASE+'Registration','expectedFocusNodes':[BASE+'L']}]}});check('asserted view target gap not hidden',explicit['validation']['shacl']['targetCoverage'][0]['coverageStatus']=='TARGET_COVERAGE_GAP')
    for name,query,expect,valid in [('alias-query','SELECT ?x WHERE {VALUES ?x {<'+BASE+'A>}}',{'comparison':'exact_set','expectedBindings':[{'x':{'termType':'iri','value':BASE+'A'}}]},True),('iri-prefix','SELECT ?x WHERE {VALUES ?x {<'+BASE+'AB>}}',{'required_values':[BASE+'A']},False),('extra-row','SELECT ?x WHERE {VALUES ?x {<'+BASE+'A> <'+BASE+'B>}}',{'comparison':'exact_set','expectedBindings':[{'x':{'termType':'iri','value':BASE+'A'}}]},False)]:
        value,_=bundle(name,{'asOf':'2026-11-10','files':[locked('schema/core.ttl',PREFIX+':A a owl:Class.'),locked('queries/cq/check.rq',query)],'queries':[{'id':'CQ-1','file':'check.rq',**expect}]});v=value['validation'];check(name+' actual CQ checked',v['declaredQueryCount']==v['executedQueryCount']==1 and v['valid']==valid)
    empty,emptyPath=bundle('empty-scope',{**definition,'files':[locked('schema/core.ttl',MODEL),locked('shapes/quality.ttl',SHAPES)],'validationPlan':{'version':'1','shapes':[{'shapeIri':BASE+'Registration','allowEmpty':True,'scopeReason':'TEST_ONLY no secured objects in the declared technical candidate'}]}});check('empty scope waits for independent approval',empty['validation']['valid'] is True and empty['validation']['controlGate']['gateDecision']=='blocked')
    if empty['status']=='DRAFT':empty=checkpoint('empty-scope-submitted.json',lambda:client.request(emptyPath+'/submit',{'expectedRevision':empty['revision']}))
    refused('owner-cannot-confirm-own-scope',emptyPath+'/review',{'expectedRevision':empty['revision'],'decision':'approve'},403)
    pkg={'id':PACKAGE,'version':'1.0.0','name':'TEST_ONLY 语义质量控制验收','classification':'TEST_ONLY_SYNTHETIC','ontology':{'turtle':MODEL,'shapes':SHAPES},'objectTypes':[{'id':'Loan','name':'合成贷款','fields':[{'name':'collateral','type':'string','refType':'Factory'},{'name':'status','type':'string'}]},{'id':'Factory','name':'合成厂房','fields':[]}],'seedObjects':[{'type':'Factory','id':'p','values':{}},{'type':'Loan','id':'good','values':{'collateral':'p','status':'received'}}],'rules':[],'skills':[],'agents':[],'actions':[],'workflows':[],'tests':[]}
    packages=client.request('/packages');current=next((r for r in packages if r['id']==PACKAGE and r['version']=='1.0.0'),None)
    if current is None:current=checkpoint('package-import.json',lambda:client.request('/packages',pkg))
    path='/packages/'+PACKAGE+'/versions/1.0.0'
    if current.get('status')!='PUBLISHED':checkpoint('package-publish.json',lambda:client.request(path+'/publish',{}))
    checkpoint('package-seed.json',lambda:client.request(path+'/seed',{}))
    good=checkpoint('snapshot-good.json',lambda:client.request('/snapshots',{'packageId':PACKAGE,'version':'1.0.0'}));check('good synthetic input ready',good['status']=='READY')
    objects=client.request('/objects/Loan?packageId='+PACKAGE+'&version=1.0.0')
    if not any(r['id']=='missing-status' for r in objects):checkpoint('invalid-test-object.json',lambda:client.request('/objects/Loan?packageId='+PACKAGE+'&version=1.0.0',{'id':'missing-status','values':{'collateral':'p'}}))
    bad=checkpoint('snapshot-invalid.json',lambda:client.request('/snapshots',{'packageId':PACKAGE,'version':'1.0.0'}));check('missing derived target data invalid',bad['status']=='INVALID');check('snapshot gate not eligible',bad['semantic']['validation']['controlGate']['gateDecision']=='blocked')
    request={'snapshotId':bad['id'],'clientRequestId':'qc-'+('live' if args.live else 'candidate')+'-invalid-20261110','questionType':'entails','kind':'type','subject':BASE+'Loan/missing-status','object':BASE+'Secured'}
    run=checkpoint('diagnostic-run.json',lambda:client.request('/semantic/reasoning',request));r=run['result'];check('true logic on invalid input stays diagnostic',run['status']=='COMPLETED' and r['truth']=='TRUE' and r['inputQuality']=='INVALID' and r['diagnosticOnly'] is True and r['businessUseEligible'] is False and r['businessAction'] is None)
    artifact=run['artifact'];raw=client.download(artifact['downloadPath']);check('real evidence downloaded and hash verified',hashlib.sha256(raw).hexdigest()==artifact['sha256'] and len(raw)==artifact['bytes']);(args.output/'diagnostic-evidence.json').write_bytes(raw);doc=json.loads(raw);check('diagnostic restriction sealed in original evidence',doc['binding']['diagnosticOnly'] is True and doc['result']['businessUseEligible'] is False)
    repeated=client.request('/semantic/reasoning',request);check('repeated request reuses original evidence',repeated['runId']==run['runId'] and repeated['artifact']==artifact)
    refused('invalid-snapshot-query-blocked','/semantic/query',{'snapshotId':bad['id'],'query':'ASK {?s ?p ?o}'},409)
    refused('invalid-snapshot-business-run-blocked','/runs',{'packageId':PACKAGE,'version':'1.0.0','snapshotId':bad['id'],'prompt':'TEST_ONLY no business action','agentId':'any'},409)
    ready=checkpoint('verified-run.json',lambda:client.request('/semantic/reasoning',{'snapshotId':good['id'],'clientRequestId':'qc-'+('live' if args.live else 'candidate')+'-ready-20261110','questionType':'consistency'}));check('good input preserved for controlled read',ready['result']['inputQuality']=='VERIFIED' and ready['result']['diagnosticOnly'] is False)
    evidence={'status':'PASS','classification':'REAL_HTTP_REAL_REASONER_TEST_ONLY_SYNTHETIC','environment':'LIVE' if args.live else 'ISOLATED_CANDIDATE','packageId':PACKAGE,'version':'1.0.0','snapshotId':bad['id'],'goodSnapshotId':good['id'],'runId':run['runId'],'artifact':artifact,'checks':checks,'realModelCalls':0,'formalBusinessAcceptance':False};save('ACCEPTANCE.json',evidence);print(json.dumps({'status':'PASS','checks':len(checks),'runId':run['runId']}))
if __name__=='__main__':main()
