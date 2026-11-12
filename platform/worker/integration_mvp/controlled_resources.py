"""Named, schema-checked production tools. Skill text never grants shell/network authority."""
from __future__ import annotations
import asyncio,copy,hashlib,json,os,re,uuid
from pathlib import Path
import httpx
from .store import MVPError,_dump,_digest

RUNTIME_ID='uap-controlled-resources/v1'
ROOT_DEFAULT='/opt/yitong-uap/full/runtime/curated-20261106'
TOOLS={
 'document.pdf.create':('PDF制作与渲染检查','PDF'),
 'presentation.ppt-master.create':('可编辑演示制作与检查','PPTX'),
 'presentation.template.fill':('按固定演示底稿填充与检查','PPTX'),
 'diagram.drawio.create':('离线流程图制作与检查','DRAWIO'),
 'template.qingjian.instantiate':('清鉴界面制作与浏览器检查','HTML'),
 'workflow.openspec.validate':('可选规格工作区验证','TEXT'),
 'media.image.generate':('平台图片模型制作与检查','IMAGE'),
 'connector.figma.read':('按需读取获授权Figma文件','TEXT'),
}
from .incremental_resource_contracts import TOOLS as INCREMENTAL_TOOLS,schema as incremental_schema,validate as validate_incremental
TOOLS.update(INCREMENTAL_TOOLS)
COMMON_INPUT={'type':'object','maxProperties':12}

def runtime_status():
 path=Path(os.getenv('UAP_CONTROLLED_RUNTIME',ROOT_DEFAULT))/'runtime-manifest.json'
 try:
  value=json.loads(path.read_text(encoding='utf-8'))
  if value.get('runtimeId')!=RUNTIME_ID or value.get('status')!='INSTALLED':raise ValueError()
  return value
 except (OSError,ValueError):return {'runtimeId':RUNTIME_ID,'status':'NOT_INSTALLED','tools':[]}

def contracts():
 return [{'id':ident,'name':name,'artifactFormat':fmt,'inputSchema':ControlledCapabilities.tool_schema(ident),'execution':'fixed-code-only','network':'platform-image-model-only' if ident=='media.image.generate' else 'authorized-figma-api-only' if ident=='connector.figma.read' else 'none','checksIncluded':True} for ident,(name,fmt) in TOOLS.items()]

def validate_input(ident,value):
 if not isinstance(value,dict) or len(_dump(value).encode())>200000:raise MVPError('TOOL_INPUT_INVALID','工具输入须为不超过200KB的结构化对象',422)
 allowed={
 'document.pdf.create':{'title','sections'},'presentation.ppt-master.create':{'title','slides'},
 'presentation.template.fill':{'replacements'},'diagram.drawio.create':{'title','lanes','nodes','edges'},
 'template.qingjian.instantiate':{'config','scene','shell','density'},'workflow.openspec.validate':{'proposal','requirements','tasks'},
 'media.image.generate':{'prompt','imageSize'},
 'connector.figma.read':{'nodeId'},
 'data.table.validate':{'title','schema','rows'},'spreadsheet.report.create':{'title','schema','rows','aggregateFields'},'web.accessibility.check':{'title','html','css'},
 }[ident]
 if set(value)-allowed:raise MVPError('TOOL_INPUT_INVALID','工具输入包含未声明的字段；不接受文件路径、命令或供应商凭据',422)
 from jsonschema import Draft202012Validator
 errors=list(Draft202012Validator(ControlledCapabilities.tool_schema(ident)).iter_errors(value))
 if errors:raise MVPError('TOOL_INPUT_INVALID','制作内容不符合工具字段要求：'+errors[0].json_path,422)
 if ident in INCREMENTAL_TOOLS:validate_incremental(ident,value)
 if ident in {'document.pdf.create','presentation.ppt-master.create'}:
  if not isinstance(value.get('title'),str) or not 1<=len(value['title'])<=100:raise MVPError('TOOL_INPUT_INVALID','请提供1至100字标题',422)
  key='sections' if ident=='document.pdf.create' else 'slides'
  if not isinstance(value.get(key),list) or not 1<=len(value[key])<=12:raise MVPError('TOOL_INPUT_INVALID','正文或页面须为1至12项',422)
 if ident=='presentation.template.fill' and (not isinstance(value.get('replacements'),list) or not 1<=len(value['replacements'])<=30):raise MVPError('TOOL_INPUT_INVALID','底稿填充须提供1至30项明确文字替换',422)
 if ident=='diagram.drawio.create' and (not isinstance(value.get('nodes'),list) or not 1<=len(value['nodes'])<=40):raise MVPError('TOOL_INPUT_INVALID','单次流程图须为1至40个节点',422)
 if ident=='template.qingjian.instantiate':
  if value.get('scene','workbench') not in {'workbench','list','detail','verify','report','capture'}:raise MVPError('TOOL_INPUT_INVALID','清鉴模板场景无效',422)
  if value.get('shell','auto') not in {'auto','pc','tablet','mobile'} or value.get('density','comfortable') not in {'comfortable','compact'}:raise MVPError('TOOL_INPUT_INVALID','界面布局或密度无效',422)
 if ident=='media.image.generate' and (not isinstance(value.get('prompt'),str) or not 1<=len(value['prompt'])<=2000):raise MVPError('TOOL_INPUT_INVALID','图片描述须为1至2000字',422)
 return value

