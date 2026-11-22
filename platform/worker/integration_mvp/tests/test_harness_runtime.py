"""Native SDK execution with explicit TEST_ONLY model fixtures; live model evidence is separate."""
import asyncio,copy,json,os
from pathlib import Path
import pytest
from integration_mvp.store import Store,MVPError
from integration_mvp.runtime import Engine
from integration_mvp.reusable_assets import AssetRegistry
from integration_mvp.harness_runtime import HarnessExecutor,KNOWLEDGE_TOOL,HARNESS_PACKAGES,runtime_binding,search_frozen_knowledge

@pytest.fixture
def execution(tmp_path):
    store=Store(tmp_path/'store');registry=AssetRegistry(store);registry.seed()
    manifest={'assets':[store.get_asset('design-system','uap-enterprise-slate','1'),store.get_asset('skill','design-ia','1')],'sha256':'TEST_ONLY_BINDING'}
    credential=store.put_credential('fixture',{'purpose':'model','allowedTarget':['https://api.deepseek.com'],'scope':'TEST_ONLY','expiryKnown':False},'TEST_ONLY_NOT_REAL')
    model=store.put_asset('model','fixture',{'status':'AVAILABLE','protocol':'chat-completions','baseUrl':'https://api.deepseek.com','model':'TEST_ONLY','parameters':{'max_tokens':2048},'credentialRef':{'id':credential['id'],'version':'1'}})
    agent=store.put_asset('agent','fixture',{'status':'AVAILABLE','model':{'id':'fixture','version':'1'},'limits':{'maxRounds':4,'maxToolCalls':8}})
    run=store.create_run({'executionKind':'TEST_ONLY_NATIVE_HARNESS'},{'agent':agent,'model':model,'agentRuntime':runtime_binding(),'reusableAssets':manifest},'TEST_ONLY')
    store.update_run(run['runId'],status='RUNNING');span=store.start_span(run['runId'],'harness',{})
    yield store,Engine(store),store.get_run(run['runId']),span
    store.close()

def test_fixed_knowledge_retrieval_records_actual_source_and_chunk(execution):
    store,engine,run,span=execution
    result=search_frozen_knowledge(run['binding']['reusableAssets'],'颜色 tokens 设计')
    assert result['matches'] and result['method']=='lexical-fixed-asset-v1'
    assert all(m['source']['version']=='1' and len(m['source']['sha256'])==64 and len(m['chunkSha256'])==64 for m in result['matches'])
    assert result['externalKnowledgeBaseUsed'] is False

def test_task_bridge_never_installs_worker_process_signal_handlers():
    import signal,uvicorn
    from fastapi import FastAPI
    from integration_mvp.harness_runtime import TaskHTTPServer
    previous=signal.getsignal(signal.SIGTERM)
    server=TaskHTTPServer(uvicorn.Config(FastAPI(),log_level='error'))
    with server.capture_signals():assert signal.getsignal(signal.SIGTERM)==previous
    assert signal.getsignal(signal.SIGTERM)==previous

@pytest.mark.asyncio
async def test_missing_runtime_never_falls_back_to_python_agent(execution,monkeypatch):
    store,engine,run,span=execution;monkeypatch.delenv('UAP_HARNESS_NODE',raising=False)
    with pytest.raises(MVPError) as failure:
        await HarnessExecutor(store,engine).execute(run,parent_span=span,system_prompt='TEST_ONLY',question='TEST_ONLY',tools=[],invoke=None)
    assert failure.value.code=='HARNESS_NOT_CONFIGURED';assert not any(s['stage']=='model' for s in store.spans(run['runId']))

@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv('UAP_HARNESS_NODE'),reason='Native locked SDK environment required; no fixture simulates Harness itself')
async def test_actual_native_registry_agent_loop_and_controlled_tool(execution,monkeypatch,record_property):
    store,engine,run,span=execution;calls=[]
    async def fixture_model(run,model,messages,definitions,round_no,parent_span,limits):
        assert definitions[0]['function']['parameters']==KNOWLEDGE_TOOL['inputSchema']
        calls.append(copy.deepcopy(messages));model_span=store.start_span(run['runId'],'model',{'classification':'TEST_ONLY_MODEL_NATIVE_HARNESS'},parent_span_id=parent_span)
        if len(calls)==1:
            message={'role':'assistant','content':None,'tool_calls':[{'id':'fixture-search','type':'function','function':{'name':'uap_design_knowledge_search','arguments':json.dumps({'query':'颜色 tokens 设计'})}}]};finish='tool_calls'
        else:message={'role':'assistant','content':'TEST_ONLY actual native tool completed'};finish='stop'
        observed={'actualModel':'TEST_ONLY_MODEL','finishReason':finish,'usage':{'prompt_tokens':10,'completion_tokens':10,'total_tokens':20}}
        store.finish_span(run['runId'],model_span,'SUCCEEDED',output=observed)
        return {'message':message,'observed':observed},model_span
    monkeypatch.setattr(engine,'_model',fixture_model)
    async def invoke(ident,args,tool_span):
        assert ident=='design.knowledge.search'
        return search_frozen_knowledge(run['binding']['reusableAssets'],args['query'])
    result=await HarnessExecutor(store,engine).execute(run,parent_span=span,system_prompt='TEST_ONLY native runtime verification',question='Search fixed design knowledge then reply.',tools=[KNOWLEDGE_TOOL],invoke=invoke)
    assert result['status']=='COMPLETED' and result['runtimeVersion']==HARNESS_PACKAGES['@deepseek-ai/dsh-sdk-minimal']
    assert result['nativeSkills'][0]['id']=='design-ia' and result['toolReceipts'][0]['id']=='design.knowledge.search'
    assert len(calls)==2 and any(m['role']=='tool' for m in calls[1])
    again=await HarnessExecutor(store,engine).execute(run,parent_span=span,system_prompt='TEST_ONLY',question='same',tools=[KNOWLEDGE_TOOL],invoke=invoke)
    assert again['sessionId']==result['sessionId'] and len(calls)==2
    record_property('classification','Actual locked Harness SkillRegistry/AgentLoop/tools; TEST_ONLY model replies, zero vendor calls')
    record_property('runId',run['runId']);record_property('sessionId',result['sessionId'])

@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv('UAP_HARNESS_NODE'),reason='Actual native SDK required')
async def test_interrupted_dispatch_never_restarts_model(execution,monkeypatch):
    store,engine,run,span=execution;started=asyncio.Event();count=[]
    async def waiting_model(*args):count.append('dispatch');started.set();await asyncio.Event().wait()
    monkeypatch.setattr(engine,'_model',waiting_model)
    async def invoke(*args):raise AssertionError('No tool expected')
    executor=HarnessExecutor(store,engine)
    task=asyncio.create_task(executor.execute(run,parent_span=span,system_prompt='TEST_ONLY',question='TEST_ONLY interruption',tools=[],invoke=invoke))
    await asyncio.wait_for(started.wait(),timeout=12);task.cancel()
    with pytest.raises(asyncio.CancelledError):await task
    with pytest.raises(MVPError) as failure:await executor.execute(run,parent_span=span,system_prompt='TEST_ONLY',question='same',tools=[],invoke=invoke)
    assert failure.value.code=='HARNESS_RESULT_UNKNOWN' and len(count)==1
