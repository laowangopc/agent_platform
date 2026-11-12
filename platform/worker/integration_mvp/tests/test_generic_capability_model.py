"""TEST_ONLY contract/runtime-boundary tests, not model or office execution proof."""
import copy,hashlib,json
import pytest
from integration_mvp.tests.test_design_plugin import prepared,generic_fixture,request
from integration_mvp.store import MVPError
from integration_mvp.reusable_assets import preflight
from integration_mvp.generic_assets import product_model,FORMATS
from integration_mvp.plugin_workflows import PluginCoordinator
from integration_mvp.direct_capabilities import DirectCapabilities
from integration_mvp.runtime import Engine
from integration_mvp.harness_runtime import search_frozen_knowledge

def guide():
 return {**generic_fixture('design-system','PPTX'),'formats':['HTML','PPTX','XLSX','DOCX','IMAGE','VIDEO'],'name':'TEST_ONLY operational guide'}
def skill():
 cfg=guide();cfg.pop('rules');cfg.update(adapter='instructions-only-v1',functionSkill=True,trusted=True,inputSchema={'type':'object'},outputSchema={'type':'object'},execution={'runtime':'uap-guidance/v1','tools':[]},subworkflow=[{'id':'judge','instructions':'按任务判断，不要求固定流程图','completionCriteria':'明确事实与未执行项'}]);return cfg
def knowledge():
 cfg=guide();cfg.pop('rules');cfg.pop('instructions');cfg.update(name='TEST_ONLY source records',retrieval='lexical-fixed-records/v1',authority='DESIGN_REFERENCE_NOT_BUSINESS_FACTS',records=[{'row':2,'content':{'category':'finance banking','guidance':'Use financial dashboard hierarchy'}},{'row':3,'content':{'category':'medical','guidance':'Other reference'}}]);return cfg

def test_product_model_keeps_packages_workflows_and_skills_distinct():
 model=product_model();assert len(model['objects'])==8;roles={o['type']:o['role'] for o in model['objects']};assert roles['workflow']!=roles['plugin-workflow'] and roles['skill']!=roles['workflow'];assert 'VIDEO' in FORMATS

def test_multi_media_guidance_and_templates_remain_definition_only(prepared):
 store,registry,_=prepared
 for media in ['PPTX','XLSX','DOCX','IMAGE','VIDEO']:
  cfg=generic_fixture('design-template','PPTX');cfg['formats']=[media];cfg['compatibility']['formats']=[media];asset=registry.save('design-template','TEST_ONLY-'+media,cfg)
  m=registry.bind_references({'references':[{'kind':'design-template','id':asset['id'],'version':asset['version']}],'artifactFormat':media});assert m['capabilities'][0]['executionReadiness']['status']=='NOT_INSTALLED';assert not m['toolExecuted'] and not m['resultChecked']
 assert not store.list_runs()

def test_template_declared_compatibility_and_override_policy_enforced(prepared):
 store,registry,_=prepared;cfg=generic_fixture('design-template','PPTX');cfg['compatibility'].update(designSystems=[{'id':'approved-guide','version':'1'}]);template=registry.save('design-template','TEST_ONLY-template',cfg);g=registry.save('design-system','approved-guide',guide());bad=registry.save('design-system','other-guide',guide())
 refs=[{'kind':'design-template','id':template['id'],'version':template['version']},{'kind':'design-system','id':g['id'],'version':g['version']}]
 good=registry.bind_references({'references':refs,'artifactFormat':'PPTX','templateOverrides':{'title':'authorized title'}});assert good['compatibility']['compatible']
 refs[1]['id']=bad['id']
 with pytest.raises(MVPError) as mismatch:registry.bind_references({'references':refs,'artifactFormat':'PPTX'})
 assert mismatch.value.code=='TEMPLATE_DESIGN_INCOMPATIBLE'
 refs[1]['id']=g['id']
 for values in [{'owner':'admin'},{'credentialRef':{}},{'unlisted':'bad'}]:
  with pytest.raises(MVPError) as unauthorized:registry.bind_references({'references':refs,'templateOverrides':values})
  assert unauthorized.value.code=='TEMPLATE_OVERRIDE_FORBIDDEN'
 assert not store.list_runs()

