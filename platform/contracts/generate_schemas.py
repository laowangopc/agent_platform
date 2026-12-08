"""Generate public JSON Schema contracts. Generation does not validate a runtime."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parent
BASE='https://uap.local/schema/'
def obj(properties,required=(),additional=False):return {'type':'object','properties':properties,'required':list(required),'additionalProperties':additional}
def arr(items):return {'type':'array','items':items}
def ref(name):return {'$ref':BASE+name+'.schema.json'}
STR={'type':'string'}
BOOL={'type':'boolean'}
ID={'type':'string','pattern':'^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$'}
VER={'type':'string','pattern':r'^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$'}
DIGEST={'type':'string','pattern':'^[a-f0-9]{64}$'}
ANY={'type':'object','additionalProperties':True}
JSON_SCHEMA={'type':['object','boolean']}
ROLES=arr({'enum':['ADMIN','BUILDER','OPERATOR','REVIEWER']})
REV={'type':'integer','minimum':1}
constraint=obj({'min':{'type':'number'},'max':{'type':'number'},'minLength':{'type':'integer','minimum':0},'maxLength':{'type':'integer','minimum':0},'enum':arr({})})
object_policy=obj({**{key+'Roles':ROLES for key in ('read','create','update','delete')},'fieldRules':{'type':'object','additionalProperties':constraint},'stateMachine':obj({'field':ID,'initial':STR,'transitions':arr(obj({'from':STR,'to':STR,'roles':ROLES},('from','to')))},('field','initial','transitions'))})
field=obj({'name':ID,'propertyId':ID,'label':STR,'description':STR,'type':{'enum':['string','number','integer','boolean','date']},'required':BOOL,'refType':ID,'unit':STR},('name','type','required'))
skill=obj({'id':ID,'name':STR,'description':STR,'version':VER,'instructions':{'type':'string','maxLength':100000},'inputSchema':JSON_SCHEMA,'outputSchema':JSON_SCHEMA,'toolIds':arr(STR),'dependencies':arr(ID),'sourceDigest':DIGEST,'executionPolicy':STR,'metadata':ANY},('id','name','toolIds'))
budget=obj({name:{'type':'integer','minimum':1,'maximum':bound} for name,bound in {'maxSteps':12,'maxToolCalls':32,'maxTokens':100000,'timeoutSeconds':180}.items()})
collaboration=obj({'agents':{**arr(ID),'maxItems':8,'uniqueItems':True},'maxDepth':{'type':'integer','minimum':0,'maximum':3}})
agent=obj({'id':ID,'name':STR,'description':STR,'instructions':STR,'skillIds':{**arr(ID),'uniqueItems':True},'budget':budget,'collaboration':collaboration},('id','name','skillIds'))
action_policy=obj({'preconditions':{**arr(obj({'id':{'type':'string','minLength':1},'expression':{'type':'string','minLength':1,'maxLength':16000}},('id','expression'))),'maxItems':32}})
action=obj({'id':ID,'name':STR,'description':STR,'objectType':ID,'effect':{'enum':['read','write']},'requiresApproval':BOOL,'toolId':STR,'policy':action_policy},('id','effect','requiresApproval','toolId'))
node=obj({'id':ID,'name':STR,'type':{'enum':['start','rule','skill','agent','action','human','condition','parallel','wait','batch','end']},'next':arr(ID),'ruleId':ID,'skillId':ID,'agentId':ID,'actionId':ID,'maxIterations':{'type':'integer','minimum':1,'maximum':1000},'durationSeconds':{'type':'number','minimum':0,'maximum':604800},'seconds':{'type':'number','minimum':0,'maximum':604800},'maxItems':{'type':'integer','minimum':1,'maximum':10000},'expression':STR,'onTrue':ID,'onFalse':ID,'onTimeout':ID,'onError':ID,'body':ID,'join':ID,'branches':arr({'oneOf':[ID,obj({'target':ID},('target',),True)]}),'inputs':ANY,'arguments':ANY},('id','type'),True)
node['properties']['inputSchema']=JSON_SCHEMA
node['properties']['reviewPolicy']=obj({'roles':ROLES,'distinctFromSubmitter':BOOL,'distinctFromPrevious':BOOL})
node['additionalProperties']=False
node['properties'].update({'position':obj({'x':{'type':'number'},'y':{'type':'number'}},('x','y')),'instructions':STR,'approvalTimeoutSeconds':{'type':'integer','minimum':1,'maximum':604800},'requiresApproval':BOOL,'itemsPath':{'type':'string','minLength':1,'maxLength':1000},'mode':{'enum':['deterministic','model']},'target':obj({'id':ID,'type':ID,'expectedRevision':REV},('id','type','expectedRevision'))})
mapping=obj({'id':ID,'name':STR,'connectionId':ID,'objectType':ID,'idField':STR,'operation':STR,'sourcePath':STR,'mode':{'enum':['upsert','replace']},'fields':{'type':'object','minProperties':1,'additionalProperties':STR}},('id','connectionId','objectType','idField','fields'))
mapping['properties']['source']=obj({'timeZone':{'type':'string','minLength':1,'maxLength':100},'watermarkField':{'type':'string','maxLength':300},'description':{'type':'string','maxLength':4000}})
page_query=obj({'objectId':ID,'filter':{'type':'object','propertyNames':ID,'additionalProperties':{'type':['string','number','boolean','null']}}})
page_fields={'query':page_query,'columns':{**arr(ID),'uniqueItems':True},'pageSize':{'type':'integer','minimum':1,'maximum':10000},'groupBy':ID,'valueField':ID}
component_binding=obj({'objectType':ID,**page_fields,'aggregate':{'enum':['sum','avg','min','max','count']},'scope':{'enum':['selected','all']},'filter':page_query['properties']['filter'],'precision':{'type':'integer','minimum':0,'maximum':20},'unit':{'type':'string','maxLength':100}})
page_component=obj({'id':ID,'component':{'enum':['heading','text','field','table','chart','statistic','action','relation','tasks','report']},'label':STR,'text':STR,'span':{'type':'integer','minimum':1,'maximum':12},'field':ID,'actionId':ID,'workflowId':ID,'readOnly':BOOL,'required':BOOL,'roles':ROLES,'binding':component_binding},('id','component'))
page=obj({'id':ID,'name':STR,'kind':{'enum':['list','form','detail','kanban','chart','graph','tasks','report']},'objectType':ID,'options':ANY,'layout':{**arr(page_component),'maxItems':1000},**page_fields},('id','name','kind'))
binding=obj({'id':ID,'connectionId':ID,'connectionRevision':REV,'effect':{'enum':['read','write']},'toolName':STR},('id','connectionId','connectionRevision','effect'))
schemas={}
schemas['DomainPackage']=obj({'id':ID,'version':VER,'name':STR,'description':STR,'classification':STR,'ontology':obj({'turtle':STR,'shapes':STR},('turtle',)),'objectTypes':arr(obj({'id':ID,'name':STR,'description':STR,'fields':arr(field),'policy':object_policy},('id','fields'))),'seedObjects':arr(obj({'type':ID,'id':ID,'values':ANY},('type','id','values'))),'rules':arr(obj({'id':ID,'name':STR,'description':STR,'expression':STR,'inputs':ANY},('id','expression'))),'dmn':STR,'skills':arr(skill),'agents':arr(agent),'actions':arr(action),'workflows':arr(obj({'id':ID,'name':STR,'description':STR,'nodes':arr(node),'options':ANY,'maxNodeExecutions':{'type':'integer','minimum':1,'maximum':2000}},('id','nodes'))),'pages':arr(obj({'id':ID,'name':STR,'kind':{'enum':['list','form','detail','kanban','chart','graph','tasks','report']},'objectType':ID,'options':ANY},('id','name','kind'))),'report':obj({'title':STR,'template':{'type':'string','maxLength':200000}},('title','template')),'tests':arr(obj({'id':ID,'description':STR,'inputs':ANY,'expectedDecisions':{'type':'object','additionalProperties':{'enum':['pass','fail','unknown','not_applicable']}},'classification':STR},('id','inputs','expectedDecisions'))),'exampleRun':ANY,'inputBindings':arr(obj({'name':ID,'expression':STR},('name','expression'))),'mappings':arr(mapping),'dependencies':arr(obj({'packageId':ID,'version':VER,'digest':DIGEST},('packageId','version','digest'))),'capabilityBindings':arr(binding)},('id','version','name','ontology','objectTypes','rules','skills','agents'))
schemas['DomainPackage']['properties']['pages']=arr(page)
# Phase 4 slice 4 item 1: first-class relationships over reference fields (ModelGenerator in the semantic engine).
relationship=obj({'id':ID,'label':STR,'description':STR,'source':ID,'target':ID,'sourceField':ID,'cardinality':{'enum':['one','many']},'inverse':obj({'id':ID,'label':STR,'required':BOOL},('id',)),'characteristics':{**arr({'enum':['functional','inverseFunctional','symmetric','asymmetric','irreflexive','transitive']}),'uniqueItems':True},'linkObjectType':ID},('id','source','target','sourceField'))
schemas['DomainPackage']['properties']['relationships']={**arr(relationship),'maxItems':500}
draft_binding=obj({'objectType':ID,'objectId':ID,'objectIdInput':ID,'field':ID},('objectType','field'))
draft_binding['properties']['objectIdInput']={'type':'string','pattern':'^[A-Za-z0-9][A-Za-z0-9_-]{0,119}$'}
draft_binding['oneOf']=[{'required':['objectId'],'not':{'required':['objectIdInput']}},{'required':['objectIdInput'],'not':{'required':['objectId']}}]
draft_template=obj({'id':ID,'version':VER,'template':{'type':'string','minLength':1,'maxLength':100000},'inputSchema':{'type':'object'},'bindings':{'type':'object','minProperties':1,'maxProperties':100,'propertyNames':ID,'additionalProperties':draft_binding},'agentIds':{**arr(ID),'minItems':1,'maxItems':100,'uniqueItems':True}},('id','version','template','inputSchema','bindings','agentIds'))
schemas['DraftTemplate']=draft_template
schemas['DomainPackage']['properties']['draftTemplates']={**arr(draft_template),'maxItems':100}
schemas['DocumentDraft']=obj({'templateId':ID,'templateVersion':VER,'draftText':STR,'draftHtml':STR,'status':{'const':'DRAFT_ONLY'},'signable':{'const':False},'complete':BOOL,'missingFields':{**arr(ID),'uniqueItems':True},'templateDigest':DIGEST,'inputDigest':DIGEST,'snapshotDigest':DIGEST,'bindingDigest':DIGEST,'draftDigest':DIGEST,'snapshotId':STR,'runId':STR,'packageId':ID,'packageVersion':VER,'citations':arr(ANY),'sourceMode':{'enum':['mock','live','mixed','unknown']}},('templateId','templateVersion','draftText','draftHtml','status','signable','complete','missingFields','templateDigest','inputDigest','snapshotDigest','bindingDigest','draftDigest','snapshotId','runId','packageId','packageVersion','citations','sourceMode'))
schemas['DomainPackage']['properties']['inputBindings']['items']['properties']['id']=ID
schemas['DomainPackage']['properties']['report']['properties']['resultSchema']={'type':'object','description':'Local JSON Schema for the complete result, combined with the built-in complete-result schema. Only local references are permitted.'}
schemas['ExecutionContext']=obj({'tenantId':STR,'subject':STR,'roles':ROLES,'runId':STR,'packageId':{'anyOf':[ID,{'const':'_platform'}]},'version':VER,'snapshotId':STR,'packageDigest':STR,'snapshotDigest':STR,'sourceWatermarks':{'type':'object','additionalProperties':REV},'agentId':ID,'scope':{'enum':['personal','shared']},'approvalState':{'enum':['APPROVED','NOT_REQUIRED','WAITING_APPROVAL']},'policyRevision':{'type':['integer','string']},'approvalPolicy':{'enum':['human','automatic']},'automaticGrantVerified':BOOL,'automaticCapabilityId':STR,'expectedCapabilityDigests':{'type':'object','additionalProperties':DIGEST},'requestId':STR},('tenantId','subject','runId','packageId','version','snapshotId'))
schemas['ExecutionContext']['properties']['agentId']={'anyOf':[ID,{'const':'_workflow_skill'}]}
schemas['ExecutionContext']['properties']['ruleDecisions']=arr({})
schemas['CapabilitySpec']=obj({'id':STR,'description':STR,'adapter':STR,'effect':{'enum':['read','write']},'approvalPolicy':{'enum':['human','automatic']},'inputSchema':JSON_SCHEMA,'outputSchema':JSON_SCHEMA,'tenants':arr(STR),'subjects':arr(STR),'allowedHosts':arr(STR),'timeoutSeconds':{'type':'number','exclusiveMinimum':0,'maximum':300},'idempotency':{'enum':['required','read_only']},'version':VER,'configDigest':DIGEST,'connectionId':ID,'connectionRevision':REV,'configuration':ANY},('id','adapter','effect'),True)
schemas['CapabilitySpec']['properties']['approvalPolicy']={'enum':['none','human','automatic']}
schemas['CapabilitySpec']['allOf']=[{'if':{'properties':{'effect':{'const':'write'}},'required':['effect']},'then':{'properties':{'approvalPolicy':{'enum':['human','automatic']}}}}]
decision=obj({'id':STR,'name':STR,'status':{'enum':['pass','fail','unknown','not_applicable']},'value':{},'reason':STR,'engine':{}},('id','status'),True)
schemas['EvidenceResult']=obj({'schemaVersion':STR,'context':ref('ExecutionContext'),'packageDigest':STR,'snapshotDigest':STR,'snapshotId':STR,'sources':arr(ANY),'decisions':arr(decision),'decisionEngines':arr(STR),'modelRoute':{'type':['object','null']},'generatedAt':{'type':'string','format':'date-time'},'actionExecution':STR,'limitations':arr(STR),'resultDigest':STR},('context','packageDigest','snapshotId'),True)
schemas['ActionCommand']=obj({'id':STR,'context':ref('ExecutionContext'),'actionId':ID,'capabilityId':STR,'arguments':ANY,'effect':{'enum':['read','write']},'approvalState':{'enum':['APPROVED','NOT_REQUIRED','WAITING_APPROVAL']},'idempotencyKey':{'type':'string','minLength':16,'maxLength':200},'expectedPackageVersion':VER,'target':obj({'id':ID,'type':ID,'expectedRevision':REV},('id','type','expectedRevision')),'deadline':{'type':'string','format':'date-time'}},('id','context','actionId','capabilityId','arguments','effect','idempotencyKey'))
schemas['ArtifactSpec']=obj({'id':STR,'runId':STR,'tenantId':STR,'mediaType':{'enum':['text/html','application/pdf','application/json']},'digest':DIGEST,'evidenceDigest':STR,'templateVersion':STR,'createdAt':{'type':'string','format':'date-time'},'status':{'enum':['CREATED','FAILED','UNAVAILABLE']},'classification':STR,'storageRef':STR,'revision':REV},('id','runId','tenantId','mediaType','digest','createdAt','status'))
schemas['ArtifactSpec']['properties'].update({'packageId':ID,'packageVersion':VER,'packageDigest':DIGEST,'snapshotId':STR,'snapshotDigest':DIGEST,'resultSchemaDigest':DIGEST,'templateDigest':DIGEST,'resultDigest':DIGEST})
action['properties']['inputSchema']=ANY
schemas['DomainPackage']['properties']['workflows']['items']['properties']['inputSchema']=ANY
# Asset lifecycle and Harness are platform contracts; engine checkpoint types stay private.
asset_reference=obj({'assetId':ID,'kind':{'enum':['agent','skill']},'version':VER,'definitionId':ID,'digest':DIGEST,'dependencyDigest':DIGEST},('assetId','kind','version','definitionId','digest','dependencyDigest'))
schemas['DomainPackage']['properties']['assetReferences']=arr(asset_reference)
schemas['DomainPackage']['properties']['businessApp']=obj({'enabled':BOOL,'hidden':BOOL,'name':STR,'description':STR,'agentId':ID,'mode':{'enum':['deterministic','model']},'inputSchema':ANY,'samplePrompts':arr(STR)})
schemas['AgentAssetReference']=asset_reference
schemas['HarnessSessionInput']=obj({'packageId':ID,'version':VER,'agentId':ID,'title':{'type':'string','maxLength':300},'snapshotId':STR,'contextPolicy':obj({'maxCharacters':{'type':'integer','minimum':4000,'maximum':80000},'recentTurns':{'type':'integer','minimum':1,'maximum':20},'memoryEnabled':BOOL})},('packageId','version','agentId'))
schemas['HarnessTurnInput']=obj({'prompt':{'type':'string','minLength':1,'maxLength':16000},'inputs':ANY,'expectedRevision':REV,'clientTurnId':ID},('prompt','expectedRevision','clientTurnId'))
# Banking release extends generic protocols; business vocabulary stays in domain packages.
SOURCE_MODE={'enum':['mock','live','mixed','unknown']}
IRI={'type':'string','format':'uri','maxLength':2000}
ontology_reference=obj({'bundleId':ID,'version':VER,'digest':DIGEST},('bundleId','version','digest'))
schemas['DomainPackage']['properties'].update({
 'ontologyReferences':{**arr(ontology_reference),'maxItems':100},
 'ontologyProjection':obj({'mode':{'enum':['canonical-iri']}}),
 'dataSource':obj({'sourceMode':SOURCE_MODE,'description':STR}),
})
schemas['DomainPackage']['properties']['objectTypes']['items']['properties']['classIri']=IRI
field['properties'].update({'propertyIri':IRI,'sensitive':BOOL,'readRoles':ROLES,'writeRoles':ROLES})
schemas['SourceProvenance']=obj({'sourceMode':SOURCE_MODE,'provider':STR,'capabilityId':STR,'connectionId':STR,'connectionRevision':REV,'dataVersion':STR,'retrievedAt':{'type':'string','format':'date-time'},'asOf':{'type':['string','null']},'sourceDigest':DIGEST,'environmentId':STR,'objectKey':STR,'objectRevision':REV},('sourceMode',),True)
schemas['ExecutionContext']['properties'].update({
 'environmentId':ID,'appId':ID,'deploymentRevision':{'type':'integer','minimum':0},
 'releaseMode':{'enum':['local','strict']},'bindingKind':STR,'legacyRuntimeIdentity':BOOL,'sensitiveFieldNames':arr(STR),
 'sourceMode':SOURCE_MODE,'sources':arr(ref('SourceProvenance')),
 'ontologyManifest':arr(ANY),'workflowInvocationId':STR,'changeRequestVerified':BOOL,
 'changeRequestId':STR,'templateDigest':DIGEST,'approvalDigest':DIGEST,
})
schemas['EvidenceResult']['properties']['sourceMode']=SOURCE_MODE
schemas['ArtifactSpec']['properties'].update({'sourceMode':SOURCE_MODE,'environmentId':ID,'ontologyManifest':arr(ANY),'modelRoutes':arr(ANY)})
schemas['CapabilitySpec']['properties'].update({'sourceMode':SOURCE_MODE,'provider':STR,'dataVersion':STR,'requiresChangeControl':BOOL,'writeGuarantees':obj({'atomicVersionCheck':BOOL,'idempotency':BOOL,'effectQuery':BOOL}),'operationSpec':obj({'method':{'enum':['GET','POST','PUT','PATCH','DELETE']},'effect':{'enum':['read','write']},'operationId':ID,'administratorVerified':BOOL},('method','effect','operationId','administratorVerified'))})
schemas['OntologyBundle']=obj({'id':ID,'version':VER,'name':STR,'definition':obj({
 'files':{**arr(obj({'path':STR,'sha256':DIGEST,'content':STR,'mediaType':STR},('path','sha256','content'),True)),'minItems':1,'maxItems':256},
 'source':ANY,'projection':ANY,'queries':arr(ANY),'rights':ANY,
},('files',),True)},('id','version','name','definition'))
schemas['ChangeTemplate']=obj({'id':ID,'version':VER,'name':STR,'expectedRevision':REV,'definition':obj({
 'executionKind':{'enum':['work_item','external_update']},'packageId':ID,'allowedPackageIds':arr(ID),
 'allowSourceModes':arr({'enum':['mock','live']}),'actionId':ID,'effectQueryConnectionId':ID,
 'approvalEvidenceId':STR,'fields':{**arr(ANY),'minItems':1,'maxItems':100},'reviewStages':{**arr(ANY),'maxItems':20},
},('executionKind','fields'),True)},('id','version','name','definition'))
schemas['ChangeRequestInput']=obj({'templateId':ID,'templateVersion':VER,'packageId':ID,'version':VER,'snapshotId':STR,'target':obj({'id':ID,'type':ID,'expectedRevision':REV},('id','type','expectedRevision')),'sourceObjectId':STR,'expectedSourceVersion':REV,'changes':ANY,'evidenceIds':arr(STR),'reason':{'type':'string','minLength':1}},('templateId','templateVersion','packageId','version','snapshotId','changes','reason'))
# Industry assets and explicit installation contracts remain engine-independent.
standard=obj({'id':ID,'name':STR,'version':STR,'sourceUrl':IRI,'digest':DIGEST,'license':STR,'reviewStatus':STR},('id','version'))
operation=obj({'id':ID,'name':STR,'serviceDomainId':ID,'capabilityId':ID,'effect':{'enum':['read','write']},'inputSchema':JSON_SCHEMA,'outputSchema':JSON_SCHEMA,'preconditions':arr(STR),'idempotency':STR,'evidenceRequirements':arr(STR),'standardMappings':arr(ANY)},('id','serviceDomainId','capabilityId','effect','inputSchema','outputSchema'))
profile_definition=obj({'standards':arr(standard),'serviceDomains':arr(obj({'id':ID,'name':STR,'ownerTeam':STR},('id','name','ownerTeam'))),'operations':arr(operation)},('serviceDomains','operations'))
semantic_mapping=obj({'id':ID,'sourceIri':IRI,'targetIri':IRI,'relation':{'enum':['equivalent','broader','narrower','related']},'reviewStatus':{'enum':['pending','approved','rejected']},'source':ANY},('id','sourceIri','targetIri','relation','reviewStatus'))
mapping_definition=obj({'standards':arr(standard),'mappings':arr(semantic_mapping)},('mappings',))
for name,definition in [('DomainProfile',profile_definition),('SemanticMappingSet',mapping_definition)]:
 schemas[name]=obj({'id':ID,'name':STR,'version':VER,'definition':definition},('id','name','version','definition'))
profile_ref=obj({'profileId':ID,'version':VER,'digest':DIGEST},('profileId','version','digest'))
mapping_ref=obj({'mappingId':ID,'version':VER,'digest':DIGEST},('mappingId','version','digest'))
resolved_profile=arr(obj({'id':ID,'version':VER,'digest':DIGEST,'definition':profile_definition},('id','version','digest','definition')))
resolved_mapping=arr(obj({'id':ID,'version':VER,'digest':DIGEST,'definition':mapping_definition},('id','version','digest','definition')))
resource_target={'resourceKind':{'enum':['rules','skills','agents','actions','pages','report']},'resourceId':ID}
installation=obj({'parametersSchema':ANY,'parameterBindings':arr(obj({'parameter':ID,**resource_target,'field':ID},('parameter','resourceKind','field'))),'connectionSlots':arr(obj({'id':ID,'name':STR,'capabilityIds':arr(ID),'effect':{'enum':['read','write']},'required':BOOL},('id','capabilityIds','effect','required'))),'substitutionSlots':arr(obj({'id':ID,'name':STR,**resource_target,'allowedFields':arr(ID)},('id','resourceKind','allowedFields')))})
implementation=obj({'parameters':{'type':'object','additionalProperties':{'type':['string','number','boolean']}},'connectionBindings':{'type':'object','additionalProperties':obj({'connectionId':ID,'connectionRevision':REV},('connectionId','connectionRevision'))},'substitutions':{'type':'object','additionalProperties':{'type':'object','additionalProperties':{'type':['string','number','boolean','null']}}}})
package_ref=obj({'packageId':ID,'version':VER,'digest':DIGEST},('packageId','version','digest'))
schemas['PackageAssemblyInput']=obj({'id':ID,'name':STR,'application':package_ref,'industryReferences':arr(package_ref),'implementation':implementation},('application','industryReferences','implementation'))
schemas['DomainPackage']['properties'].update({'protocolVersion':{'enum':['1.0','2.0']},'packageKind':{'enum':['industry','application']},'domainProfileReferences':arr(profile_ref),'semanticMappingReferences':arr(mapping_ref),'installation':installation,'resolvedDomainProfiles':resolved_profile,'resolvedSemanticMappings':resolved_mapping,'assemblyManifest':ANY})
schemas['DomainPackage']['allOf']=[{'if':{'properties':{'protocolVersion':{'const':'2.0'}},'required':['protocolVersion']},'then':{'required':['packageKind','domainProfileReferences']}}]
mapping['properties']['connectionRevision']=REV
semantic_binding=obj({'path':STR,'conceptIri':IRI,'propertyIri':IRI,'mappingId':ID,'unit':STR,'currency':STR,'asOf':STR,'required':BOOL,'sourceRequired':BOOL},('path',))
value={'oneOf':[obj({'$literal':{}},('$literal',)),obj({'$path':STR},('$path',))]}
step=obj({'id':ID,'name':STR,'type':{'enum':['validate','bind','tool','rule','condition','skill','assert','return']},'inputs':{'type':'object','additionalProperties':value},'next':ID,'schema':JSON_SCHEMA,'value':value,'values':{'type':'object','additionalProperties':value},'toolId':ID,'ruleId':ID,'skillId':ID,'expression':STR,'onTrue':ID,'onFalse':ID,'onUnknown':ID},('id','type'))
skill['properties'].update({'sourceDocument':{'type':'string','maxLength':200000},'license':STR,'compatibility':{'type':['string','object','array']},'inputSemanticBindings':arr(semantic_binding),'outputSemanticBindings':arr(semantic_binding),'skillSpec':obj({'schemaVersion':{'const':'1.0'},'entryStepId':ID,'steps':{**arr(step),'minItems':1,'maxItems':64},'inputSemanticBindings':arr(semantic_binding),'outputSemanticBindings':arr(semantic_binding)},('schemaVersion','entryStepId','steps'))})
for contract in ['ExecutionContext','EvidenceResult']:
 schemas[contract]['properties'].update({'resolvedDomainProfiles':resolved_profile,'resolvedSemanticMappings':resolved_mapping,'assemblyManifest':ANY})
schemas['ExecutionContext']['properties'].update({'assemblyId':ID,'domainOperation':{**operation,'additionalProperties':True},'operationPreconditions':arr(ANY)})
schemas['EvidenceResult']['properties']['skillExecution']=arr(ANY)
schemas['SkillSpec']=skill['properties']['skillSpec']
schemas['DomainPackage']['properties']['executionTests']=arr(obj({'id':ID,'agentId':ID,'inputs':ANY,'prompt':STR,'mode':{'enum':['deterministic','model']},'expectedDecisions':{'type':'object','additionalProperties':{'enum':['pass','fail','unknown','not_applicable']}}},('id','agentId','inputs','expectedDecisions')))
schemas['ExecutionContext']['properties']['evaluationRevision']=STR
schemas['DomainPackage']['properties']['executionTests']['items']['properties']['classification']=STR
schemas['DomainPackage']['properties']['executionTests']['items']['properties']['assertions']={**arr(obj({'path':STR,'operator':{'enum':['equals','present','not_empty','gte','lte']},'expected':{}},('path','operator'))),'minItems':2,'maxItems':100}
schemas['DomainPackage']['properties']['executionTests']['items']['required'].append('assertions')
step['properties']['conversions']={**arr(obj({'field':ID,'kind':{'enum':['unit','currency']},'from':STR,'to':STR,'factor':value,'dimension':STR,'evidence':value,'scale':{'type':'integer','minimum':0,'maximum':18},'rounding':{'enum':['half_even','half_up']}},('field','kind','from','to','factor'))),'maxItems':32}
# JSON-LD remains an optional exchange boundary; existing JSON and RDF protocols stay valid.
context_ref=obj({'id':ID,'version':VER,'digest':DIGEST},('id','version','digest'))
locked_context=obj({'id':ID,'version':VER,'digest':DIGEST,'context':{'type':'object','minProperties':1,'maxProperties':256,'additionalProperties':True}},('id','version','digest','context'))
schemas['LockedJsonLdContext']=locked_context
schemas['DomainPackage']['properties']['jsonLdContexts']={**arr(locked_context),'maxItems':32}
schemas['OntologyBundle']['properties']['definition']['properties']['jsonLdContexts']={**arr(locked_context),'maxItems':32}
schemas['JsonLdImportInput']=obj({'packageId':ID,'version':VER,'context':context_ref,'document':{'type':['object','array']},'documentText':{'type':'string','maxLength':2_000_000},'mode':{'enum':['create','upsert']},'sourceName':{'type':'string','maxLength':200}},('packageId','version','context'))
schemas['JsonLdImportInput']['oneOf']=[{'required':['document'],'not':{'required':['documentText']}},{'required':['documentText'],'not':{'required':['document']}}]
schemas['JsonLdImportCommit']=obj({'expectedDigest':DIGEST},('expectedDigest',))
schemas['JsonLdExchangeResult']=obj({'document':ANY,'documentDigest':DIGEST,'contextDigest':DIGEST,'tripleCount':{'type':'integer','minimum':0},'manifest':ANY,'manifestDigest':DIGEST},('document','documentDigest','contextDigest','tripleCount','manifest','manifestDigest'))

# Descriptive rule provenance travels with the immutable package; it does not bind inputs or grant writes.
schemas['DomainPackage']['properties']['rules']['items']['properties']['governance']={'type': 'object',
 'properties': {'purpose': {'type': 'string', 'maxLength': 2000},
                'businessBasis': {'type': 'string', 'maxLength': 4000},
                'owner': {'type': 'string', 'maxLength': 120},
                'parameterSources': {'type': 'array',
                                     'maxItems': 100,
                                     'items': {'type': 'object',
                                               'properties': {'name': {'type': 'string',
                                                                       'minLength': 1,
                                                                       'maxLength': 120},
                                                              'source': {'enum': ['request',
                                                                                  'object',
                                                                                  'binding',
                                                                                  'constant']},
                                                              'reference': {'type': 'string',
                                                                            'minLength': 1,
                                                                            'maxLength': 240},
                                                              'description': {'type': 'string', 'maxLength': 2000}},
                                               'required': ['name', 'source', 'reference'],
                                               'additionalProperties': False}},
                'readFields': {'type': 'array',
                               'maxItems': 200,
                               'uniqueItems': True,
                               'items': {'type': 'string',
                                         'pattern': '^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}\\.[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$'}},
                'resultFields': {'type': 'array',
                                 'maxItems': 200,
                                 'uniqueItems': True,
                                 'items': {'type': 'string',
                                           'pattern': '^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}\\.[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$'}}},
 'additionalProperties': False}
# Versioned semantic validation views, CQ assertions and technical gate receipts.
validation_shape=obj({'shapeIri':IRI,'view':{'enum':['asserted','derived']},'expectedFocusNodes':{**arr(IRI),'maxItems':10000},'minimumTargets':{'type':'integer','minimum':0,'maximum':10000},'allowEmpty':BOOL,'scopeReason':{'type':'string','maxLength':4000}},('shapeIri',))
validation_shape['allOf']=[{'if':{'properties':{'allowEmpty':{'const':True}},'required':['allowEmpty']},'then':{'required':['scopeReason'],'properties':{'scopeReason':{'type':'string','minLength':1,'maxLength':4000}}}}]
validation_plan=obj({'version':{'const':'1'},'defaultView':{'enum':['asserted','derived'],'default':'derived'},'shapes':{**arr(validation_shape),'maxItems':256}},('version',))
schemas['SemanticValidationPlan']=validation_plan
schemas['DomainPackage']['properties']['ontology']['properties']['validationPlan']=validation_plan
term=obj({'termType':{'enum':['iri','literal','bnode']},'value':STR,'datatype':IRI,'language':STR},('termType','value'))
query_contract=obj({'id':ID,'file':{'type':'string','pattern':r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,159}\.rq$'},'question':STR,'comparison':{'enum':['exact_set','multiset','ordered','numeric_tolerance','ask']},'expectedType':{'enum':['bindings','boolean']},'expectedBindings':arr({'type':'object','additionalProperties':term}),'expectedBoolean':BOOL,'tolerances':{'type':'object','additionalProperties':{'type':'string','pattern':r'^(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$'}},'queryView':{'const':'pinned-dataset'},'min_rows':{'type':'integer','minimum':0},'max_rows':{'type':'integer','minimum':0},'required_values':arr(STR),'forbidden_values':arr(STR),'required_columns':arr(STR),'expectations_by_as_of':arr(ANY)},('id','file'),True)
ontology_properties=schemas['OntologyBundle']['properties']['definition']['properties']
ontology_properties.update({'asOf':{'type':'string','format':'date'},'validationPlan':validation_plan,'queryContracts':obj({'queries':{**arr(query_contract),'maxItems':256},'prefixes':{'type':'object','additionalProperties':STR},'version':STR,'scope':STR},('queries',),True),'queries':{**arr(query_contract),'maxItems':256}})
abox_projection=obj({'version':{'const':'1'},'graphs':{**arr(IRI),'uniqueItems':True,'maxItems':128},'includeDefaultGraph':BOOL},('version',))
schemas['ABoxProjection']=abox_projection
ontology_properties['projection']={'type':'object','properties':{'abox':abox_projection},'additionalProperties':True}
schemas['ControlReceipt']=obj({'controlId':STR,'executionStatus':{'enum':['completed','not_run','timeout','incomplete','not_supported','error']},'checkOutcome':{'enum':['pass','fail','not_applicable',None]},'applicability':{'enum':['required','conditional','not_applicable']},'controlResult':{'enum':['pass','fail','not_run','not_applicable']},'reasonCode':STR,'gateDecision':{'enum':['eligible','blocked']},'executionEvidenceRef':{'type':['string','null']},'applicabilityEvidenceRef':{'type':['string','null']},'bindingDigest':STR},('controlId','executionStatus','checkOutcome','applicability','controlResult','reasonCode','gateDecision'),True)
import argparse
_parser=argparse.ArgumentParser();_parser.add_argument('--only',nargs='*');_args=_parser.parse_args()
for name,schema in schemas.items():
    if _args.only is not None and name not in _args.only:continue
    schema={'$schema':'https://json-schema.org/draft/2020-12/schema','$id':BASE+name+'.schema.json','title':name,**schema}
    (ROOT/(name+'.schema.json')).write_text(json.dumps(schema,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'schemas':list(schemas),'schemaVersion':'2020-12','operation':'generation-only'}))
