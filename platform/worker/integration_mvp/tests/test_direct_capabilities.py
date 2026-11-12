import copy,pytest
from integration_mvp.tests.test_design_plugin import prepared
from integration_mvp.plugin_workflows import PluginCoordinator
from integration_mvp.direct_capabilities import DirectCapabilities
from integration_mvp.runtime import Engine
from integration_mvp.store import MVPError

def test_direct_skill_does_not_depend_on_unrelated_plugin(prepared):
    store,registry,identity=prepared;store.set_asset_status('plugin-workflow','uap-web-demo','1','DISABLED')
    direct=DirectCapabilities(PluginCoordinator(store,Engine(store)))
    body={'requestId':'direct-1','projectRef':'fixture-project','skillRef':{'id':'design-ia','version':'1'},'input':{'question':'整理合成台账字段'}}
    run,created=direct.reserve(body,identity);assert created
    assert run['binding']['agentRuntime']['id'].startswith('deepseek-harness@')
    assert all(a['kind']!='plugin-workflow' for a in run['binding']['reusableAssets']['assets'])
    again,created=direct.reserve(body,identity);assert not created and again['runId']==run['runId']
    with pytest.raises(MVPError) as conflict:direct.reserve({**body,'input':{'question':'changed'}},identity)
    assert conflict.value.code=='REQUEST_ID_CONFLICT'
    denied=copy.deepcopy(identity);denied['assetGrants']['skill']=[]
    with pytest.raises(MVPError):direct.reserve({**body,'requestId':'denied'},denied)

def test_direct_browser_requires_authorized_original_before_model(prepared):
    store,registry,identity=prepared;direct=DirectCapabilities(PluginCoordinator(store,Engine(store)))
    with pytest.raises(MVPError) as failure:direct.reserve({'requestId':'browser-1','projectRef':'fixture','skillRef':{'id':'demo-browser','version':'1'},'input':{'question':'检查'}},identity)
    assert failure.value.code=='SOURCE_ARTIFACT_REQUIRED' and not store.list_runs()
