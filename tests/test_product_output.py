"""TEST_ONLY contract tests; fixture responses never claim real-model generation."""
import io
import json
from pathlib import Path
import sys
import zipfile
import httpx
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from integration_mvp.store import Store,MVPError
from integration_mvp.runtime import Engine
from integration_mvp.product_output import SCHEMAS,validate_answer
from legacy.product_studio_bootstrap import install_product_assets

def demo():
    return {'summary':'TEST_ONLY 回访演示','files':[{'path':'index.html','encoding':'utf8',
      'content':'<!doctype html><meta charset="utf-8"><p>合成演示</p><input id="name"><button id="add">新增</button><ul id="list"></ul><script>document.querySelector("#add").onclick=()=>{const x=document.createElement("li");x.textContent=document.querySelector("#name").value;document.querySelector("#list").append(x);}</script>'}],
      'smokeSteps':[{'action':'fill','selector':'#name','value':'测试甲'},{'action':'click','selector':'#add'},
                    {'action':'assertText','selector':'#list','value':'测试甲'}]}

def setup(tmp_path):
    store=Store(tmp_path/'runtime')
    store.put_credential('model-key',{'purpose':'model','allowedTarget':'https://api.deepseek.com','environment':'TEST_ONLY','expiryKnown':False},'TEST_ONLY_secret_not_real')
    store.put_asset('model','generic-model',{'baseUrl':'https://api.deepseek.com','model':'deepseek-flash','credentialRef':{'id':'model-key','version':'1'}})
    store.set_asset_status('model','generic-model','1','AVAILABLE')
    install_product_assets(store,{})
    return store,Engine(store)

@pytest.mark.parametrize('change,code',[
    (lambda d:d['files'][0].update(path='../index.html'),'DEMO_PATH_INVALID'),
    (lambda d:d['files'][0].update(content='<iframe src="remote.html"></iframe>'),'DEMO_ACTIVE_CONTENT'),
    (lambda d:d['files'][0].update(content='<script>fetch("https://bad.test")</script>'),'DEMO_NETWORK_OR_DYNAMIC_CODE'),
    (lambda d:d['files'][0].update(content='<script src="missing.js"></script>'),'DEMO_RESOURCE_MISSING'),
    (lambda d:d.update(smokeSteps=[{'action':'click','selector':'#add'}]*3),'DEMO_SMOKE_ASSERTION_REQUIRED'),
    (lambda d:d['smokeSteps'][-1].update(action='assertCount',value=True),'DEMO_SMOKE_INVALID'),
])
def test_reject_unsafe_or_incomplete_demo(change,code):
    value=demo();change(value)
    with pytest.raises(MVPError) as exc:validate_answer('demo',json.dumps(value),SCHEMAS['demo'])
    assert exc.value.code==code

@pytest.mark.asyncio
async def test_actual_validation_seals_caller_owned_files_without_model_tool_claim(tmp_path):
    store,engine=setup(tmp_path)
    # Fixture only removes the network dependency; full provider parsing and output runtime execute.
    async def boundary(method,url,headers,**kwargs):
        assert url=='https://api.deepseek.com/chat/completions'
        assert not kwargs['payload'].get('tools')
        body={'model':'TEST_ONLY-fixture','choices':[{'message':{'role':'assistant','content':json.dumps(demo(),ensure_ascii=False)},'finish_reason':'stop'}],
              'usage':{'prompt_tokens':300,'completion_tokens':300,'total_tokens':600}}
        r=httpx.Response(200,json=body,request=httpx.Request('POST',url));return r,r.content
    # Explicit local test routing only; real deployed routes retain required proxy behavior.
    from integration_mvp.network import Route
    from unittest.mock import patch
    engine._request=boundary
    with patch('integration_mvp.runtime.resolve_route',return_value=Route({'routeMode':'TEST_ONLY','directFallback':False})):
        binding=engine.resolve_binding('product-demo-agent')
        run=store.create_run({'question':'TEST_ONLY 输出完整回访Demo'},binding,'TEST_ONLY-product-studio')
        result=await engine.execute(run['runId'])
    assert result['status']=='SUCCEEDED',result.get('error')
    artifacts=store.artifacts(run['runId']);assert len(artifacts)==2
    zip_item=next(a for a in artifacts if a['name']=='demo.zip')
    with zipfile.ZipFile(zip_item['path']) as package:assert package.namelist()==['index.html']
    events=store.events(run['runId'])
    assert any(e['eventType']=='SKILL_INSTRUCTIONS_INJECTED' for e in events)
    tool_starts=[e for e in events if e['stage']=='tool' and e['eventType']=='STARTED']
    assert len(tool_starts)==1 and tool_starts[0]['callerType']=='platform'
    assert result['result']['toolCalls']==0
    store.close()

