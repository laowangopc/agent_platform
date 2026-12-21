"""Build additive 1.1 domain sources; immutable 1.0 assets are inputs only.

No installation, review, evaluation or traffic switch is performed here. All
external identifiers are read from pinned local source files, never guessed.
"""
from __future__ import annotations
from copy import deepcopy
import hashlib
import json
import sys
from pathlib import Path
import xml.etree.ElementTree as ET
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
OUT = ROOT / 'domains'
VERSION = '1.1.3'
BANK_ONTOLOGY_VERSION = '1.0.2'
RDF = 'http://www.w3.org/1999/02/22-rdf-syntax-ns#'
OWL = 'http://www.w3.org/2002/07/owl#'
FIBO = 'https://spec.edmcouncil.org/fibo/ontology/'
CB = 'urn:china-banking:core:'

def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8')

def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()

def load(path):
    return json.loads((ROOT / path).read_text(encoding='utf-8'))

def save(path, value):
    raw = (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    target = OUT / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)
    target.read_bytes().decode('utf-8', errors='strict')

def literal(value): return {'$literal': value}
def path(value): return {'$path': value}

def execution_assertions(foundation, application, skill_id, expected):
    selected=set(application['agents'][0]['skillIds'])
    skills=[s for s in foundation['skills']+application['skills'] if s['id'] in selected]
    nested={step.get('skillId') for s in skills for step in s.get('skillSpec',{}).get('steps',[]) if step['type']=='skill'}
    roots=[s['id'] for s in skills if s['id'] not in nested]
    index=roots.index(skill_id)
    checks=[{'path':f'result.skills.{index}.output.snapshotId','operator':'not_empty'},
            {'path':f'result.skills.{index}.output.sourceMode','operator':'equals','expected':'mock'},
            {'path':f'evidence.skillExecution.{index}.planDigest','operator':'not_empty'},
            {'path':'evidence.toolExecution.0.sourceProvenance.sourceDigest','operator':'not_empty'}]
    checks += [{'path':f'result.skills.{index}.output.decisions.{i}.status','operator':'equals','expected':expected[r['id']]} for i,r in enumerate(application['rules'])]
    return checks

def mock_expectations(applications, examples):
    from banking.mock.app import fixtures
    from banking.generate_business_cases import decisions
    raw=fixtures(); output={}
    sources={'bank-customers-mock':'customers','bank-documents-mock':'documents','bank-facilities-mock':'facilities','bank-products-mock':'products'}
    for app in applications:
        objects=deepcopy(app['seedObjects'])
        for mapping in app.get('mappings',[]):
            objects=[o for o in objects if o['type']!=mapping['objectType']]
            for row in raw[sources[mapping['connectionId']]]:
                objects.append({'type':mapping['objectType'],'id':row[mapping['idField']],
                    'values':{target:row[source] for target,source in mapping['fields'].items() if source in row}})
        output[app['id']]={'version':VERSION,'inputs':{},'expectedDecisions':decisions(app['id'],objects),
            'requiredSkillIds':['business-completeness'],'requiredStepIds':['fields','read','result','done']}
    for _,app in examples:
        output[app['id']]={'version':VERSION,'inputs':{},'expectedDecisions':{r['id']:'pass' for r in app['rules']},
            'requiredSkillIds':[app['skills'][0]['id']],'requiredStepIds':['fields','rules','result','done']}
    save('mock-expectations.json',{'schemaVersion':'1.0','classification':'SYNTHETIC_MOCK_SYNC_EXPECTATIONS',
        'expectationMethod':'Independent banking fixture oracle; declared complete cross-industry baseline. No runtime results are copied into expectations.',
        'applications':output})

