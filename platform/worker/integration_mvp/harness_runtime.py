"""Native Harness Agent execution with platform-owned model/tool authorization and evidence."""
from __future__ import annotations
import asyncio,copy,hashlib,hmac,json,os,secrets,socket,sys,uuid
from contextlib import nullcontext
from pathlib import Path
import uvicorn
from fastapi import FastAPI,Request
from fastapi.responses import JSONResponse,StreamingResponse
from .store import MVPError,_digest,_dump

COLLABORATION=Path(__file__).resolve().parents[2]/'collaboration'
# Pinned upstream versions and adapter choice have one source: collaboration/orchestration.lock.json.
ORCHESTRATION_LOCK=COLLABORATION/'orchestration.lock.json'
_LOCK=json.loads(ORCHESTRATION_LOCK.read_bytes())
RUNTIME_ID=_LOCK['runtimeId']
HARNESS_ADAPTER=_LOCK['harness']['adapter']
HARNESS_PACKAGES=dict(_LOCK['harness']['packages'])

class TaskHTTPServer(uvicorn.Server):
    # The parent Worker owns process signals. A task-local bridge must never
    # intercept SIGTERM/SIGINT and prevent the outer application from stopping.
    def capture_signals(self):return nullcontext()

def runtime_binding():
    folder=COLLABORATION;sha=lambda path:hashlib.sha256(path.read_bytes()).hexdigest()
    return {'id':RUNTIME_ID,'version':'1','nativeSkillRegistry':True,'agentLoop':'@deepseek-ai/dsh-agent-loop',
        'adapterSha256':sha(Path(__file__)),
        'runnerSha256':sha(folder/'capability-runner.mjs'),
        'skillToolAdapterSha256':sha(folder/'controlled-capabilities.mjs'),
        'orchestrationLockSha256':sha(ORCHESTRATION_LOCK),'harnessAdapter':HARNESS_ADAPTER,
        'harnessAdapterSha256':sha(folder/'adapters'/HARNESS_ADAPTER/'index.mjs'),'orchestrationModuleSha256':sha(folder/'orchestration.mjs'),
        'providerCredentialsExposed':False,'implicitFallback':False,'budget':{'modelCalls':6,'toolCalls':12,'contentRepairRounds':1}}

def tool_definition(ident,name,description,schema):
    return {'id':ident,'name':name,'description':description,'inputSchema':schema}

KNOWLEDGE_TOOL=tool_definition('design.knowledge.search','uap_design_knowledge_search',
    'Search ONLY frozen authorized reference records, design guidance and Skill instructions. Returns actual row/source IDs, fixed versions, SHA256 and matching text. Retrieval is not rule checking.',
    {'type':'object','required':['query'],'additionalProperties':False,'properties':{'query':{'type':'string','minLength':1,'maxLength':300}}})

