"""TEST_ONLY fixtures verify contracts; actual browser/model evidence is collected separately."""
import copy,json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from integration_mvp.app import create_app
from integration_mvp.store import Store,MVPError
from integration_mvp.runtime import Engine
from integration_mvp.design_seeds import fixtures,preview_answer
from integration_mvp.reusable_assets import AssetRegistry
from integration_mvp.plugin_workflows import PluginCoordinator

@pytest.fixture
def prepared(tmp_path):
    store=Store(tmp_path/'fixture');registry=AssetRegistry(store);registry.seed()
    for kind in ['design-template','plugin-workflow']:
        for a in store.list_assets(kind):store.set_asset_status(kind,a['id'],a['version'],'AVAILABLE')
    cred=store.put_credential('model-key',{'purpose':'model','allowedTarget':['https://api.deepseek.com'],'scope':'TEST_ONLY','expiryKnown':False},'TEST_ONLY_MODEL_KEY')
    store.put_asset('model','test-model',{'status':'AVAILABLE','baseUrl':'https://api.deepseek.com','model':'TEST_ONLY','credentialRef':{'id':cred['id'],'version':'1'},'parameters':{'max_tokens':8192}})
    store.put_workspace_policy('model',{'modelRef':{'id':'test-model','version':1},'responseFormat':'json_object','thinkingMode':'disabled','maxOutputTokens':8192})
    caller_key=store.put_credential('caller-key',{'purpose':'platform','allowedTarget':['https://124.221.210.78:9443'],'scope':'TEST_ONLY','expiryKnown':False},'TEST_ONLY_CALLER_KEY')
    grants={}
    for kind,ident,cfg in fixtures():grants.setdefault(kind,[]).append(ident)
    identity={'id':'fixture-caller','capabilities':['assets:read','workflows:execute','agent:chat/report'],'assetGrants':grants,'credentialRef':{'id':caller_key['id'],'version':'1'}}
    store.put_asset('caller',identity['id'],{'status':'AVAILABLE',**identity})
    yield store,registry,identity
    store.close()

def request(**fields):return {'requestId':'request-1','projectRef':'project-1','requirementRevision':1,'input':{'requirement':'合成业务台账，支持筛选和详情'},**fields}

def test_seed_shape_and_schema_preserve_legacy(prepared):
    store,registry,identity=prepared
    assert len([a for a in registry.catalog(identity) if a['kind']=='design-system'])==2
    assert len([a for a in registry.catalog(identity) if a['kind']=='design-template'])==3
    manifest=registry.bind({},identity);answer=preview_answer(manifest['designTemplate']['config'],manifest['designSystem']['config'])
    from integration_mvp.product_output import validate_answer,SCHEMAS
    assert validate_answer('demo',json.dumps(answer),SCHEMAS['demo'])==answer
    assert set(answer)=={'summary','files','smokeSteps'}

def test_catalog_keyset_walk_preserves_versions_and_does_not_include_full_content(prepared):
    store,registry,identity=prepared
    expected={(a['kind'],a['id'],a['version']) for a in registry.catalog(identity)}
    cursor='';found=set()
    while True:
        page=registry.catalog_page(2,cursor,include_history=True,identity=identity)
        assert len(page['items'])<=2
        for item in page['items']:
            key=(item['kind'],item['id'],item['version'])
            assert key not in found
            found.add(key)
            assert 'content' not in item and 'previews' not in item
        if not page['hasMore']:break
        cursor=page['nextCursor']
    assert found==expected
    first=registry.catalog_page(1,identity=identity)
    with pytest.raises(MVPError):registry.catalog_page(1,first['nextCursor'],q='changed',identity=identity)
    with pytest.raises(MVPError):registry.catalog_page(101)

def test_latest_catalog_never_destroys_older_versions_and_permissions_precede_results(prepared):
    store,registry,identity=prepared
    original=store.get_asset('design-system','uap-enterprise-slate','1')
    config=copy.deepcopy(original['config']);config['description']='TEST_ONLY updated asset'
    newer=registry.save('design-system',original['id'],config)
    page=registry.catalog_page(20,kind='design-system',identity=identity)
    assert [a['version'] for a in page['items'] if a['id']==original['id']]==[newer['version']]
    assert store.get_asset('design-system',original['id'],'1')['digest']==original['digest']
    denied=copy.deepcopy(identity);denied['assetGrants']['design-system']=[]
    assert registry.catalog_page(20,kind='design-system',identity=denied)['items']==[]