@pytest.mark.asyncio
async def test_missing_proxy_is_explicit_and_no_request_is_dispatched(tmp_path):
    store,engine=setup(tmp_path)
    async def forbidden(*args,**kwargs):raise AssertionError('External request must not dispatch without proxy')
    engine._request=forbidden
    binding=engine.resolve_binding('product-research-agent')
    run=store.create_run({'question':'真实模型路径但缺代理；测试不能冒称真实模型成功'},binding,'TEST_ONLY-product-studio')
    result=await engine.execute(run['runId'])
    assert result['status']=='FAILED' and result['error']['code']=='NETWORK_PROXY_REQUIRED'
    assert not store.artifacts(run['runId'])
    store.close()

@pytest.mark.asyncio
@pytest.mark.parametrize('finish,answer,code',[
    ('length','{"files":','MODEL_OUTPUT_INCOMPLETE'),
    ('stop','```json\n{}\n```','OUTPUT_JSON_INVALID'),
    ('stop','{}','OUTPUT_SCHEMA_INVALID'),
    ('stop','','MODEL_OUTPUT_EMPTY')])
async def test_provider_and_output_failures_remain_failures(tmp_path,finish,answer,code):
    store,engine=setup(tmp_path)
    async def boundary(method,url,headers,**kwargs):
        r=httpx.Response(200,json={'choices':[{'message':{'role':'assistant','content':answer},'finish_reason':finish}],
            'usage':{'prompt_tokens':1,'completion_tokens':1,'total_tokens':2}},request=httpx.Request('POST',url));return r,r.content
    engine._request=boundary
    from integration_mvp.network import Route
    from unittest.mock import patch
    with patch('integration_mvp.runtime.resolve_route',return_value=Route({'routeMode':'TEST_ONLY'})):
        run=store.create_run({'question':'TEST_ONLY 故障注入'},engine.resolve_binding('product-demo-agent'),'TEST_ONLY-product-studio')
        result=await engine.execute(run['runId'])
    assert result['status']=='FAILED' and result['error']['code']==code
    assert not store.artifacts(run['runId'])
    store.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('corrected',[True,False])
@pytest.mark.parametrize('fault',['invalid-json','extra-type'])
async def test_material_json_repair_is_bounded_in_same_run_and_retains_provider_evidence(tmp_path,corrected,fault):
    store,engine=setup(tmp_path)
    valid={'format':'document','title':'TEST_ONLY 需求说明','summary':'合成输入，用于验证格式纠正。',
           'sections':[{'heading':'目标','paragraphs':['搜索和状态筛选，保留原始业务要求。']}]}
    malformed=json.dumps(valid,ensure_ascii=False).replace('。"]','。"') if fault=='invalid-json' else json.dumps({**valid,'type':'document'},ensure_ascii=False)
    calls=[]
    async def boundary(method,url,headers,**kwargs):
        calls.append(kwargs['payload'])
        answer=json.dumps(valid,ensure_ascii=False) if corrected and len(calls)==2 else malformed
        response=httpx.Response(200,json={'model':'TEST_ONLY_format_fixture','choices':[{'message':{'role':'assistant','content':answer},'finish_reason':'stop'}],
            'usage':{'prompt_tokens':100,'completion_tokens':100,'total_tokens':200}},request=httpx.Request('POST',url))
        return response,response.content
    engine._request=boundary
    from integration_mvp.network import Route
    from unittest.mock import patch
    with patch('integration_mvp.runtime.resolve_route',return_value=Route({'routeMode':'TEST_ONLY'})):
        question='项目输入（JSON）：\n'+json.dumps({'format':'document','requirement':'TEST_ONLY 搜索和状态筛选。'},ensure_ascii=False)
        run=store.create_run({'question':question},engine.resolve_binding('product-materials-agent'),'TEST_ONLY-product-studio')
        result=await engine.execute(run['runId'])
    assert len(calls)==2
    correction=calls[1]['messages'][-1]['content']
    if fault=='extra-type':assert 'additionalProperties' in correction and 'type' in correction
    else:assert '第' in correction and '列' in correction
    assert result['status']==('SUCCEEDED' if corrected else 'FAILED'),result.get('error')
    events=store.events(run['runId'])
    assert len([event for event in events if event['eventType']=='OUTPUT_FORMAT_REPAIR_REQUESTED'])==1
    providers=[event for event in events if event['eventType']=='PROVIDER_RESPONSE']
    assert len(providers)==2
    assert providers[0]['data']['response']['choices'][0]['message']['content']==malformed
    if corrected:
        assert any(item['name']=='material.docx' for item in store.artifacts(run['runId']))
        assert json.loads(result['result']['answer'])==valid
    else:
        assert result['error']['code']==('OUTPUT_JSON_INVALID' if fault=='invalid-json' else 'OUTPUT_SCHEMA_INVALID')
        assert not store.artifacts(run['runId'])
    store.close()