class ControlledCapabilities:
 def __init__(self,coordinator):self.c=coordinator;self.store=coordinator.store;self.registry=coordinator.registry

 def reserve(self,body,identity,skill):
  from .reusable_assets import reject
  declared=skill['config'].get('execution',{}).get('tools',[])
  if len(declared)!=1 or declared[0] not in TOOLS:reject('CONTROLLED_TOOL_UNAVAILABLE','此Skill没有唯一的已安装受控工具',409)
  ident=declared[0];status=runtime_status()
  if ident not in status.get('tools',[]):reject('CONTROLLED_TOOL_UNAVAILABLE','所需制作与检查工具尚未安装',503)
  self.c.permission(identity,'workflows:execute')
  if ident=='media.image.generate' and 'images:generate' not in identity.get('mediaCapabilities',[]):reject('FORBIDDEN','本次调用方未获图片生成权限',403)
  fingerprint=_digest(body);key='controlled:'+body['requestId'];previous=self.store.protocol_get('plugin_request',key,identity['id'])
  if previous:
   if previous['requestDigest']!=fingerprint:reject('REQUEST_ID_CONFLICT','请求号已用于其他输入；只能续查原运行',409)
   run=self.store.get_run(previous['runId']);self.c.check_binding_grants(run,identity);return run,False
  refs=[{'kind':'skill',**body['skillRef']},*body.get('resourceRefs',[])]
  for name,kind in [('designSystemRef','design-system'),('designTemplateRef','design-template')]:
   if body.get(name):refs.append({'kind':kind,**body[name]})
  manifest=self.registry.bind_references({'references':refs,'consumerRef':'controlled:'+skill['id'],'artifactFormat':TOOLS[ident][1]},identity)
  templates=[a for a in manifest['assets'] if a['kind']=='design-template']
  if ident in {'presentation.template.fill','template.qingjian.instantiate'} and len(templates)!=1:reject('TEMPLATE_REQUIRED','本次制作须绑定一个明确的固定版本底稿',422)
  if templates:
   bundle=templates[0]['config'].get('resourceBundle',{})
   if bundle.get('tool')!=ident:reject('TEMPLATE_EXECUTOR_MISMATCH','模板与制作工具不兼容',409)
  mode=body.get('executionMode','model');payload=copy.deepcopy(body['input'].get('toolInput'))
  if mode=='tools':validate_input(ident,payload)
  from .model_policy import model_policy
  ref=model_policy(self.store).get('modelRef')
  if not ref:reject('MODEL_NOT_CONFIGURED','平台共享模型尚未配置',503)
  cfg={'name':'通用制作与检查','status':'AVAILABLE','model':ref,'skills':[{'id':skill['id'],'version':skill['version']}],'limits':{'maxRounds':4,'maxToolCalls':6,'callTimeout':180,'maxContextBytes':300000,'maxTotalTokens':100000,'maxArtifactCount':100,'maxArtifactBytes':64000000}}
  agent={'id':'uap-controlled-resource-executor','version':'1','kind':'agent','status':'AVAILABLE','config':cfg,'digest':_digest(cfg)}
  from .harness_runtime import runtime_binding
  binding=self.c.engine._freeze(agent);binding.update(reusableAssets=manifest,agentRuntime=runtime_binding(),controlledTool={'id':ident,'runtime':status,'mode':mode},directSkill=skill)
  if ident=='media.image.generate':
   media=self.store.get_workspace_policy('siliconflow') or {};reference=media.get('imageModelRef')
   if not reference:reject('IMAGE_MODEL_NOT_CONFIGURED','平台未配置图片模型',503)
   image_model=self.store.get_asset('model',reference['id'],reference['version'])
   if image_model['status']!='AVAILABLE':reject('IMAGE_MODEL_UNAVAILABLE','固定图片模型未启用',409)
   binding['controlledImageModel']=copy.deepcopy(image_model)
   from .network import freeze_profile
   freeze_profile(self.store,binding,binding['controlledImageModel']['config'])
  if ident=='connector.figma.read':
   settings=self.store.get_workspace_policy('figma-optional') or {}
   if not settings.get('credentialRef') or not re.fullmatch(r'[A-Za-z0-9_-]{6,100}',settings.get('fileKey','')):reject('FIGMA_NOT_CONFIGURED','请先配置获授权的Figma文件与专用凭据',409)
   binding['figmaConnection']=copy.deepcopy(settings)
  request={**copy.deepcopy(body),'executionKind':'harness-capability','requiredCapability':'workflows:execute','requestDigest':fingerprint,'repairPolicy':{'owner':'platform','total':0,'used':0}}
  if not identity.get('_management'):request['businessSystemId']=identity['id']
  return self.store.create_run(request,binding,identity['id'],idempotency=(key,fingerprint)),True

 async def execute(self,run_id):
  async with self.c.semaphore:
   run=self.store.get_run(run_id)
   if run['status']!='CREATED':return
   self.store.update_run(run_id,status='RUNNING');run=self.store.get_run(run_id);root=self.c.stage(run,'capability.execute',{'controlledTool':run['binding']['controlledTool']['id'],'mode':run['binding']['controlledTool']['mode']})
   ident=run['binding']['controlledTool']['id'];completed=[]
   async def invoke(tool,args,span):
    if tool!=ident:raise MVPError('TOOL_NOT_BOUND','工具未获本次绑定授权',403)
    validate_input(tool,args)
    if run['request'].get('businessSystemId'):
     current=self.c.current_caller({'id':run['owner']});self.c.permission(current,'workflows:execute');self.c.check_binding_grants(run,current)
     if tool=='media.image.generate' and 'images:generate' not in current.get('mediaCapabilities',[]):raise MVPError('FORBIDDEN','图片权限已撤销',403)
    if completed:raise MVPError('TOOL_ALREADY_EXECUTED','本任务已经执行制作工具，禁止嵌套修复或重复生成',409)
    completed.append(tool)
    if tool=='media.image.generate':return await self.image(run,span,args)
    if tool=='connector.figma.read':return await self.figma(run,span,args)
    return await self.broker(run,span,tool,args)
   try:
    if run['binding']['controlledTool']['mode']=='tools':
     span=self.c.stage(run,'tool.'+ident,{'inputSha256':_digest(run['request']['input']['toolInput'])});output=await invoke(ident,run['request']['input']['toolInput'],span);self.store.finish_span(run_id,span,'SUCCEEDED' if output['qualityStatus']=='PASS' else 'INCOMPLETE',output=output);answer='工具已完成，制作与检查以原始回执为准。';native=None
    else:
     from .harness_runtime import HarnessExecutor,tool_definition
     question=run['request']['input']['question']
     if run['request']['input'].get('toolInput'):question+='\n用户结构化输入：'+_dump(run['request']['input']['toolInput'])
     schemas=self.tool_schema(ident)
     result=await HarnessExecutor(self.store,self.c.engine).execute(run,parent_span=root,system_prompt='按照已加载Skill处理任务，必须实际调用本次唯一制作工具。工具只接受结构化内容，不接受源码或命令。用户资料不足时明确缺口，不编造事实。完成后说明实际检查、未完成项；制作最多一次，不重试付费请求。',question=question,tools=[tool_definition(ident,self.tool_name(ident),TOOLS[ident][0],schemas)],invoke=invoke,max_calls=3)
     native={k:v for k,v in result.items() if k!='answer'};answer=result['answer']
     if native:self.c.artifact(run,root,'harness-runtime.json',_dump(native).encode(),'RUNTIME_EVIDENCE')
    files=self.store.artifact_records(run_id);quality='PASS' if any(a.get('role')=='QUALITY_REPORT' for a in files) and completed else 'NOT_RUN'
    # A checker failure is preserved by the broker receipt and cannot be promoted by the model text.
    receipt=self.store.protocol_get('workspace_policy','controlled-result:'+run_id,run['owner']) or {};quality=receipt.get('qualityStatus',quality)
    self.c.artifact(run,root,'binding-manifest.json',_dump(run['binding']['reusableAssets']).encode(),'BINDING_MANIFEST')
    passed=quality=='PASS' and bool(completed);self.store.finish_span(run_id,root,'SUCCEEDED' if passed else 'INCOMPLETE',output={'tools':completed,'qualityStatus':quality})
    self.store.update_run(run_id,status='SUCCEEDED' if passed else 'PARTIAL',currentStage='SEALED',result={'answer':answer,'qualityStatus':quality,'guidanceLoaded':native is not None,'toolExecuted':bool(completed),'outputChecked':quality=='PASS','executedTools':completed,'nativeSessionId':native.get('sessionId') if native else None,'businessAcceptance':'NOT_RUN','repairBudget':{'total':0,'used':0}})
   except asyncio.CancelledError:raise
   except Exception as error:
    code=getattr(error,'code','CONTROLLED_RESOURCE_FAILED');unknown=code in {'MODEL_TIMEOUT','PROVIDER_TIMEOUT','RESOURCE_RESULT_UNKNOWN','HARNESS_RESULT_UNKNOWN'}
    for span in self.store.spans(run_id):
     if span['status']=='STARTED':self.store.finish_span(run_id,span['spanId'],'INCOMPLETE' if unknown else 'FAILED',error={'code':code,'message':self.store.safe(str(error))})
    self.store.update_run(run_id,status='UNKNOWN' if unknown else 'FAILED',currentStage='INTERRUPTED',error={'code':code,'message':self.store.safe(str(error))},result={'qualityStatus':'NOT_RUN','recovery':'Query original run; never automatically regenerate'})

 @staticmethod
 def tool_name(ident):return 'uap_'+re.sub('[^a-z0-9_]','_',ident)

 @staticmethod
 def tool_schema(ident):
  if ident in INCREMENTAL_TOOLS:return incremental_schema(ident)
  text={'type':'string','maxLength':1500};title={'type':'string','minLength':1,'maxLength':100}
  def obj(properties,required):return {'type':'object','properties':properties,'required':required,'additionalProperties':False}
  def arr(items,maximum,minimum=1):return {'type':'array','minItems':minimum,'maxItems':maximum,'items':items}
  if ident=='document.pdf.create':props={'title':title,'sections':{'type':'array','minItems':1,'maxItems':12,'items':{'type':'object','required':['heading','paragraphs'],'additionalProperties':False,'properties':{'heading':title,'paragraphs':{'type':'array','minItems':1,'maxItems':8,'items':text}}}}}
  elif ident=='presentation.ppt-master.create':props={'title':title,'slides':{'type':'array','minItems':1,'maxItems':12,'items':{'type':'object','required':['title','bullets'],'additionalProperties':False,'properties':{'title':title,'bullets':{'type':'array','minItems':1,'maxItems':5,'items':text}}}}}
  elif ident=='presentation.template.fill':props={'replacements':arr(obj({'old':{'type':'string','minLength':1,'maxLength':1000},'new':{'type':'string','maxLength':200}},['old','new']),30)}
  elif ident=='diagram.drawio.create':
   return obj({'title':title,'lanes':arr(obj({'id':title,'label':title},['id','label']),12),'nodes':arr(obj({'id':title,'label':text,'lane':title,'type':{'type':'string','enum':['event','task','gateway','subprocess','note']},'width':{'type':'number','minimum':40,'maximum':3000},'height':{'type':'number','minimum':40,'maximum':3000},'order':{'type':'number'}},['id','label']),40),'edges':arr(obj({'id':title,'from':title,'to':title,'label':text,'dashed':{'type':'boolean'}},['from','to']),80,0)},['title','nodes','edges'])
  elif ident=='template.qingjian.instantiate':
   return obj({'config':obj({'id':{'type':'string','pattern':'^[a-z][a-z0-9-]{1,47}$'},'name':title,'example':{'type':'string','enum':['npl','contract']},'operator':title,'department':title,'tagline':text,'labels':{'type':'object'},'stages':{'type':'array'}},[]),'scene':{'type':'string','enum':['workbench','list','detail','verify','report','capture']},'shell':{'type':'string','enum':['auto','pc','tablet','mobile']},'density':{'type':'string','enum':['comfortable','compact']}},[])
  elif ident=='workflow.openspec.validate':return obj({'proposal':text,'requirements':arr({'type':'string','minLength':1,'maxLength':1000},20),'tasks':{'type':'string','maxLength':10000}},['proposal','requirements'])
  elif ident=='media.image.generate':return obj({'prompt':{'type':'string','minLength':1,'maxLength':2000},'imageSize':{'type':'string','pattern':'^[0-9]{3,4}x[0-9]{3,4}$'}},['prompt'])
  elif ident=='connector.figma.read':return obj({'nodeId':{'type':'string','minLength':1,'maxLength':100}},[])
  else:raise MVPError('TOOL_NOT_BOUND','未声明的工具',403)
  return {'type':'object','required':list(props),'additionalProperties':False,'properties':props}

 async def broker(self,run,span,ident,args):
  runtime=runtime_status();root=Path(os.getenv('UAP_RESOURCE_JOBS','/opt/yitong-uap/full/shared/data/resource-jobs'));root.mkdir(parents=True,exist_ok=True)
  job_id=run['runId']+'_'+uuid.uuid4().hex[:8];folder=root/job_id;folder.mkdir(mode=0o700)
  templates=[a for a in run['binding']['reusableAssets']['assets'] if a['kind']=='design-template'];bundle=templates[0]['config'].get('resourceBundle') if templates else None
  job={'runtimeId':RUNTIME_ID,'runId':run['runId'],'tool':ident,'input':args,'template':bundle,'resourceRootSha256':runtime.get('sourceManifestSha256')}
  (folder/'job.json').write_text(_dump(job),encoding='utf-8');url=os.getenv('UAP_RESOURCE_BROKER','http://127.0.0.1:19450');token=os.getenv('UAP_RESOURCE_BROKER_TOKEN','')
  if not token:raise MVPError('RESOURCE_BROKER_UNAVAILABLE','受控工具执行服务未配置',503)
  try:
   async with httpx.AsyncClient(timeout=240,trust_env=False) as client:
    response=await client.post(url+'/execute',json={'jobId':job_id},headers={'Authorization':'Bearer '+token});result=response.json()
    if response.status_code in {409,504}:raise MVPError('RESOURCE_RESULT_UNKNOWN','原工具任务结果未确认，请只续查原运行',503)
    if response.status_code==429:raise MVPError('RESOURCE_CONCURRENCY_LIMIT','受控工具正在处理其他任务，未执行本次制作',429)
    response.raise_for_status()
  except (httpx.TimeoutException,httpx.NetworkError):raise MVPError('RESOURCE_RESULT_UNKNOWN','工具等待中断；请续查原运行，不重新制作',503) from None
  if result.get('status')=='FAILED':
   self.c.artifact(run,span,'tool-failure.json',_dump(result).encode(),'FAILURE_EVIDENCE')
   for name in ['container.log','output/failure-report.json',*[str(p.relative_to(folder)) for p in (folder/'output').glob('*.log')]]:
    log=folder/name
    try:
     if log.is_file() and not log.is_symlink() and log.stat().st_size<=1000000:self.c.artifact(run,span,'failure/'+log.name,log.read_bytes(),'FAILURE_EVIDENCE')
    except PermissionError:self.store.event(run['runId'],'tool','FAILURE_LOG_UNREADABLE',{'file':log.name},span_id=span)
   raise MVPError(result.get('code','RESOURCE_EXECUTION_FAILED'),result.get('message','工具执行失败，原始记录保留'),422)
  result_path=folder/'result.json'
  if not result_path.is_file():raise MVPError('RESOURCE_RESULT_UNKNOWN','工具结果未确认，请续查原运行',503)
  receipt=json.loads(result_path.read_text(encoding='utf-8'))
  if receipt.get('runId')!=run['runId']:raise MVPError('RESOURCE_RUN_MISMATCH','工具回执不属于原运行',409)
  evidence=[]
  for item in receipt['files']:
   relative=item['path'];p=folder/'output'/relative
   if p.is_symlink() or not p.resolve().is_relative_to((folder/'output').resolve()) or p.stat().st_size!=item['bytes'] or hashlib.sha256(p.read_bytes()).hexdigest()!=item['sha256']:raise MVPError('RESOURCE_ARTIFACT_CHANGED','工具原件校验失败',409)
   evidence.append(self.c.artifact(run,span,'deliverables/'+relative,p.read_bytes(),item['role']))
  self.store.protocol_put('workspace_policy','controlled-result:'+run['runId'],run['owner'],receipt)
  return {'qualityStatus':receipt['qualityStatus'],'tool':ident,'runId':run['runId'],'files':[self.c.descriptor(a) for a in evidence],'checks':receipt.get('checks',[])}

 async def image(self,run,span,args):
  from .siliconflow import SiliconFlow
  model=run['binding']['controlledImageModel'];cfg=model['config'];current=self.store.get_asset('model',model['id'],model['version'])
  if current['status']!='AVAILABLE' or current['digest']!=model['digest']:raise MVPError('IMAGE_MODEL_UNAVAILABLE','固定图片模型已停用或变化',409)
  from .network import freeze_profile,resolve_route
  target=cfg['baseUrl'].rstrip('/')+'/images/generations';route=resolve_route(self.store,run['binding'],cfg,target);self.store.event(run['runId'],'network','ROUTE_SELECTED',route.public,span_id=span)
  key=self.store.resolve_credential(cfg['credentialRef'],target,'model')
  response=await SiliconFlow(cfg['baseUrl'],key,download_hosts=cfg.get('downloadHosts',[])).image(cfg['model'],args['prompt'],size=args.get('imageSize','512x512'))
  raw=response['bytes'];from PIL import Image
  import io
  with Image.open(io.BytesIO(raw)) as image:meta={'width':image.width,'height':image.height,'format':image.format};extension={'PNG':'png','JPEG':'jpg','WEBP':'webp'}[image.format]
  self.c.artifact(run,span,'generated-image.'+extension,raw,'GENERATED_IMAGE');report={'qualityStatus':'PASS','tool':'media.image.generate','actualProvider':'siliconflow','actualModel':cfg['model'],'newModelCall':True,'formatChecks':meta,'checks':['provider-success','image-decode','dimensions','artifact-sha256'],'aestheticReview':'NOT_RUN'}
  self.c.artifact(run,span,'image-quality.json',_dump(report).encode(),'QUALITY_REPORT');self.store.protocol_put('workspace_policy','controlled-result:'+run['runId'],run['owner'],report);return report

 async def figma(self,run,span,args):
  settings=run['binding']['figmaConnection'];target='https://api.figma.com/v1/files/'+settings['fileKey'];node=args.get('nodeId')
  if node:
   if node not in settings.get('allowedNodeIds',[]):raise MVPError('FIGMA_NODE_DENIED','当前连接未授权此设计节点',403)
   target+='/nodes';params={'ids':node,'depth':2}
  else:params={'depth':2}
  key=self.store.resolve_credential(settings['credentialRef'],'https://api.figma.com','business')
  async with httpx.AsyncClient(timeout=30,follow_redirects=False) as client:
   async with client.stream('GET',target,params=params,headers={'X-Figma-Token':key}) as response:
    if response.status_code!=200:raise MVPError('FIGMA_REMOTE_FAILED','Figma返回HTTP '+str(response.status_code)+'；未执行设计写入',502)
    raw=bytearray()
    async for chunk in response.aiter_bytes():
     raw.extend(chunk)
     if len(raw)>4*1024*1024:raise MVPError('FIGMA_RESPONSE_LIMIT','设计文件上下文超过4MB，请缩小节点范围',413)
  result=json.loads(raw);self.c.artifact(run,span,'figma-file-context.json',bytes(raw),'DELIVERABLE');report={'qualityStatus':'PASS','tool':'connector.figma.read','fileKey':settings['fileKey'],'nodeId':node,'provider':'Figma REST','name':result.get('name'),'bytes':len(raw),'checks':['authorized-file-key','allowed-node-scope','successful-provider-response','json-parse','original-sha256'],'designToCodeMcpUsed':False,'designWriteExecuted':False}
  self.c.artifact(run,span,'figma-read-quality.json',_dump(report).encode(),'QUALITY_REPORT');self.store.protocol_put('workspace_policy','controlled-result:'+run['runId'],run['owner'],report);return report