def completeness_skill():
    """Same executable definition, without any industry names or URIs."""
    schema = {'type':'object','required':['record'],'properties':{'record':{'type':['object','null']}},'additionalProperties':False}
    return {'id':'validate-input-completeness','name':'通用输入完整性核验','version':VERSION,
            'instructions':'检查已绑定记录的字段是否缺失；信息不足不等于业务拒绝，不赋予任何业务批准。',
            'inputSchema':schema,'outputSchema':{'type':'object','required':['status'],'properties':{'status':{'enum':['complete','information_insufficient']}}},
            'toolIds':[],'dependencies':[],
            'skillSpec':{'schemaVersion':'1.0','entryStepId':'input', 'steps':[
                {'id':'input','type':'validate','schema':schema,'value':path('input'),'next':'check'},
                {'id':'check','type':'condition','inputs':{'record':path('input.record')},
                 'expression':'if record = null or count(get entries(record)) = 0 then null else if some item in get entries(record) satisfies item.value = null or item.value = "" then null else true',
                 'onTrue':'complete','onFalse':'missing','onUnknown':'missing'},
                {'id':'complete','type':'return','value':literal({'status':'complete'})},
                {'id':'missing','type':'return','value':literal({'status':'information_insufficient'})}]}}

def tool_skill(skill):
    result = deepcopy(skill)
    result['version'] = VERSION
    result['dependencies'] = []
    if 'metadata' in result:
        result['metadata']['sharedVersion'] = VERSION
    tools = result['toolIds']
    if len(tools) > 1:
        # Preserve the historical runtime wire shape. The unified compiler
        # turns this fixed tool list into the same checkpointed SkillPlan; an
        # explicit bind object cannot safely stand in for a dynamic array.
        result.pop('skillSpec', None)
        result['outputSchema'] = {'type':'object','required':['outputs'], 'properties':{'outputs':{
            'type':'array','minItems':len(tools),'maxItems':len(tools),
            'items':{'type':'object','required':['rows','sourceMode']}}}}
        result['outputSemanticBindings'] = [{'path':f'outputs.{i}.rows','required':True,'sourceRequired':True} for i in range(len(tools))]
        return result
    if len(tools) != 1:
        raise ValueError('Bank shared source Skill requires at least one fixed capability')
    result['instructions'] += ' 本版本使用固定查询参数读取当前授权快照的完整结果；过滤须通过已声明领域查询或字段映射配置，不隐式透传任意调用参数。'
    steps = [{'id':f'read{i}','name':'读取授权数据','type':'tool','toolId':tool,'inputs':{},
              'next':f'read{i+1}' if i+1 < len(tools) else 'result'} for i,tool in enumerate(tools)]
    value = path('steps.read0')
    steps.append({'id':'result','type':'return','value':value})
    result['skillSpec']={'schemaVersion':'1.0','entryStepId':'read0','steps':steps}
    if len(tools)==1 and tools[0].startswith('bank.'):
        binding={'path':'rows','required':True,'sourceRequired':True}
        if tools[0]=='bank.customer.read':binding['conceptIri']=CB+'Party'
        result['skillSpec']['outputSemanticBindings']=[binding]
    return result

def bound_input_schema(pkg, current=None):
    # Core bindInputs always injects these keys, including explicit null for
    # missing facts. Fail a malformed request before dereferencing local paths.
    schema=deepcopy((current or {}).get('inputSchema',{'type':'object'}))
    schema['type']='object'
    schema['required']=[b['name'] for b in pkg['inputBindings'] if b['name']!='skills']
    schema.setdefault('properties',{}).update({name:schema.get('properties',{}).get(name,{}) for name in schema['required']})
    return schema

def blank(identifier,name):
    return {'id':identifier,'version':VERSION,'name':name,'protocolVersion':'2.0','packageKind':'industry',
            'ontology':{'turtle':'','shapes':''},'objectTypes':[],'seedObjects':[],'rules':[],'skills':[],
            'agents':[],'actions':[],'workflows':[],'pages':[],'tests':[],'mappings':[], 'inputBindings':[],
            'dependencies':[],'capabilityBindings':[],
            'report':{'title':name,'template':'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><body><h1>{{ title }}</h1><p>{{ result.summary }}</p></body></html>'}}

