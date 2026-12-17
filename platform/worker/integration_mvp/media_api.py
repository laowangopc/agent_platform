"""Authenticated, persistent multimodal jobs; SiliconFlow secrets stay in managed credentials."""
import asyncio
import base64
import hashlib
import io
import json
from pathlib import Path
import re
import uuid
from datetime import datetime,timezone
from fastapi import Depends,Request
from PIL import Image
from .network import freeze_profile,resolve_route
from .store import MVPError
from .siliconflow import SiliconFlow,audio_input

def install_media_routes(app,settings):
    store=app.state.store;gateway=app.state.gateway;active={}
    from .cluster_lock import AdmissionLock
    lock=AdmissionLock(store,'media')  # also across Worker replicas
    def config():
        return settings.get('siliconflow') or {}
    def binding(kind):
        ref=config().get('imageModelRef' if kind=='image' else 'audioModelRef')
        if not isinstance(ref,dict) or not ref.get('id') or not ref.get('version'):
            raise MVPError('MULTIMODAL_NOT_CONFIGURED','硅基流动'+('图片' if kind=='image' else '录音转写')+'凭据或模型未配置，未发起供应商调用',503)
        asset=store.get_asset('model',ref['id'],str(ref['version']))
        if asset['status']!='AVAILABLE' or asset['config'].get('protocol')!=('siliconflow-images' if kind=='image' else 'siliconflow-audio'):
            raise MVPError('MULTIMODAL_NOT_CONFIGURED','多模态模型未启用或协议不匹配',503)
        result={'model':asset,'agent':{'id':'siliconflow-'+kind,'config':{'limits':{'maxArtifactBytes':32*1024*1024,'maxArtifactCount':3}}}}
        freeze_profile(store,result,asset['config']);return result
    def authorize(identity,kind):
        gateway.require_chat(identity)
        if ('images:generate' if kind=='image' else 'audio:transcribe') not in identity.get('mediaCapabilities',[]):
            raise MVPError('FORBIDDEN','当前业务Token未授权这类多模态任务',403)
    async def execute(rid,kind,frozen,input):
        span=None;span_finished=False
        try:
            observer=getattr(app.state.engine,'on_run_created',None)
            if observer:observer(rid,asyncio.current_task())
            run=store.get_run(rid);store.update_run(rid,status='RUNNING',technicalResult='RUNNING')
            span=store.start_span(rid,'tool',{'name':'siliconflow_'+kind,'provider':'siliconflow','modelRef':{k:frozen['model'][k] for k in ['id','version','digest']},
                'sourceType':'platform-fixed-orchestration','inputSha256':run['inputDigest']},call_id='media-'+rid,caller_type='platform')
            model=frozen['model']['config'];target=model['baseUrl'].rstrip('/')+('/images/generations' if kind=='image' else '/audio/transcriptions')
            route=resolve_route(store,frozen,model,target);store.event(rid,'network','ROUTE_SELECTED',route.public,span_id=span)
            secret=store.resolve_credential(model['credentialRef'],target,'model')
            provider=SiliconFlow(model['baseUrl'],secret,download_hosts=model.get('downloadHosts',[]))
            async with asyncio.timeout(240):
                if kind=='image':
                    response=await provider.image(model['model'],input['prompt'],size=input.get('imageSize',model.get('imageSize','512x512')))
                    raw=response.pop('bytes')
                    with Image.open(io.BytesIO(raw)) as image:extension={'PNG':'png','JPEG':'jpg','WEBP':'webp'}[image.format]
                    files={'generated-image.'+extension:raw};answer={'summary':'图片模型实际生成并封存原件','format':'image','provider':'siliconflow','model':model['model']}
                else:
                    response=await provider.transcribe(model['model'],input['raw'],input['fileName'])
                    answer=response;files={'transcript.json':json.dumps(response,ensure_ascii=False,indent=2).encode()}
                    if response['text']:files['transcript.txt']=response['text'].encode('utf-8')
            store.event(rid,'model','PROVIDER_RESPONSE',{'provider':'siliconflow','actualModel':model['model'],
                'sourceType':'provider_return','newModelCall':True,'httpStatus':200,'mediaType':kind,'binaryContentInTrace':False},span_id=span)
            artifacts=[]
            for name,raw in files.items():
                path=Path(run['outputDir'])/name
                with path.open('xb') as output:output.write(raw)
                artifacts.append(store.register_artifact(rid,span,path,expected_sha256=hashlib.sha256(raw).hexdigest(),expected_bytes=len(raw)))
            status='PARTIAL' if kind=='audio' and response.get('silence') else 'SUCCEEDED'
            store.finish_span(rid,span,status,output={'status':status,'artifacts':artifacts,'provider':'siliconflow'})
            span_finished=True
            store.update_run(rid,status=status,technicalResult=status,result={'answer':json.dumps(answer,ensure_ascii=False)},
                completion={'complete':status=='SUCCEEDED','missing':[] if status=='SUCCEEDED' else ['NO_RECOGNIZED_TEXT']},
                deliveryStatus='GENERATED',endedAt=datetime.now(timezone.utc).isoformat())
        except asyncio.CancelledError:
            if span and not span_finished:store.finish_span(rid,span,'INCOMPLETE',error={'code':'MEDIA_INTERRUPTED','message':'多模态执行中断，未重发'})
            store.interrupt_run(rid,message='多模态执行中断，远端结果尚未确认；不重发')
            raise
        except Exception as error:
            code=getattr(error,'code',type(error).__name__)
            status='UNKNOWN' if code=='PROVIDER_TIMEOUT' or isinstance(error,TimeoutError) else 'FAILED'
            safe={'code':code,'message':store.safe(str(error))}
            if span and not span_finished:store.finish_span(rid,span,'TIMED_OUT' if status=='UNKNOWN' else status,error=safe)
            store.update_run(rid,status=status,technicalResult=status,error=safe,endedAt=datetime.now(timezone.utc).isoformat())
        finally:active.pop(rid,None)
    async def submit(kind,body,identity):
        authorize(identity,kind);frozen=binding(kind)
        request_id=body.get('requestId')
        if not isinstance(request_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{12,100}',request_id):raise MVPError('BAD_REQUEST','多模态任务须提供12至100位稳定requestId',400)
        clean={k:v for k,v in body.items() if k!='contentBase64'}
        if kind=='image':
            if set(body)-{'requestId','prompt','imageSize'} or not isinstance(body.get('prompt'),str) or not 1<=len(body['prompt'])<=4000:raise MVPError('BAD_REQUEST','图片请求只接受requestId、prompt及imageSize',400)
            if body.get('imageSize','512x512') not in {'512x512','1024x1024','1024x576','576x1024','768x1024','1024x768'}:
                raise MVPError('IMAGE_INPUT_INVALID','图片尺寸超出注册模型支持范围',422)
            input=body
        else:
            if set(body)-{'requestId','fileName','contentBase64'} or not isinstance(body.get('fileName'),str):raise MVPError('BAD_REQUEST','转写请求只接受requestId、fileName和contentBase64',400)
            try:raw=base64.b64decode(body.get('contentBase64',''),validate=True)
            except (ValueError,TypeError):raise MVPError('BAD_REQUEST','录音base64格式无效',400) from None
            clean['audioMetadata']=audio_input(raw,body['fileName']);clean['audioSha256']=hashlib.sha256(raw).hexdigest();input={'raw':raw,'fileName':'recording.wav'}
        fingerprint=hashlib.sha256(json.dumps(clean,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        async with lock:
            for previous in store.list_runs():
                if previous.get('owner')==identity['id'] and previous.get('request',{}).get('mediaRequestId')==request_id:
                    if previous['request'].get('mediaInputSha256')!=fingerprint:raise MVPError('REQUEST_ID_CONFLICT','该requestId已用于不同输入',409)
                    return gateway.response(previous)
            if len(active)>=2:raise MVPError('MEDIA_CONCURRENCY_LIMIT','当前多模态任务已达2项并发，未新建任务',429)
            agent='siliconflow-'+kind
            conversation=store.get_or_create_conversation(identity['id'],agent)
            request={'agent':agent,'question':body.get('prompt','录音转写'),'conversationId':conversation['conversationId'],
                'mediaRequestId':request_id,'mediaInputSha256':fingerprint,'mediaInput':clean}
            run=store.create_run(request,frozen,identity['id']);rid=run['runId']
            if kind=='audio':(Path(run['workDir'])/'input.wav').write_bytes(input['raw'])
            task=asyncio.create_task(execute(rid,kind,frozen,input));active[rid]=task;app.state.active.add(task)
            def done(value):
                app.state.active.discard(value)
                if getattr(app.state,'run_tasks',{}).get(rid) is value:app.state.run_tasks.pop(rid,None)
                if not value.cancelled():value.exception()
            task.add_done_callback(done)
            return gateway.response(run)
    @app.post('/api/open/v1/images/generations')
    async def images(request:Request,identity=Depends(app.state.open_caller)):
        return await submit('image',await request.json(),identity)
    @app.post('/api/open/v1/audio/transcriptions')
    async def transcribe(request:Request,identity=Depends(app.state.open_caller)):
        return await submit('audio',await request.json(),identity)
    @app.get('/api/open/v1/media/requests/{request_id}')
    def media_query(request_id:str,identity=Depends(app.state.open_caller)):
        if not isinstance(request_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{12,100}',request_id):raise MVPError('BAD_REQUEST','媒体requestId无效',400)
        if not {'images:generate','audio:transcribe'}.intersection(identity.get('mediaCapabilities',[])):raise MVPError('FORBIDDEN','当前Token没有多模态查询权限',403)
        for run in store.list_runs():
            if run.get('owner')==identity['id'] and run.get('request',{}).get('mediaRequestId')==request_id:return gateway.response(run)
        raise MVPError('NOT_FOUND','未找到该调用方的原多模态运行',404)
    @app.get('/api/open/v1/media/capabilities')
    def capabilities(identity=Depends(app.state.open_caller)):
        return {'provider':'siliconflow','imageConfigured':bool(config().get('imageModelRef')),'audioConfigured':bool(config().get('audioModelRef')),
            'permissions':identity.get('mediaCapabilities',[]),'imageEndpoint':'/api/open/v1/images/generations',
            'transcriptionEndpoint':'/api/open/v1/audio/transcriptions','queryEndpoint':'/api/open/v1/agent/runs/{runId}',
            'audioInput':{'formats':['PCM WAV'],'maxBytes':4*1024*1024,'maxSeconds':120,'sampleRates':'8000..48000','bits':16},
            'retention':'RETAIN_ALL; original audio and outputs retained; no automatic expiration',
            'generationRetries':0,'maxConcurrent':2}
