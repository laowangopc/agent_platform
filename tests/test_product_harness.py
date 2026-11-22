"""Actual locked Harness with TEST_ONLY model replies; legacy output/ownership stays platform governed."""
import json,os,sys
from pathlib import Path
import httpx,pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from test_product_output import setup,demo
from legacy.product_studio_bootstrap import install_product_assets
from integration_mvp.network import Route

@pytest.mark.asyncio
@pytest.mark.parametrize('mode,agent,value',[
 ('chat','product-research-agent','合成客户回访需求：保持同一项目和前轮约束。'),
 ('requirements','product-requirements-agent',{'requirement':'合成回访台账，查询和详情。','summary':'TEST_ONLY完整需求'}),
 ('demo','product-demo-agent',demo()),
 ('materials','product-materials-agent',{'format':'document','title':'合成需求简报','summary':'TEST_ONLY材料','sections':[{'heading':'范围','paragraphs':['仅供技术验证。']}]})])
@pytest.mark.skipif(not os.getenv('UAP_HARNESS_NODE'),reason='Locked native Harness SDK required; no simulated native runtime')
async def test_native_product_agent_preserves_contract(tmp_path,monkeypatch,mode,agent,value):
 store,engine=setup(tmp_path);install_product_assets(store,{'productStudio':{'harnessRuntime':'deepseek-harness'}})
 captured=[]
 async def fixture(method,url,headers,**kw):
  captured.append(kw['payload']);assert not kw['payload'].get('tools')
  answer=value if mode=='chat' else json.dumps(value,ensure_ascii=False)
  body={'id':'TEST_ONLY_PROVIDER','model':'TEST_ONLY_NATIVE','choices':[{'message':{'role':'assistant','content':answer},'finish_reason':'stop'}],
        'usage':{'prompt_tokens':30,'completion_tokens':30,'total_tokens':60}}
  response=httpx.Response(200,json=body,request=httpx.Request('POST',url));return response,response.content
 monkeypatch.setattr(engine,'_request',fixture);monkeypatch.setattr('integration_mvp.runtime.resolve_route',lambda *a,**k:Route({'routeMode':'TEST_ONLY','directFallback':False}))
 question='TEST_ONLY follow-up'
 if mode=='materials':question+='\n项目输入（JSON）：'+json.dumps({'format':'document'})
 binding=engine.resolve_binding(agent);run=store.create_run({'question':question,'history':[{'role':'user','content':'前轮项目代号 HX73'}]},binding,'TEST_ONLY')
 finished=await engine.execute(run['runId']);assert finished['status']=='SUCCEEDED',finished.get('error')
 assert binding['agentRuntime']['nativeSkillRegistry'] and len(captured)==1
 assert 'HX73' in json.dumps(captured,ensure_ascii=False)
 assert any(e['eventType']=='skill.native.loaded' for e in store.events(run['runId']))
 if mode!='chat':assert store.artifact_records(run['runId'])
 assert finished['result']['toolCalls']==0
 store.close()
