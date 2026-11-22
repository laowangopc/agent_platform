"""TEST_ONLY contract fixtures; real cloud render/model results are recorded separately."""
from pathlib import Path
import copy,json,hashlib,shutil,subprocess
import pytest
from integration_mvp.store import Store,MVPError
from integration_mvp.reusable_assets import AssetRegistry
from integration_mvp.controlled_resources import ControlledCapabilities,validate_input,TOOLS,RUNTIME_ID
from integration_mvp.generic_assets import validate_generic,readiness
from integration_mvp.runtime import Engine
from integration_mvp.plugin_workflows import PluginCoordinator

def bundle():return json.loads((Path(__file__).resolve().parents[4]/'resources/curated-20261106/ASSETS.json').read_text(encoding='utf-8'))['items']

def test_curated_resources_are_distinct_typed_and_schema_valid(tmp_path):
 store=Store(tmp_path/'store');registry=AssetRegistry(store);items=bundle();ids=set()
 for item in items:
  key=(item['kind'],item['id']);assert key not in ids;ids.add(key);validate_generic(item['kind'],item['config']);registry.save(item['kind'],item['id'],item['config'])
 assert len(ids)==48
 assert sum(i['kind']=='design-template' and i['id'].startswith('qingjian-') for i in items)==6
 assert not any(i['config'].get('defaultRequired') is True for i in items if i['kind']=='plugin-workflow')
 assert len(registry.catalog())==48
 store.close()

def test_worker_bridge_admits_exact_fixed_library_route_without_admitting_unknown_suffixes():
 from uap_worker.workbench import OPEN
 path='/api/open/v1/design/assets/design-template/qingjian-list/1/files/qingjian-source'
 assert OPEN.fullmatch(path)
 for changed in [path+'/extra',path.replace('/1/','/latest/'),path.replace('/files/qingjian-source','/files'),path.replace('/files/qingjian-source','/private/key')]:assert not OPEN.fullmatch(changed)

def test_native_tool_mount_preserves_full_nested_json_schema():
 node=shutil.which('node')
 if not node:pytest.skip('Node runtime required')
 adapter=(Path(__file__).resolve().parents[3]/'collaboration/controlled-capabilities.mjs').as_uri()
 schemas=[ControlledCapabilities.tool_schema(ident) for ident in TOOLS]
 names=[ControlledCapabilities.tool_name(ident) for ident in TOOLS]
 script="""
import {mountControlledTools} from ADAPTER;
const schemas=[...SCHEMAS,{type:'object',properties:{},additionalProperties:false}];
const names=NAMES;
const definitions=[];
const dispose=mountControlledTools({tools:{register(d){definitions.push(d);return ()=>{};}}},schemas.map((inputSchema,i)=>({id:'fixture.'+i,name:names[i]||'uap_fixture_empty',description:'TEST_ONLY',inputSchema})),()=>{});
console.log(JSON.stringify(definitions.map(d=>d.parameters)));dispose();
""".replace('ADAPTER',json.dumps(adapter)).replace('SCHEMAS',json.dumps(schemas)).replace('NAMES',json.dumps(names))
 result=subprocess.run([node,'--input-type=module','-e',script],capture_output=True,text=True,check=True)
 assert json.loads(result.stdout)==[*schemas,{'type':'object','properties':{},'additionalProperties':False}]