def test_binding_rejects_overrides_scope_lifecycle_and_digest_before_model(prepared):
    store,registry,identity=prepared
    for body in [{'designOverrides':{'admin':True}},{'designOverrides':{'density':'infinite'}},{'designSystemRef':{'id':'uap-enterprise-slate','version':'latest'}},{'designSystemRef':{'id':'uap-enterprise-slate','version':'1','sha256':'f'*64}}]:
        with pytest.raises(MVPError):registry.bind(body,identity)
    denied=copy.deepcopy(identity);denied['assetGrants']['design-system']=[]
    with pytest.raises(MVPError) as error:registry.bind({},denied)
    assert error.value.status==404
    store.set_asset_status('design-system','uap-enterprise-slate','1','DISABLED')
    with pytest.raises(MVPError) as error:registry.bind({},identity)
    assert error.value.code=='ASSET_NOT_AVAILABLE'
    assert not store.list_runs()

def test_published_content_immutable_and_new_version_does_not_rebind(prepared):
    store,registry,identity=prepared;before=registry.bind({},identity);old=store.get_asset('design-system','uap-enterprise-slate','1')
    new=copy.deepcopy(old['config']);new['tokens']['accent']='#4422aa';new['status']='AVAILABLE';updated=registry.save('design-system',old['id'],new)
    assert updated['version']=='2';assert registry.bind({},identity)['designSystem']['digest']==before['designSystem']['digest'];assert old['digest']==store.get_asset('design-system',old['id'],'1')['digest']

def test_catalog_preview_metadata_filters_each_combination(prepared):
    store,registry,identity=prepared;asset=store.get_asset('design-template','uap-ledger','1')
    store.put_workspace_policy('design-previews',{'items':[{'assetKind':'design-template','assetId':'uap-ledger','assetVersion':'1','assetDigest':asset['digest'],'designSystemRef':{'id':system},'designTemplateRef':{'id':'uap-ledger'},'runId':system} for system in ['uap-enterprise-slate','uap-editorial-jade']]})
    limited=copy.deepcopy(identity);limited['assetGrants']['design-system']=['uap-enterprise-slate'];item=next(a for a in registry.catalog(limited) if a['id']=='uap-ledger')
    assert [p['designSystemRef']['id'] for p in item['previews']]==['uap-enterprise-slate']

def test_conflicting_dependency_versions_rejected(prepared):
    store,registry,identity=prepared;skill=store.get_asset('skill','design-ia','1');new=copy.deepcopy(skill['config']);new['status']='AVAILABLE';registry.save('skill','design-ia',new)
    workflow=copy.deepcopy(store.get_asset('plugin-workflow','uap-web-demo','1')['config']);workflow['dependencies'].append({'kind':'skill','id':'design-ia','version':'2'});workflow['status']='AVAILABLE';version=registry.save('plugin-workflow','uap-web-demo',workflow)['version']
    with pytest.raises(MVPError) as error:registry.bind({'workflowRef':{'id':'uap-web-demo','version':version}},identity)
    assert error.value.code=='ASSET_DEPENDENCY_CONFLICT'

def test_transactional_stable_request_and_input_conflict(prepared):
    store,registry,identity=prepared;coordinator=PluginCoordinator(store,Engine(store))
    first,created=coordinator.reserve(request(),identity);second,_=coordinator.reserve(request(),identity)
    assert first['runId']==second['runId'];assert len(store.list_runs())==1
    with pytest.raises(MVPError) as error:coordinator.reserve(request(requirementRevision=2),identity)
    assert error.value.code=='REQUEST_ID_CONFLICT'
    with pytest.raises(MVPError):coordinator.owned(first['runId'],{**identity,'id':'someone-else'})

def test_racing_store_reservations_have_one_durable_run(prepared):
    store,_,_=prepared
    def reserve(_):return store.create_run({'executionKind':'TEST_ONLY'}, {},'owner',idempotency=('stable','digest'))['runId']
    with ThreadPoolExecutor(max_workers=6) as pool:ids=list(pool.map(reserve,range(12)))
    assert len(set(ids))==1;assert len(store.list_runs())==1

class BrowserFixture:
    def __init__(self,tmp_path,fail_first=False,unknown=False):self.path=tmp_path;self.calls=0;self.fail_first=fail_first;self.unknown=unknown
    async def check(self,run,attempt,answer,manifest):
        self.calls+=1
        if self.unknown:raise MVPError('BROWSER_RESULT_UNKNOWN','TEST_ONLY unknown render',503)
        directory=self.path/str(self.calls);directory.mkdir();quality={'status':'FAIL' if self.fail_first and self.calls==1 else 'PASS','checks':[{'name':'TEST_ONLY-renderer-fixture','status':'FAIL' if self.fail_first and self.calls==1 else 'PASS','source':'TEST_ONLY','location':'html','description':'Synthetic quality fixture; not a real browser proof'}]};(directory/'quality.json').write_text(json.dumps(quality));return quality,directory