def standard_sources():
    manifest = load('domains/standards/manifest.json')
    standards = [{'id':key,'version':value['version'],'sourceUrl':'https://github.com/'+value['repository']+'/tree/'+value['commit'],
                  'license':'Apache-2.0' if key=='bian' else 'MIT',
                  'digest':digest([f for f in manifest['files'] if f['path'].startswith(key+'/')])} for key,value in manifest['pins'].items()]
    bian = {}
    terms = {}
    for item in manifest['files']:
        file = OUT/'standards'/item['path']
        if item['path'].endswith('.yaml'):
            doc = yaml.safe_load(file.read_text(encoding='utf-8'))
            bian[file.stem] = {'document':doc,'source':item}
        if item['path'].endswith('.rdf'):
            for node in ET.fromstring(file.read_bytes()):
                iri=node.attrib.get('{'+RDF+'}about')
                if iri and node.tag in {'{'+OWL+'}Class','{'+OWL+'}ObjectProperty','{'+OWL+'}DatatypeProperty'}:
                    terms.setdefault(iri,{'source':item,'kind':node.tag.rsplit('}',1)[1]})
    return manifest,standards,bian,terms

def external_operation(bian,domain,verb='Retrieve'):
    source = bian.get(domain)
    if not source: return None
    for endpoint, methods in source['document'].get('paths',{}).items():
        if endpoint == f'/{domain}/{{{domain.lower()}id}}/{verb}':
            for method,operation in methods.items():
                if isinstance(operation,dict) and operation.get('operationId'):
                    return {'standardId':'bian','version':'14.0.0','serviceDomain':domain,
                            'path':endpoint,'method':method.upper(),'operationId':operation['operationId'],
                            'relation':'related','reviewStatus':'approved','source':source['source']}
    return None