def test_ppt_layout_preserves_long_content_with_bounded_continuation_pages():
 import importlib.util
 path=Path(__file__).resolve().parents[4]/'legacy/resource_layouts.py';spec=importlib.util.spec_from_file_location('resource_layouts',path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
 slide={'title':'较长的中文标题'*12,'bullets':['第'+str(i)+'项正文内容'*40 for i in range(5)]};pages=module.presentation_pages({'slides':[slide]})
 assert len(pages)>1 and ''.join(row for page in pages for row in page['rows'])==''.join(slide['bullets'])
 assert all(page['bodyTop']+(len(page['rows'])-1)*44<=638 for page in pages)
 assert all(''.join(page['titleLines'])==slide['title'] for page in pages)

def test_template_fill_preserves_source_zip_metadata_and_every_unchanged_part(tmp_path):
 import importlib.util,zipfile
 path=Path(__file__).resolve().parents[4]/'legacy/resource_templates.py';spec=importlib.util.spec_from_file_location('resource_templates',path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
 original=tmp_path/'source.pptx';target=tmp_path/'filled.pptx'
 files={'[Content_Types].xml':b'<Types/>','ppt/slides/slide1.xml':b'<root xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:t>TEST_ONLY</a:t></root>','ppt/media/image.bin':b'unchanged binary input'}
 with zipfile.ZipFile(original,'w') as archive:
  for name,raw in files.items():archive.writestr(name,raw)
 digest=hashlib.sha256(original.read_bytes()).hexdigest();evidence=module.fill_native_template(original,target,[{'old':'TEST_ONLY','new':'test replacement with different length'}])
 assert hashlib.sha256(original.read_bytes()).hexdigest()==digest
 with zipfile.ZipFile(target) as archive:
  assert archive.testzip() is None
  for name in ['[Content_Types].xml','ppt/media/image.bin']:assert archive.read(name)==files[name]
 assert evidence['unchangedPartsVerified']==2 and evidence['modifiedSlides']==['ppt/slides/slide1.xml']

@pytest.mark.asyncio
async def test_actual_store_seals_controlled_receipt_and_never_recreates_a_finished_run(tmp_path,monkeypatch):
 from integration_mvp import controlled_resources
 store=Store(tmp_path/'store');registry=AssetRegistry(store)
 for item in bundle():registry.save(item['kind'],item['id'],item['config'])
 credential=store.put_credential('fixture',{'purpose':'model','allowedTarget':['https://api.deepseek.com'],'scope':'TEST_ONLY','expiryKnown':False},'TEST_ONLY_NOT_REAL')
 store.put_asset('model','fixture',{'status':'AVAILABLE','protocol':'chat-completions','baseUrl':'https://api.deepseek.com','model':'TEST_ONLY','credentialRef':{'id':credential['id'],'version':'1'}})
 store.put_workspace_policy('model',{'modelRef':{'id':'fixture','version':'1'},'responseFormat':'json_object','thinkingMode':'disabled','maxOutputTokens':8192})
 monkeypatch.setattr(controlled_resources,'runtime_status',lambda:{'runtimeId':RUNTIME_ID,'status':'INSTALLED','tools':list(TOOLS)})
 jobs=tmp_path/'jobs';monkeypatch.setenv('UAP_RESOURCE_JOBS',str(jobs));monkeypatch.setenv('UAP_RESOURCE_BROKER_TOKEN','TEST_ONLY');calls=[]
 class FixtureBroker:
  def __init__(self,**kwargs):pass
  async def __aenter__(self):return self
  async def __aexit__(self,*args):pass
  async def post(self,url,*,json,headers):
   folder=jobs/json['jobId'];job=__import__('json').loads((folder/'job.json').read_text());calls.append(job)
   raw=b'{"classification":"TEST_ONLY","qualityStatus":"PASS"}';(folder/'output').mkdir();(folder/'output/quality.json').write_bytes(raw)
   receipt={'runId':job['runId'],'qualityStatus':'PASS','files':[{'path':'quality.json','role':'QUALITY_REPORT','bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}]}
   (folder/'result.json').write_text(__import__('json').dumps(receipt))
   return controlled_resources.httpx.Response(200,json={'status':'COMPLETED'},request=controlled_resources.httpx.Request('POST',url))
 monkeypatch.setattr(controlled_resources.httpx,'AsyncClient',FixtureBroker)
 identity={'id':'TEST_ONLY_MANAGER','_management':True,'capabilities':['workflows:execute'],'assetGrants':{i['kind']:[j['id'] for j in bundle() if j['kind']==i['kind']] for i in bundle()}}
 body={'requestId':'TEST_ONLY_SEALED_RECEIPT','projectRef':'test','skillRef':{'id':'fde-pdf','version':'1'},'executionMode':'tools','input':{'question':'fixture','toolInput':{'title':'测试','sections':[{'heading':'正文','paragraphs':['TEST_ONLY']} ]}}}
 executor=ControlledCapabilities(PluginCoordinator(store,Engine(store)));run,created=executor.reserve(body,identity,registry.resolve('skill',body['skillRef'],identity));assert created
 await executor.execute(run['runId']);result=store.get_run(run['runId'])
 assert result['status']=='SUCCEEDED',result.get('error')
 assert result['result']['qualityStatus']=='PASS' and not result['result']['guidanceLoaded']
 assert store.protocol_get('workspace_policy','controlled-result:'+run['runId'],identity['id'])['runId']==run['runId']
 assert len(store.artifact_records(run['runId']))==2
 await executor.execute(run['runId']);assert len(calls)==1
 store.close()

def test_registration_never_claims_a_tool_or_format_has_executed():
 for item in bundle():
  status=readiness(item['kind'],item['config'])
  assert status.get('checked') is False
  assert status.get('toolExecution','NOT_RUN')=='NOT_RUN'
 assert readiness('plugin-workflow',next(i['config'] for i in bundle() if i['id']=='fde-figma-optional'))['status']=='NOT_INSTALLED'

def test_imported_skills_pass_actual_engine_trust_and_adapter_admission():
 from integration_mvp.resource_limits import validate_execution_config
 for item in bundle():
  if item['kind']=='skill':assert validate_execution_config('skill',item['config'])['supported'],item['id']
 config=copy.deepcopy(next(i['config'] for i in bundle() if i['id']=='fde-pdf'));config['trusted']=False
 assert not validate_execution_config('skill',config)['supported']
 config['trusted']=True;config['execution']['tools']=['arbitrary.shell']
 assert not validate_execution_config('skill',config)['supported']

def test_controlled_resource_cannot_be_exposed_as_an_arbitrary_legacy_agent_tool(tmp_path):
 store=Store(tmp_path/'store');engine=Engine(store);skill=next(i for i in bundle() if i['id']=='fde-pdf');AssetRegistry(store).save('skill',skill['id'],skill['config']);asset=store.get_asset('skill',skill['id'],'1')
 binding={'agent':{'id':'other-agent'},'skills':{asset['id']:asset}}
 with pytest.raises(MVPError) as error:engine._tools(binding)
 assert error.value.code=='CONTROLLED_ENTRY_REQUIRED'
 binding['agent']['id']='uap-controlled-resource-executor';definitions,index=engine._tools(binding);assert not definitions and not index
 store.close()

def test_tool_schema_rejects_paths_commands_inline_keys_and_oversized_payload():
 for tool in TOOLS:
  with pytest.raises(MVPError):validate_input(tool,{'path':'/etc/passwd','command':'rm anything','apiKey':'TEST_ONLY'})
  with pytest.raises(MVPError):validate_input(tool,{'prompt':'x'*220000})
 with pytest.raises(MVPError):validate_input('document.pdf.create',{'title':'x','sections':[{'paragraphs':['missing heading']}]})
 with pytest.raises(MVPError):validate_input('presentation.ppt-master.create',{'title':'x','slides':[{'title':'slide','bullets':'wrong'}]})
 validate_input('document.pdf.create',{'title':'合成输入','sections':[{'heading':'正文','paragraphs':['TEST_ONLY']} ]})

def test_fixed_qingjian_style_compatibility_is_enforced_before_execution(tmp_path):
 store=Store(tmp_path/'store');registry=AssetRegistry(store)
 for item in bundle():registry.save(item['kind'],item['id'],item['config'])
 manifest=registry.bind_references({'references':[{'kind':'design-template','id':'qingjian-list','version':'1'},{'kind':'design-system','id':'qingjian-workbench','version':'1'}],'artifactFormat':'HTML'})
 assert manifest['guidanceLoaded'] is False and manifest['toolExecuted'] is False
 with pytest.raises(MVPError):registry.bind_references({'references':[{'kind':'design-template','id':'qingjian-list','version':'1'}],'artifactFormat':'PPTX'})
 with pytest.raises(MVPError):registry.resolve('design-template',{'id':'qingjian-list','version':'1','sha256':'0'*64})
 store.close()

def test_repeated_input_returns_original_run_and_changed_input_never_replays(tmp_path,monkeypatch):
 from integration_mvp import controlled_resources
 store=Store(tmp_path/'store');registry=AssetRegistry(store)
 for item in bundle():registry.save(item['kind'],item['id'],item['config'])
 monkeypatch.setattr(controlled_resources,'runtime_status',lambda:{'runtimeId':RUNTIME_ID,'status':'INSTALLED','tools':list(TOOLS)})
 # Only reserve is exercised. Do not require or contact a real supplier in a contract test.
 coordinator=PluginCoordinator(store,Engine(store));monkeypatch.setattr(coordinator.engine,'_freeze',lambda agent:{'agent':agent})
 store.put_workspace_policy('model',{'modelRef':{'id':'TEST_ONLY','version':'1'},'responseFormat':'json_object','thinkingMode':'disabled','maxOutputTokens':8192})
 grants={}
 for item in bundle():grants.setdefault(item['kind'],[]).append(item['id'])
 identity={'id':'TEST_ONLY_CALLER','capabilities':['workflows:execute'],'assetGrants':grants}
 body={'requestId':'TEST_ONLY_STABLE_REQUEST','projectRef':'test-project','skillRef':{'id':'fde-pdf','version':'1'},'executionMode':'tools','input':{'question':'测试制作','toolInput':{'title':'合成PDF','sections':[{'heading':'正文','paragraphs':['TEST_ONLY']} ]}}}
 executor=ControlledCapabilities(coordinator);skill=registry.resolve('skill',body['skillRef'],identity)
 one,created=executor.reserve(body,identity,skill);two,again=executor.reserve(body,identity,skill)
 assert created and not again and one['runId']==two['runId'] and len(store.list_runs())==1
 changed=copy.deepcopy(body);changed['input']['toolInput']['title']='different'
 with pytest.raises(MVPError) as error:executor.reserve(changed,identity,skill)
 assert error.value.code=='REQUEST_ID_CONFLICT'
 denied={**identity,'assetGrants':{}}
 with pytest.raises(MVPError):executor.reserve(body,denied,skill)
 store.close()