def test_template_cannot_allow_security_overrides():
 cfg=generic_fixture('design-template','XLSX');cfg['overridePolicy']['allowed']=['permissions']
 with pytest.raises(MVPError):preflight('design-template',cfg)

def test_direct_guidance_without_plugin_accepts_fixed_resources_and_preserves_permission(prepared):
 store,registry,identity=prepared;g=registry.save('skill','TEST_ONLY-guide',skill());k=registry.save('knowledge','TEST_ONLY-knowledge',knowledge());identity['assetGrants']['skill'].append(g['id']);identity['assetGrants']['knowledge']=[k['id']]
 store.set_asset_status('plugin-workflow','uap-web-demo','1','DISABLED');direct=DirectCapabilities(PluginCoordinator(store,Engine(store)))
 body={'requestId':'guide-1','projectRef':'fixture','artifactFormat':'PPTX','skillRef':{'id':g['id'],'version':g['version']},'resourceRefs':[{'kind':'knowledge','id':k['id'],'version':k['version']}],'input':{'question':'仅整理操作方法，不生成文件'}}
 run,created=direct.reserve(body,identity);assert created and run['binding']['directGuidanceOnly'];assert run['binding']['reusableAssets']['guidanceLoaded'] is False;assert not any(a['kind']=='plugin-workflow' for a in run['binding']['reusableAssets']['assets'])
 again,created=direct.reserve(body,identity);assert not created and again['runId']==run['runId']
 denied=copy.deepcopy(identity);denied['assetGrants']['knowledge']=[]
 with pytest.raises(MVPError):direct.reserve({**body,'requestId':'denied'},denied)

def test_frozen_knowledge_search_has_actual_row_source_and_digest(prepared):
 store,registry,_=prepared;k=registry.save('knowledge','TEST_ONLY-knowledge',knowledge());manifest=registry.bind_references({'references':[{'kind':'knowledge','id':k['id'],'version':k['version']}]})
 result=search_frozen_knowledge(manifest,'金融 看板');assert result['searchedRecordCount']==2 and result['matches'][0]['source']['row']==2
 found=result['matches'][0];assert found['source']['sha256']==k['sha256'];assert found['chunkSha256']==hashlib.sha256(found['text'].encode()).hexdigest();assert not result['externalKnowledgeBaseUsed']
 registry.save('knowledge','TEST_ONLY-knowledge',{**knowledge(),'records':[{'row':2,'content':{'category':'changed'}}]});assert search_frozen_knowledge(manifest,'金融')['matches'][0]['text']==found['text']

def test_web_optional_resources_bind_before_model_without_copying_assets(prepared):
 store,registry,identity=prepared;g=registry.save('skill','TEST_ONLY-guide',skill());k=registry.save('knowledge','TEST_ONLY-knowledge',knowledge());identity['assetGrants']['skill'].append(g['id']);identity['assetGrants']['knowledge']=[k['id']]
 refs=[{'kind':'skill','id':g['id'],'version':g['version']},{'kind':'knowledge','id':k['id'],'version':k['version']}];coordinator=PluginCoordinator(store,Engine(store));run,created=coordinator.reserve(request(resourceRefs=refs),identity)
 assert created;assert {a['id'] for a in run['binding']['reusableAssets']['assets']}>={g['id'],k['id']};assert len(store.list_assets('knowledge'))==1
 no=copy.deepcopy(identity);no['assetGrants']['knowledge']=[]
 with pytest.raises(MVPError):coordinator.reserve(request(requestId='no',resourceRefs=refs),no)
 assert len(store.list_runs())==1

def test_matching_knowledge_row_is_not_crowded_out_by_long_skill_instructions(prepared):
 store,registry,_=prepared;k=registry.save('knowledge','TEST_ONLY-knowledge',knowledge());assets=[store.get_asset('knowledge',k['id'],k['version'])]
 for n in range(5):
  cfg=skill();cfg['instructions']='finance '*200;g=registry.save('skill','TEST_ONLY-long-'+str(n),cfg);assets.append(store.get_asset('skill',g['id'],g['version']))
 result=search_frozen_knowledge({'assets':assets,'sha256':'TEST_ONLY'},'finance');assert len(result['matches'])==4
 assert any(m['source']['kind']=='knowledge' and m['source']['row']==2 for m in result['matches'])
 assert result['searchedRecordCount']==2