def bank_assets(standards,bian,terms):
    from banking.generate_business_cases import decisions as expected_decisions
    originals=[load(p.relative_to(ROOT).as_posix()) for p in sorted((ROOT/'banking/packages').glob('*.json'))]
    foundation=blank('banking-foundation','银行公共基础包')
    foundation['skills']=[completeness_skill()]+[tool_skill(s) for s in originals[0]['skills'] if s['id'] in {
        'trace-source-evidence','assess-configured-rules','prepare-remediation','read-material-source',
        'read-customer-network','read-account-activity','read-credit-security','read-kyc-timeline'}]
    foundation['capabilityBindings']=deepcopy(originals[0]['capabilityBindings'])
    foundation['ontologyReferences']=deepcopy(originals[0]['ontologyReferences'])
    # Same bank ontology files as the legacy packages, in the version business users may read (banking/install.py).
    foundation['ontologyReferences'][0]['version']=BANK_ONTOLOGY_VERSION
    foundation['ontologyReferences'].append({'bundleId':'banking-standard-alignment','version':VERSION,'digest':'0'*64})
    profile={'id':'banking-service-domains','version':VERSION,'name':'银行服务域与业务操作','definition':{'standards':standards,'serviceDomains':[],'operations':[]}}
    domains={'party-reference':('主体资料','PartyReferenceDataDirectory'),'customer-due-diligence':('客户尽职调查',None),
             'document-directory':('材料目录','DocumentDirectory'),'credit-facility':('授信与敞口','CreditFacility'),
             'collateral':('担保物管理','CollateralAssetAdministration'),'agreement':('协议与合同','CustomerAgreement'),
             'account-activity':('账户与交易查询',None),'suitability':('适当性辅助','CustomerProductAndServiceEligibility'),
             'evidence-decision':('证据与决策',None)}
    for key,(name,external) in domains.items():
        profile['definition']['serviceDomains'].append({'id':key,'name':name,'ownerTeam':'银行实施团队'})
    assignment={'bank.customer.read':'party-reference','bank.customer.update':'party-reference','bank.documents.read':'document-directory',
                'bank.facilities.read':'credit-facility','bank.collaterals.read':'collateral','bank.accounts.read':'account-activity',
                'bank.transactions.read':'account-activity','bank.relationships.read':'party-reference','bank.kyc_reviews.read':'customer-due-diligence',
                'bank.business_events.read':'customer-due-diligence','decision.results':'evidence-decision','decision.issues':'evidence-decision',
                'ontology.query':'evidence-decision','document.draft':'agreement'}
    gaps=[]
    for capability,domain in assignment.items():
        write=capability.endswith('.update')
        mapping=external_operation(bian,domains[domain][1], 'Update' if write else 'Retrieve')
        if not mapping:gaps.append({'capabilityId':capability,'reason':'保留本地操作；锁定子集中无经核实的一对一标准操作','status':'LOCAL_CONTRACT'})
        profile['definition']['operations'].append({'id':capability.replace('.','-'),'name':capability,'serviceDomainId':domain,
            'capabilityId':capability,'effect':'write' if write else 'read','inputSchema':{'type':'object'},'outputSchema':{'type':'object'},
            'idempotency':'required' if write else 'read_only','evidenceRequirements':['sourceProvenance.sourceDigest'],
            'standardMappings':[mapping] if mapping else []})
    mapping={'id':'banking-core-to-standards','version':VERSION,'name':'银行概念与标准语义映射','definition':{'standards':standards,'mappings':[]}}
    choices=[('Party','https://www.omg.org/spec/Commons/PartiesAndSituations/Party','related'),
             ('LegalEntity',FIBO+'BE/LegalEntities/LegalPersons/LegalEntity','related'),
             ('Person',FIBO+'FND/AgentsAndPeople/People/Person','related'),
             ('Agreement',FIBO+'FND/Agreements/Agreements/Agreement','related'),
             ('Contract',FIBO+'FND/Agreements/Contracts/Contract','related'),
             ('BalanceObservation',FIBO+'FND/Accounting/CurrencyAmount/MonetaryAmount','related'),
             ('Currency',FIBO+'FND/Accounting/CurrencyAmount/Currency','related'),
             ('LoanExposure',FIBO+'LOAN/LoansGeneral/Loans/Loan','related'),
             ('owns',FIBO+'FND/OwnershipAndControl/Ownership/owns','related'),
             ('controls',FIBO+'FND/Relations/Relations/controls','related'),
             ('sourceAsOf',FIBO+'FND/DatesAndTimes/FinancialDates/hasAsOfDate','related')]
    for local,target,relation in choices:
        if target not in terms:
            gaps.append({'concept':local,'targetIri':target,'reason':'目标尚未在锁定原件中定位；未生成映射','status':'MAPPING_GAP'});continue
        mapping['definition']['mappings'].append({'id':'bank-'+local.lower(),'sourceIri':CB+local,'targetIri':target,'relation':relation,
            'reviewStatus':'approved','source':terms[target]['source']})
    foundation['domainProfileReferences']=[{'profileId':profile['id'],'version':VERSION,'digest':digest(profile['definition'])}]
    foundation['semanticMappingReferences']=[{'mappingId':mapping['id'],'version':VERSION,'digest':digest(mapping['definition'])}]
    foundation['installation']={'parametersSchema':{'type':'object','properties':{},'additionalProperties':False},'parameterBindings':[],
        'connectionSlots':[{'id':b['id'].replace('.','-'),'capabilityIds':[b['id']],'effect':b['effect'],'required':True} for b in foundation['capabilityBindings']],
        'substitutionSlots':[]}
    applications=[]
    for original in originals:
        pkg=deepcopy(original);pkg.update(version=VERSION,protocolVersion='2.0',packageKind='application')
        pkg['skills']=[s for s in pkg['skills'] if s['id'] not in {s['id'] for s in foundation['skills']}]
        pkg['capabilityBindings']=[];pkg['ontologyReferences']=[]
        pkg['domainProfileReferences']=[];pkg['semanticMappingReferences']=[]
        check={'id':'business-completeness','name':'业务信息完整性与规则核验','version':VERSION,
            'instructions':'按固定快照读取确定性决策，缺失项保持信息不足；不产生银行业务批准。','inputSchema':bound_input_schema(pkg),
            'outputSchema':{'type':'object'},'toolIds':['decision.results'],'dependencies':['validate-input-completeness'],
            'skillSpec':{'schemaVersion':'1.0','entryStepId':'fields','steps':[
                {'id':'read','type':'tool','toolId':'decision.results','inputs':{},'next':'result'},
                {'id':'fields','type':'bind','values':{b['name']:path('input.'+b['name']) for b in pkg['inputBindings'] if b['name']!='skills'},'next':'completeness'},
                {'id':'completeness','type':'skill','skillId':'validate-input-completeness','inputs':{'record':path('steps.fields')},'next':'read'},
                {'id':'result','type':'bind','values':{'completeness':path('steps.completeness'),'decisions':path('steps.read.decisions'),
                    'snapshotId':path('steps.read.snapshotId'),'sourceMode':path('steps.read.sourceMode')},'next':'done'},
                {'id':'done','type':'return','value':path('steps.result')}]}}
        pkg['skills'].append(check)
        for agent in pkg['agents']:
            agent['skillIds']=list(dict.fromkeys(agent['skillIds']+['validate-input-completeness','business-completeness']))
        pkg['businessApp']['description']+='；使用已装配的服务域、语义映射与 SOP'
        for obj in pkg['objectTypes']:
            if obj['id']=='Customer':
                for field in obj['fields']:
                    if field['name']=='sourceAsOf': field['propertyIri']=CB+'sourceAsOf'
        # Installer resolves industry package/ontology digests before sealing.
        pkg['dependencies']=[]
        for source_mapping in pkg.get('mappings',[]):source_mapping['connectionRevision']=1
        pkg['executionTests']=[{'id':'seed-snapshot-preserves-unknown','agentId':pkg['agents'][0]['id'],'mode':'deterministic',
            'inputs':{},'prompt':'核验固定合成快照，明确缺失信息，不把参考模板当正式批准。',
            'expectedDecisions':expected_decisions(pkg['id'],pkg['seedObjects']),
            'classification':'SYNTHETIC_SEED_SNAPSHOT_NOT_FULL_BUSINESS_ACCEPTANCE'}]
        pkg['executionTests'][0]['assertions']=execution_assertions(foundation,pkg,'business-completeness',pkg['executionTests'][0]['expectedDecisions'])
        applications.append(pkg)
        save('banking/'+VERSION+'/applications/'+pkg['id']+'.json',pkg)
    save('banking/'+VERSION+'/profile.json',profile);save('banking/'+VERSION+'/semantic-mappings.json',mapping)
    save('banking/'+VERSION+'/foundation.json',foundation)
    save('banking/'+VERSION+'/implementation.json',{'parameters':{},'connectionBindings':{s['id']:{'connectionId':b['connectionId'],'connectionRevision':b['connectionRevision']} for s,b in zip(foundation['installation']['connectionSlots'],foundation['capabilityBindings'])},'substitutions':{}})
    save('banking/'+VERSION+'/alignment-gaps.json',{'classification':'TECHNICAL_ALIGNMENT_NOT_BANK_POLICY','gaps':gaps})
    return foundation,mapping,applications