def search_frozen_knowledge(manifest,query):
    """Real lexical retrieval of existing immutable assets; no embeddings or new KB."""
    import re
    terms=[w.casefold() for w in re.findall(r'[A-Za-z0-9_.-]+|[\u4e00-\u9fff]{1,2}',query)]
    aliases={'金融':['finance','banking','financial'],'台账':['ledger','table'],'看板':['dashboard','kanban'],'配色':['color','palette'],'颜色':['color','palette'],'字体':['font','typography'],'设计':['design'],'排版':['typography','font'],'表单':['form','validation'],'无障碍':['accessibility','contrast']}
    terms.extend(term for key,values in aliases.items() if key in query for term in values)
    matches=[];records=0
    for asset in manifest.get('assets',[]):
        if asset['kind'] not in {'design-system','skill','knowledge'}:continue
        if asset['kind']=='knowledge':
            for record in asset['config']['records']:
                records+=1;text='\n'.join(key+': '+value for key,value in record['content'].items());score=sum(text.casefold().count(term) for term in terms)
                if score:
                    chunk=text[:6000];matches.append({'source':{'kind':'knowledge','id':asset['id'],'version':asset['version'],'sha256':asset['digest'],'row':record['row'],'origin':asset['config'].get('source'),'knowledgeType':'reference-record','authority':asset['config']['authority']},'text':chunk,'chunkSha256':hashlib.sha256(chunk.encode()).hexdigest(),'score':score})
            continue
        cfg=asset['config'];text='\n'.join(k+': '+str(cfg[k]) for k in ['name','description','instructions','rules','tokens','states','grid','components','accessibility'] if k in cfg)
        score=sum(text.casefold().count(term) for term in terms)
        if score:
            chunk=text[:6000];matches.append({'source':{'kind':asset['kind'],'id':asset['id'],'version':asset['version'],'sha256':asset['digest'],
                'origin':cfg.get('source'),'knowledgeType':'platform-design-asset'},'text':chunk,'chunkSha256':hashlib.sha256(chunk.encode()).hexdigest(),'score':score})
    matches.sort(key=lambda x:(-x['score'],x['source']['id'],x['source'].get('row',0)))
    selected=matches[:4]
    # Keep a matching fact/reference row visible when long instruction documents
    # dominate lexical counts. Both types retain their actual source and score.
    row_match=next((m for m in matches if m['source']['kind']=='knowledge'),None)
    if row_match and not any(m['source']['kind']=='knowledge' for m in selected):selected=selected[:3]+[row_match]
    return {'method':'lexical-fixed-asset-v1','query':query,'matches':selected,'searchedAssetCount':len(manifest.get('assets',[])),
        'searchedRecordCount':records,'externalKnowledgeBaseUsed':False,'bindingSha256':manifest.get('sha256'),'noMatch':not bool(matches)}