@pytest.mark.asyncio
async def test_one_combined_repair_and_actual_artifact_checks(prepared,tmp_path):
    store,registry,identity=prepared;browser=BrowserFixture(tmp_path/'browser',fail_first=True);browser.path.mkdir();coordinator=PluginCoordinator(store,Engine(store),browser)
    run,_=coordinator.reserve(request(),identity);calls=[]
    async def generate(run,contract,attempt,failure):
        calls.append(attempt);m=run['binding']['reusableAssets'];return preview_answer(m['designTemplate']['config'],m['designSystem']['config'])
    coordinator.generate=generate;await coordinator.execute(run['runId']);done=store.get_run(run['runId'])
    assert done['status']=='SUCCEEDED';assert calls==[1,2];assert done['result']['repairBudget']['platformFormatOrDesignRepairs']==1
    artifacts=store.artifact_records(run['runId']);assert any(a['name']=='demo-source.zip' for a in artifacts)
    answer=next(a for a in artifacts if a['name']=='answer.json');Path(answer['path']).write_text('tampered')
    with pytest.raises(MVPError) as error:store.artifact(answer['artifactId'])
    assert error.value.code=='ARTIFACT_ORIGINAL_CHANGED'

@pytest.mark.asyncio
async def test_unknown_and_caller_owned_repair_never_regenerate(prepared,tmp_path):
    store,registry,identity=prepared;browser=BrowserFixture(tmp_path/'browser',unknown=True);browser.path.mkdir();coordinator=PluginCoordinator(store,Engine(store),browser);calls=[]
    async def generate(run,contract,attempt,failure):
        calls.append(attempt);m=run['binding']['reusableAssets'];return preview_answer(m['designTemplate']['config'],m['designSystem']['config'])
    coordinator.generate=generate;run,_=coordinator.reserve(request(repairPolicy={'owner':'caller','total':1,'used':0}),identity);await coordinator.execute(run['runId']);assert store.get_run(run['runId'])['status']=='UNKNOWN';assert calls==[1]
    same,_=coordinator.reserve(request(repairPolicy={'owner':'caller','total':1,'used':0}),identity);assert same['runId']==run['runId'];assert calls==[1]

@pytest.mark.asyncio
async def test_recheck_uses_original_artifact_in_validation_child_run(prepared,tmp_path):
    store,registry,identity=prepared;browser=BrowserFixture(tmp_path/'browser');browser.path.mkdir();coordinator=PluginCoordinator(store,Engine(store),browser)
    async def generate(run,contract,attempt,failure):
        m=run['binding']['reusableAssets'];return preview_answer(m['designTemplate']['config'],m['designSystem']['config'])
    coordinator.generate=generate;run,_=coordinator.reserve(request(),identity);await coordinator.execute(run['runId']);original=copy.deepcopy(store.get_run(run['runId']));child=await coordinator.recheck(run['runId']);assert child['status']=='SUCCEEDED';assert child['runId']!=run['runId'];assert child['result']['newModelCall'] is False;assert store.get_run(run['runId'])==original
    again=await coordinator.recheck(run['runId']);assert again['runId']==child['runId'];assert browser.calls==2

@pytest.mark.asyncio
async def test_model_timeout_does_not_consume_repair_or_repost(prepared,tmp_path):
    store,registry,identity=prepared;coordinator=PluginCoordinator(store,Engine(store));calls=[]
    async def generate(*args):calls.append('attempt');raise MVPError('MODEL_TIMEOUT','TEST_ONLY post-dispatch timeout',504)
    coordinator.generate=generate;run,_=coordinator.reserve(request(),identity);await coordinator.execute(run['runId']);result=store.get_run(run['runId']);assert result['status']=='UNKNOWN';assert len(calls)==1;assert result['result']['repairBudget']['platformFormatOrDesignRepairs']==0
    same,_=coordinator.reserve(request(),identity);assert same['runId']==run['runId'];assert len(calls)==1
    assert all(s['status']!='STARTED' for s in store.spans(run['runId']))