def example_assets(domain,title):
    pkg=load('examples/'+domain+'.json');pkg.update(version=VERSION,protocolVersion='2.0',packageKind='application',domainProfileReferences=[],semanticMappingReferences=[])
    pkg['dataSource']={'sourceMode':'mock','description':'显式合成样例，供跨行业机制验证，不属于真实企业数据。'}
    foundation=blank(domain+'-foundation',title+'公共基础包');foundation['skills']=[completeness_skill()]
    profile={'id':domain+'-service-domains','version':VERSION,'name':title+'服务域','definition':{'standards':[],
        'serviceDomains':[{'id':'assessment','name':title+'核验','ownerTeam':'领域实施团队'}],
        'operations':[{'id':'read-decisions','serviceDomainId':'assessment','capabilityId':'decision.results','effect':'read','inputSchema':{'type':'object'},'outputSchema':{'type':'object'},'idempotency':'read_only','evidenceRequirements':['sourceProvenance.sourceDigest','result.snapshotId']}]}}
    foundation['domainProfileReferences']=[{'profileId':profile['id'],'version':VERSION,'digest':digest(profile['definition'])}]
    foundation['installation']={'parametersSchema':{'type':'object','additionalProperties':False},'parameterBindings':[],'connectionSlots':[],'substitutionSlots':[]}
    current=pkg['skills'][0];current.update(name='领域信息与规则核验',version=VERSION,toolIds=['decision.results'],dependencies=['validate-input-completeness'])
    current['inputSchema']=bound_input_schema(pkg,current)
    current['skillSpec']={'schemaVersion':'1.0','entryStepId':'fields','steps':[
        {'id':'fields','type':'bind','values':{b['name']:path('input.'+b['name']) for b in pkg['inputBindings']},'next':'complete'},
        {'id':'complete','type':'skill','skillId':'validate-input-completeness','inputs':{'record':path('steps.fields')},'next':'rules'},
        {'id':'rules','type':'tool','toolId':'decision.results','inputs':{},'next':'result'},
        {'id':'result','type':'bind','values':{'completeness':path('steps.complete'),'decisions':path('steps.rules.decisions'),
            'snapshotId':path('steps.rules.snapshotId'),'sourceMode':path('steps.rules.sourceMode')},'next':'done'},
        {'id':'done','type':'return','value':path('steps.result')}]}
    for agent in pkg['agents']:
        agent['name']=title+'核验助手';agent['instructions']='使用锁定快照及领域规则，区分事实、确定性规则与模型建议；缺少信息保持未知；不提出无依据批准。'
        agent['skillIds'].append('validate-input-completeness')
    pkg['businessApp']={'name':title+'核验','agentId':pkg['agents'][0]['id'],'mode':'deterministic',
        'description':'缺料与设备约束核验' if domain=='manufacturing' else '岗位技能与资格差距分析','inputSchema':{'type':'object','properties':{},'additionalProperties':False}}
    labels={'Order':'订单','Material':'物料','Inventory':'库存','Equipment':'设备','AdjustmentWorkOrder':'调整工单','Position':'岗位','Employee':'人员','Skill':'技能','Qualification':'资格'}
    for obj in pkg['objectTypes']:
        obj['name']=labels.get(obj['id'],obj['name']);obj['classIri']='urn:uap:'+domain+':'+obj['id']
    for workflow in pkg['workflows']:workflow['name']=title+'核验流程'
    pkg['executionTests']=[{'id':'complete-domain-snapshot','agentId':pkg['agents'][0]['id'],'mode':'deterministic','inputs':{},
        'prompt':pkg['businessApp']['description'],'expectedDecisions':{r['id']:'pass' for r in pkg['rules']},
        'classification':'SYNTHETIC_COMPLETE_SNAPSHOT'}]
    pkg['executionTests'][0]['assertions']=execution_assertions(foundation,pkg,current['id'],pkg['executionTests'][0]['expectedDecisions'])
    save(domain+'/'+VERSION+'/foundation.json',foundation);save(domain+'/'+VERSION+'/profile.json',profile)
    save(domain+'/'+VERSION+'/implementation.json',{'parameters':{},'connectionBindings':{},'substitutions':{}})
    save(domain+'/'+VERSION+'/applications/'+pkg['id']+'.json',pkg)
    return foundation,pkg