class HarnessExecutor:
    def __init__(self,store,engine):self.store=store;self.engine=engine

    async def execute(self,run,*,parent_span,system_prompt,question,tools,invoke,assets=None,attempt=1,max_calls=4):
        frozen=run['binding'].get('agentRuntime')
        actual=runtime_binding()
        if frozen!=actual:raise MVPError('HARNESS_VERSION_CHANGED','Harness 运行适配器与本次固定版本不符，未切换执行器',409)
        node=os.getenv('UAP_HARNESS_NODE');sdk=os.getenv('UAP_DSH_ROOT')
        if not node or not sdk:raise MVPError('HARNESS_NOT_CONFIGURED','原生 Harness 执行器尚未配置；未回退 Python Agent',503)
        session='harness-'+run['runId']+'-'+str(attempt)
        directory=Path(run['outputDir'])/'harness'/session;directory.mkdir(parents=True,exist_ok=True)
        dispatch=self.store.protocol_get('harness_dispatch',session,run['owner'])
        if dispatch:
            if dispatch.get('status')=='COMPLETED' and (directory/'runner-result.json').exists():
                result=json.loads((directory/'runner-result.json').read_text(encoding='utf-8'))
                if _digest(result)!=dispatch['resultDigest']:raise MVPError('HARNESS_ORIGINAL_CHANGED','Harness 原结果摘要变化',409)
                return result
            raise MVPError('HARNESS_RESULT_UNKNOWN','原 Harness 调度已登记，仅可查询原运行；未重新启动模型',409)
        token=secrets.token_urlsafe(40);app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None);counter=0;tool_count=0;callback_error=None;tool_receipts=[]
        assets=assets if assets is not None else run['binding'].get('reusableAssets',{}).get('assets',[])
        allowed={t['id']:t for t in tools};limits=self.engine._limits(run)

        def reserve_budget(kind):
            key='harness-budget:'+run['runId'];maximum=actual['budget']['modelCalls' if kind=='model' else 'toolCalls']
            with self.store._transaction():  # one transaction (tenant-locked on PostgreSQL): no lost increments
                value=self.store.protocol_get('workspace_policy',key,run['owner']) or {'model':0,'tool':0}
                if value[kind]>=maximum:raise MVPError('HARNESS_TOTAL_BUDGET','本主运行累计模型或工具次数已达到固定上限',429)
                value[kind]+=1;self.store.protocol_put('workspace_policy',key,run['owner'],value)

        def authorize(request):
            if not hmac.compare_digest(request.headers.get('authorization','').encode(),('Bearer '+token).encode()):raise MVPError('HARNESS_UNAUTHORIZED','任务级 Harness 访问凭据无效',401)
            if self.store.get_run(run['runId'])['status']!='RUNNING':raise MVPError('RUN_NOT_ACTIVE','原运行已结束，不接受新的模型或工具副作用',409)
            current=self.store.get_asset('caller',run['owner']) if run.get('request',{}).get('businessSystemId') else None
            if current:
                if current['status']!='AVAILABLE':raise MVPError('CALLER_REVOKED','调用方已停用',403)
                from .reusable_assets import AssetRegistry
                config=current['config'];required=run['request'].get('requiredCapability','workflows:execute')
                if required not in config.get('capabilities',[]):raise MVPError('FORBIDDEN','调用方已撤销本次能力',403)
                cred=self.store.get_credential(config['credentialRef']);targets=cred['allowedTarget'];target=targets[0] if isinstance(targets,list) else targets
                self.store.resolve_credential(config['credentialRef'],target,'platform')
                if run['request'].get('executionKind')=='product-harness':
                    if run['binding']['agent']['id'] not in config.get('agents',[]):raise MVPError('AGENT_REVOKED','本次 Agent 授权已撤销',403)
                else:
                    for asset in assets:AssetRegistry.permit(config,asset['kind'],asset['id'])

        async def body(request):
            authorize(request);raw=await request.body()
            if len(raw)>max(600000,limits['maxContextBytes']+16000):raise MVPError('HARNESS_INPUT_LIMIT','Harness 请求超过固定限额',413)
            try:value=json.loads(raw)
            except ValueError:raise MVPError('HARNESS_INPUT_INVALID','Harness 请求须为 JSON',422) from None
            if not isinstance(value,dict):raise MVPError('HARNESS_INPUT_INVALID','Harness 请求须为对象',422)
            return value

        @app.exception_handler(MVPError)
        async def error_handler(request,error):
            nonlocal callback_error
            callback_error=error
            return JSONResponse({'code':error.code,'message':error.message},status_code=error.status)

        @app.post('/v1/chat/completions')
        async def model(request:Request):
            nonlocal counter,callback_error
            value=await body(request)
            if value.get('model')!='uap-managed' or not isinstance(value.get('messages'),list):raise MVPError('MODEL_BINDING_REQUIRED','仅允许本次固定平台模型',422)
            streaming=value.get('stream') is True
            if counter>=max_calls:raise MVPError('HARNESS_MODEL_BUDGET','本次 Harness 达到固定模型调用预算',429)
            reserve_budget('model')
            counter+=1
            definitions=value.get('tools',[]);permitted={t['name'] for t in tools}
            if any(t.get('function',{}).get('name') not in permitted for t in definitions):raise MVPError('TOOL_NOT_BOUND','模型请求包含未绑定工具',403)
            call_record=session+':model:'+str(counter)
            if self.store.protocol_get('harness_model',call_record,run['owner']):raise MVPError('HARNESS_RESULT_UNKNOWN','模型请求已登记，不重新发起',409)
            self.store.protocol_put('harness_model',call_record,run['owner'],{'status':'DISPATCHING','sessionId':session,'requestDigest':_digest(value),'attempt':attempt})
            try:
                response,span=await self.engine._model(run,run['binding']['model'],value['messages'],definitions,counter,parent_span,limits)
                self.store.protocol_put('harness_model',call_record,run['owner'],{'status':'COMPLETED','sessionId':session,'spanId':span,'responseDigest':_digest(response),'attempt':attempt})
                self.store.event(run['runId'],'harness','HARNESS_MODEL_COMPLETED',{'sessionId':session,'spanId':span,'requestNumber':counter,'attempt':attempt},parent_span_id=parent_span)
                envelope={'id':'uap-'+span,'object':'chat.completion','created':int(__import__('time').time()),'model':response['observed'].get('actualModel','uap-managed'),
                    'choices':[{'index':0,'message':response['message'],'finish_reason':response['observed'].get('finishReason') or 'stop'}],
                    'usage':response['observed'].get('usage',{})}
                if not streaming:return envelope
                async def relay_original():
                    delta=copy.deepcopy(response['message']);delta.pop('role',None);delta={'role':'assistant',**delta}
                    for index,call in enumerate(delta.get('tool_calls',[])):call['index']=index
                    chunk={**envelope,'object':'chat.completion.chunk','choices':[{'index':0,'delta':delta,'finish_reason':None}]};chunk.pop('usage',None)
                    yield ('data: '+_dump(chunk)+'\n\n').encode()
                    yield ('data: '+_dump({**envelope,'object':'chat.completion.chunk','choices':[{'index':0,'delta':{},'finish_reason':envelope['choices'][0]['finish_reason']}]})+'\n\n').encode()
                    yield b'data: [DONE]\n\n'
                return StreamingResponse(relay_original(),media_type='text/event-stream')
            except Exception as error:
                callback_error=error
                raise MVPError(getattr(error,'code','MODEL_RESULT_UNKNOWN'),'平台模型调用未取得可确认结果，未自动重发',503) from error

        @app.post('/tool')
        async def tool(request:Request):
            nonlocal tool_count,callback_error
            value=await body(request);ident=value.get('id');arguments=value.get('arguments');call_key=value.get('callKey')
            if ident not in allowed:raise MVPError('TOOL_NOT_BOUND','本次未授权该工具',403)
            if not isinstance(call_key,str) or len(call_key)>100 or value.get('sessionId')!=session:raise MVPError('TOOL_SCOPE_INVALID','工具会话或调用标识不匹配',403)
            from .reusable_assets import validate_schema
            validate_schema(arguments,allowed[ident]['inputSchema'])
            self.engine._check_arguments(arguments,{})
            record=session+':tool:'+call_key;prior=self.store.protocol_get('harness_tool',record,run['owner'])
            if prior:
                if prior.get('inputDigest')!=_digest(arguments):raise MVPError('REQUEST_ID_CONFLICT','工具调用标识已对应其他输入',409)
                if prior.get('status')=='COMPLETED':return prior['result']
                raise MVPError('TOOL_RESULT_UNKNOWN','工具原调度结果未确认，不重复执行',409)
            tool_count+=1
            if tool_count>12:raise MVPError('HARNESS_TOOL_BUDGET','已达到本次工具调用上限',429)
            reserve_budget('tool')
            self.store.protocol_put('harness_tool',record,run['owner'],{'status':'DISPATCHING','inputDigest':_digest(arguments)})
            span=self.store.start_span(run['runId'],ident,{'arguments':arguments,'nativeSessionId':session,'runtime':RUNTIME_ID},parent_span_id=parent_span,caller_type='agent',call_id=call_key)
            try:
                output=await invoke(ident,arguments,span)
                self.store.finish_span(run['runId'],span,'SUCCEEDED',output=output)
                self.store.protocol_put('harness_tool',record,run['owner'],{'status':'COMPLETED','inputDigest':_digest(arguments),'result':output,'spanId':span})
                tool_receipts.append({'id':ident,'spanId':span,'callId':call_key,'sessionId':session,'status':'SUCCEEDED'});return output
            except Exception as error:
                callback_error=error;self.store.finish_span(run['runId'],span,'FAILED',error={'code':getattr(error,'code','CONTROLLED_TOOL_FAILED'),'message':self.store.safe(str(error))})
                raise MVPError(getattr(error,'code','CONTROLLED_TOOL_FAILED'),self.store.safe(str(error)),422) from error

        @app.post('/event')
        async def event(request:Request):
            value=await body(request)
            self.store.event(run['runId'],'harness',str(value.get('type','harness.event')),{'sessionId':session,**self.store.safe(value.get('data',{}))},parent_span_id=parent_span)
            return {'recorded':True}

        sock=socket.socket(socket.AF_INET,socket.SOCK_STREAM);sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);sock.bind(('127.0.0.1',0));sock.listen(16)
        address='http://127.0.0.1:'+str(sock.getsockname()[1]);server=TaskHTTPServer(uvicorn.Config(app,log_level='error',access_log=False,lifespan='off',timeout_keep_alive=2,timeout_graceful_shutdown=2))
        serving=asyncio.create_task(server.serve(sockets=[sock]));process=None
        try:
            for _ in range(100):
                if server.started:break
                if serving.done():await serving
                await asyncio.sleep(.01)
            if not server.started:raise MVPError('HARNESS_BRIDGE_UNAVAILABLE','任务回环桥接未启动',503)
            job={'sessionId':session,'runId':run['runId'],'bridge':address,'assets':assets,'tools':tools,'systemPrompt':system_prompt,'question':question,
                'maxOutputTokens':min(run['binding']['model']['config'].get('parameters',{}).get('max_tokens',8192),32768),'runtime':actual}
            (directory/'job.json').write_text(_dump(job),encoding='utf-8')
            self.store.protocol_put('harness_dispatch',session,run['owner'],{'status':'DISPATCHING','sessionId':session,'jobDigest':_digest(job)})
            script=Path(__file__).resolve().parents[2]/'collaboration/capability-runner.mjs'
            allowed_environment={'PATH','LANG','LC_ALL','TZ','HOME','TMPDIR','TEMP','TMP','SYSTEMROOT','WINDIR','HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','NO_PROXY','http_proxy','https_proxy','all_proxy','no_proxy'}
            environment={k:v for k,v in os.environ.items() if k in allowed_environment}
            environment.update(UAP_HARNESS_RUN_TOKEN=token,UAP_DSH_ROOT=sdk)
            log=(directory/'runner.log').open('wb')
            try:
                process=await asyncio.create_subprocess_exec(node,str(script),str(directory/'job.json'),env=environment,stdout=log,stderr=asyncio.subprocess.STDOUT)
                await asyncio.wait_for(process.wait(),timeout=360)
            finally:log.close()
            if callback_error:raise callback_error
            result_path=directory/'runner-result.json'
            if not result_path.exists():raise MVPError('HARNESS_RESULT_UNKNOWN','Harness 进程未返回原结果，不自动重新执行',503)
            result=json.loads(result_path.read_text(encoding='utf-8'))
            if result.get('status')!='COMPLETED':raise MVPError('HARNESS_EXECUTION_FAILED',result.get('error',{}).get('message','Harness 任务未完成'),502)
            result['toolReceipts']=tool_receipts;result['modelCalls']=counter
            result_path.write_text(_dump(result),encoding='utf-8')
            self.store.protocol_put('harness_dispatch',session,run['owner'],{'status':'COMPLETED','sessionId':session,'resultDigest':_digest(result),'modelCalls':counter,'toolCalls':tool_count})
            evidence={k:result[k] for k in ['sessionId','runtime','runtimeVersion','nativeSkills','nativeToolNames','toolReceipts','modelCalls']}
            self.store.event(run['runId'],'harness','HARNESS_EXECUTION_COMPLETED',evidence,parent_span_id=parent_span)
            return result
        except asyncio.CancelledError:
            raise
        except asyncio.TimeoutError as error:raise MVPError('HARNESS_RESULT_UNKNOWN','Harness 任务等待超时，仅查询原运行',503) from error
        finally:
            if process and process.returncode is None:
                process.terminate()
                try:await asyncio.wait_for(process.wait(),timeout=8)
                except asyncio.TimeoutError:process.kill();await process.wait()
            server.should_exit=True
            try:await asyncio.wait_for(serving,timeout=4)
            except asyncio.TimeoutError:serving.cancel()
            sock.close()