def test_http_paths_capabilities_and_openapi(tmp_path):
    app=create_app(tmp_path/'http','A'*40);store=app.state.store;registry=AssetRegistry(store);registry.seed()
    for kind in ['design-template','plugin-workflow']:
        for asset in store.list_assets(kind):store.set_asset_status(kind,asset['id'],asset['version'],'AVAILABLE')
    secret='TEST_ONLY_NEW_CALLER_ACCESS_TOKEN';cred=store.put_credential('caller',{'purpose':'platform','allowedTarget':['http://testserver'],'scope':'TEST_ONLY','expiryKnown':False},secret)
    grants={}
    for kind,ident,cfg in fixtures():grants.setdefault(kind,[]).append(ident)
    store.put_asset('caller','qa',{'status':'AVAILABLE','capabilities':['assets:read','workflows:execute','agent:chat/report'],'agents':[],'credentialRef':{'id':cred['id'],'version':'1'},'assetGrants':grants})
    with TestClient(app) as client:
        headers={'Authorization':'Bearer '+secret}
        assert client.get('/api/open/v1/design/assets').status_code==401
        response=client.get('/api/open/v1/design/assets',headers=headers);assert response.status_code==200 and len(response.json()['items'])==12
        schema=client.get('/api/open/v1/design/openapi.json',headers=headers).json();assert '/api/open/v1/design/workflows/execute' in schema['paths'];assert schema['paths']['/api/open/v1/design/workflows/execute']['post']['requestBody']['content']['application/json']['schema']['additionalProperties'] is False
        capabilities=client.get('/api/open/v1/design/capabilities',headers=headers).json();assert 'PPTX' in capabilities['assetSchemas']['formats']
        fixed=client.post('/api/open/v1/design/bindings/validate',headers=headers,json={'references':[{'kind':'skill','id':'design-ia','version':'1'}],'consumerRef':'TEST_ONLY-direct-agent'});assert fixed.status_code==200
        assert fixed.json()['bindingManifest']['schemaVersion']=='uap-generic-binding/v1';assert fixed.json()['modelCallPerformed'] is False
        assert client.post('/api/open/v1/design/bindings/validate',headers=headers,json={'designOverrides':{'roles':['ADMIN']}}).status_code==422
        run=store.create_run({'executionKind':'plugin-workflow'},{'reusableAssets':registry.bind({},{'assetGrants':grants})},'qa');span=store.start_span(run['runId'],'test-fixture',{});file=Path(run['outputDir'])/'quality.json';raw=b'{\n  "exact": true\n}\n';file.write_bytes(raw);artifact=store.register_artifact(run['runId'],span,file)
        download=client.get('/api/open/v1/design/artifacts/'+artifact['artifactId'],headers=headers);assert download.status_code==200;assert download.content==raw;assert download.headers['content-type']=='application/octet-stream'
        file.write_bytes(b'TEST_ONLY tampered artifact');changed=client.get('/api/open/v1/design/artifacts/'+artifact['artifactId'],headers=headers);assert changed.status_code==409 and changed.json()['code']=='ARTIFACT_ORIGINAL_CHANGED'
        file.unlink();missing=client.get('/api/open/v1/design/artifacts/'+artifact['artifactId'],headers=headers);assert missing.status_code in {404,409} and missing.json()['code']=='ARTIFACT_MISSING'
    store.close()


def generic_fixture(kind,media):
    from integration_mvp.generic_assets import SCHEMA_VERSION
    common={'assetSchema':SCHEMA_VERSION,'status':'AVAILABLE','name':'TEST_ONLY '+media,
        'description':'Schema and binding fixture; no real office source or preview claimed',
        'owner':'TEST_ONLY','source':{'type':'TEST_ONLY_STRUCTURE','license':{'status':'TEST_ONLY'}},
        'formats':[media],'scope':['TEST_ONLY_SCHEMA_BINDING'],'dependencies':[]}
    if kind=='design-template':
        common.update(inputStructure={'type':'schema-fixture','layout':'title/body'},placeholders=['title'],
            mutableRegions=['body'],examples=[{'title':'TEST_ONLY'}],builtInDesign={'style':'fixture'},
            compatibility={'formats':[media]},overridePolicy={'allowed':['title'],'conflicts':'reject'})
    elif kind=='design-system':
        common.update(instructions='标题与正文层级清晰；留白按媒介调整。',rules=[{'id':'hierarchy','guidance':'标题高于正文','evaluation':'MANUAL'}])
    return common


@pytest.mark.parametrize('media',['HTML','PPTX','XLSX'])
def test_generic_002_medium_specific_schema_reports_missing_executors(prepared,media):
    store,registry,identity=prepared;ident='TEST_ONLY-template-'+media
    asset=registry.save('design-template',ident,generic_fixture('design-template',media))
    manifest=registry.bind_references({'references':[{'kind':'design-template','id':ident,'version':asset['version']}],'artifactFormat':media})
    ready=manifest['capabilities'][0]['executionReadiness']
    assert ready['status']=='NOT_INSTALLED';assert 'executor:'+media.lower() in ready['missingDependencies']
    assert manifest['toolExecuted'] is False and manifest['resultChecked'] is False
    assert not asset['previews'];assert store.list_runs()==[]