def standard_bundle(manifest,mapping,terms):
    files=[]
    def add(name,content):
        files.append({'path':name,'content':content,'sha256':hashlib.sha256(content.encode('utf-8')).hexdigest()})
    for item in manifest['files']:
        if item['path'].endswith('.rdf'):
            add('reference/'+item['path'],(OUT/'standards'/item['path']).read_bytes().decode('utf-8'))
    schema=['@prefix owl: <http://www.w3.org/2002/07/owl#> .', '@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .']
    statements=[]
    for entry in mapping['definition']['mappings']:
        typ=terms[entry['targetIri']]['kind']
        local_typ = 'DatatypeProperty' if entry['sourceIri'] == CB+'sourceAsOf' else typ
        schema.append('<'+entry['sourceIri']+'> a owl:'+local_typ+' .')
        schema.append('<'+entry['targetIri']+'> a owl:'+typ+' .')
        # Mapping relations have no logical equivalence semantics.
        statements.append('<'+entry['sourceIri']+'> <http://www.w3.org/2004/02/skos/core#relatedMatch> <'+entry['targetIri']+'> .')
    add('schema/alignment-anchors.ttl','\n'.join(schema)+'\n')
    add('abox/standard-alignment.trig','<urn:uap:graph:standard-alignment> {\n'+'\n'.join(statements)+'\n}\n')
    query='SELECT ?local ?standard WHERE { GRAPH <urn:uap:graph:standard-alignment> { ?local <http://www.w3.org/2004/02/skos/core#relatedMatch> ?standard } } ORDER BY ?local'
    add('queries/cq/ALIGN01.rq',query)
    add('queries/cq/ALIGN02.rq','SELECT ?local ?standard WHERE { GRAPH <urn:uap:graph:standard-alignment> { ?local <http://www.w3.org/2002/07/owl#equivalentClass> ?standard } }')
    disposition={'scope':'Explicit business alignment anchors; full upstream definitions remain reference graphs. No complete FIBO reasoning claim.',
        'businessAxioms':[], 'selectedDeclarations':[{'iri':e['targetIri'],'source':terms[e['targetIri']]['source'],'disposition':'DECLARATION_ONLY_IN_DL'} for e in mapping['definition']['mappings']],
        'referenceModules':[{'path':f['path'],'sha256':f['sha256'],'disposition':'REFERENCE_GRAPH_ONLY','reason':'Upstream standard definitions and all imports retained for lookup; not implicitly incorporated into bank business axioms'} for f in manifest['files'] if f['path'].endswith('.rdf')],
        'unsupportedBusinessAxiomPolicy':'FAIL_COMPILATION; no silent fallback; reference projection is not complete standard entailment'}
    add('metadata/projection-dispositions.json',json.dumps(disposition,ensure_ascii=False,sort_keys=True))
    add('metadata/standards-manifest.json',json.dumps(manifest,ensure_ascii=False,sort_keys=True))
    bundle={'id':'banking-standard-alignment','version':VERSION,'name':'银行标准原件与显式语义锚点', 'definition':{
        'files':files,'asOf':'2026-10-26','projection':{'profile':'explicit-reference-anchors-v1','metadataTerms':[],
            'graphs':{'schema':'urn:uap:graph:standard-anchor-schema','vocabulary':'urn:uap:graph:standard-vocabulary','provenance':'urn:uap:graph:standard-provenance'},
            'projectionContract':disposition},
        'source':{'businessReview':'technical-alignment-only','rightsStatus':'open-license-source-notices-retained','classification':'STANDARD_REFERENCE_NOT_BANK_POLICY'},
        'accessPolicy':{'readRoles':['BUILDER','REVIEWER','OPERATOR','BUSINESS_USER']},
        'queryContracts':{'prefixes':{},'queries':[
            {'id':'ALIGN01','file':'ALIGN01.rq','mode':'schema','graph':'urn:uap:graph:standard-alignment','expected_state':'schema_explanation','min_rows':len(mapping['definition']['mappings']),'required_values':[],'forbidden_values':[]},
            {'id':'ALIGN02','file':'ALIGN02.rq','mode':'schema','graph':'urn:uap:graph:standard-alignment','expected_state':'schema_explanation','min_rows':0,'max_rows':0,'required_values':[],'forbidden_values':[]}]}}}
    save('banking/'+VERSION+'/ontology-bundle.json',bundle)
    save('banking/'+VERSION+'/projection-dispositions.json',disposition)
    return bundle

def main():
    manifest,standards,bian,terms=standard_sources()
    foundation,mapping,applications=bank_assets(standards,bian,terms)
    standard_bundle(manifest,mapping,terms)
    manufacturing=example_assets('manufacturing','制造业务')
    hr=example_assets('human-resources','人力业务')
    mock_expectations(applications,[manufacturing,hr])
    save('shared/'+VERSION+'/validate-input-completeness.json',completeness_skill())
    save('manifest.json',{'version':VERSION,'classification':'ENHANCEMENT_CANDIDATE','standardsManifestDigest':digest(manifest),
        'sharedSkillDigest':digest(completeness_skill()),'applications':[{'id':p['id'],'version':VERSION} for p in applications+[manufacturing[1],hr[1]]],
        'originalsPolicy':'Historical ontology 0.1.0, CQ01..CQ18 including CQ15, constraints, 1.0 application bytes and existing acceptance cases are unchanged.',
        'testing':'NOT_EXECUTED_BY_GENERATOR'})
    print(json.dumps({'applications':8,'foundationPackages':3,'sharedSkillDigest':digest(completeness_skill()),'testing':'NOT_RUN'},ensure_ascii=False))

if __name__=='__main__':main()