@pytest.mark.asyncio
async def test_generic_001_003_004_direct_agents_share_fixed_skill_and_separate_evidence(prepared,monkeypatch,record_property):
    store,registry,identity=prepared;engine=Engine(store)
    store.set_asset_status('plugin-workflow','uap-web-demo','1','DISABLED')
    guide=registry.save('design-system','TEST_ONLY-ppt-guide',generic_fixture('design-system','PPTX'))
    async def fixture_model(run,model,messages,definitions,round_no,parent,limits):
        assert not definitions
        span=store.start_span(run['runId'],'model',{'classification':'TEST_ONLY_MODEL_FIXTURE'},parent_span_id=parent)
        store.finish_span(run['runId'],span,'SUCCEEDED',output={'classification':'TEST_ONLY_MODEL_FIXTURE'})
        return {'message':{'content':'TEST_ONLY fixture response; no browser or external operation executed'}},span
    monkeypatch.setattr(engine,'_model',fixture_model);bindings=[];runs=[]
    for name in ['TEST_ONLY-agent-a','TEST_ONLY-agent-b']:
        store.put_asset('agent',name,{'name':name,'status':'AVAILABLE','model':{'id':'test-model','version':'1'},
            'skills':[{'id':'design-ia','version':'1'}],'completionPolicy':{},
            'assetRefs':[{'kind':'design-system','id':guide['id'],'version':guide['version']}]})
        binding=engine.resolve_binding(name);bindings.append(binding)
        run=store.create_run({'question':'TEST_ONLY direct Skill usage'},binding,'TEST_ONLY');runs.append(run)
        await engine.execute(run['runId'])
        events=store.events(run['runId'])
        assert any(e['eventType']=='SKILL_INSTRUCTIONS_INJECTED' for e in events)
        assert any(e['eventType']=='REUSABLE_ASSET_CONTEXT_LOADED' for e in events)
        assert not store.get_run(run['runId'])['result'].get('executedCapabilities')
        assert binding['reusableAssets']['knowledgeSources']==[]
    a=bindings[0]['reusableAssets'];b=bindings[1]['reusableAssets']
    assert a['consumerRef']!=b['consumerRef'] and runs[0]['runId']!=runs[1]['runId']
    assert [(x['kind'],x['id'],x['version'],x['digest']) for x in a['assets']]==[(x['kind'],x['id'],x['version'],x['digest']) for x in b['assets']]
    assert len(store.list_assets('skill'))==6
    record_property('classification','TEST_ONLY_MODEL_FIXTURE; actual Engine/Store binding and events, zero vendor calls')
    record_property('runs',json.dumps([{'runId':r['runId'],'status':store.get_run(r['runId'])['status'],'bindingSha256':b['reusableAssets']['sha256']} for r,b in zip(runs,bindings)]))


def test_generic_005_permission_and_medium_conflict_before_side_effects(prepared):
    store,registry,identity=prepared;asset=registry.save('design-template','TEST_ONLY-xlsx',generic_fixture('design-template','XLSX'))
    ref={'kind':'design-template','id':asset['id'],'version':asset['version']}
    with pytest.raises(MVPError) as denied:registry.bind_references({'references':[ref]},identity)
    assert denied.value.status==404
    with pytest.raises(MVPError) as incompatible:registry.bind_references({'references':[ref],'artifactFormat':'HTML'})
    assert incompatible.value.code=='ASSET_MEDIA_INCOMPATIBLE'
    with pytest.raises(MVPError) as wrong_workflow:registry.bind({'designTemplateRef':{'id':asset['id'],'version':asset['version']}})
    assert wrong_workflow.value.code=='ASSET_MEDIA_INCOMPATIBLE';assert store.list_runs()==[]


def test_generic_006_preserves_web_default_bindings_and_legacy_answer(prepared):
    store,registry,identity=prepared
    from integration_mvp.product_output import SCHEMAS
    assert SCHEMAS['demo']['additionalProperties'] is False
    assert set(SCHEMAS['demo']['properties'])=={'summary','files','smokeSteps'}
    before=registry.bind({},identity)
    registry.save('design-system','TEST_ONLY-non-css',generic_fixture('design-system','PPTX'))
    after=registry.bind({},identity)
    assert before['sha256']==after['sha256']
    assert before['designTemplate']['id']=='uap-ledger'
