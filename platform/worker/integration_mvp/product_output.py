"""Versioned product-studio outputs: validate and seal, never execute generated code."""
from __future__ import annotations
import hashlib
from html.parser import HTMLParser
import io
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
from urllib.parse import unquote, urlsplit
import zipfile

from jsonschema import Draft202012Validator
from .store import MVPError

ADAPTER = 'product-studio-output-v1'
GUIDE = 'instructions-only-v1'
PROTOCOL = 'product-studio-v1'
MAX_QUESTION = 170000
MAX_ANSWER = 100000
TEXT_EXTENSIONS = {'.html', '.css', '.js', '.json', '.svg', '.txt'}

SCHEMAS = {
    'chat': {'type':'string','minLength':1,'maxLength':30000},
    'requirements': {'type':'object','required':['requirement','summary'],'additionalProperties':False,
        'properties':{'requirement':{'type':'string','minLength':1,'maxLength':30000},
                      'summary':{'type':'string','minLength':1,'maxLength':4000}}},
    'demo': {'type':'object','required':['files','summary','smokeSteps'],'additionalProperties':False,
        'properties':{'summary':{'type':'string','minLength':1,'maxLength':4000},
            'files':{'type':'array','minItems':1,'maxItems':40,'items':{'type':'object',
                'required':['path','encoding','content'],'additionalProperties':False,'properties':{
                    'path':{'type':'string','minLength':1,'maxLength':180},'encoding':{'const':'utf8'},
                    'content':{'type':'string','minLength':1,'maxLength':100000}}}},
            'smokeSteps':{'type':'array','minItems':3,'maxItems':15,'items':{'type':'object',
                'required':['action','selector'],'additionalProperties':False,'properties':{
                    'action':{'enum':['click','fill','select','check','assertText','assertCount']},
                    'selector':{'type':'string','minLength':1,'maxLength':250},
                    'value':{'type':['string','integer','boolean']}}}}}}
}
from .material_output import SCHEMA as MATERIAL_SCHEMA
SCHEMAS['materials']=MATERIAL_SCHEMA

def fail(code, message): raise MVPError(code, message, 422)

def contract(binding):
    config=binding.get('agent',{}).get('config',{})
    value=config.get('outputContract')
    if value is None:return None
    if not isinstance(value,dict) or set(value)!={'protocol','mode','runtimeSkill'} or value['protocol']!=PROTOCOL or value['mode'] not in SCHEMAS:
        fail('OUTPUT_CONTRACT_INVALID','产研输出契约须明确版本、路由和实际平台运行器。')
    skill=binding.get('skills',{}).get(value['runtimeSkill'])
    if not skill or skill['config'].get('adapter')!=ADAPTER or skill['config'].get('trusted') is not True:
        fail('OUTPUT_RUNTIME_NOT_BOUND','本次未绑定可信产研产物校验与封存运行器。')
    ref=skill['config'].get('ontologyBinding',{})
    schema=binding.get('ontologies',{}).get(ref.get('id'))
    if not schema or str(schema['version'])!=str(ref.get('version')) or schema['config'].get('contractId')!=PROTOCOL:
        fail('OUTPUT_SCHEMA_NOT_BOUND','本次缺少固定版本的产研契约 Schema。')
    return value,skill,schema

def safe_path(name):
    if not isinstance(name,str) or not name or len(name)>180 or '\\' in name or ':' in name or '%' in name or any(ord(c)<32 for c in name):
        fail('DEMO_PATH_INVALID','Demo 路径须为安全的 UTF-8 相对路径。')
    p=PurePosixPath(name)
    if p.is_absolute() or any(c in {'','.','..'} for c in name.split('/')) or p.suffix.lower() not in TEXT_EXTENSIONS:
        fail('DEMO_PATH_INVALID','Demo 只支持受控静态文件；不允许绝对路径、越界或后端脚本。')
    return p.as_posix()

def local_ref(value, base, names):
    if not value or value.startswith('#'):return
    parsed=urlsplit(value)
    if parsed.scheme or parsed.netloc or value.startswith(('/','\\')) or '\\' in value:
        fail('DEMO_EXTERNAL_RESOURCE','Demo 资源及导航必须使用包内相对路径。')
    target=posixpath.normpath(posixpath.join(posixpath.dirname(base),unquote(parsed.path)))
    if target.startswith('../') or target not in names:
        fail('DEMO_RESOURCE_MISSING','Demo 引用了缺失或越界的本地文件：'+value[:100])

class Resources(HTMLParser):
    def __init__(self,name,names):super().__init__(convert_charrefs=True);self.name=name;self.names=names
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag.lower() in {'iframe','frame','frameset','object','embed','base'}:
            fail('DEMO_ACTIVE_CONTENT','首期 Demo 不支持嵌入页面或外部执行环境。')
        if tag=='meta' and attrs.get('http-equiv','').lower()=='refresh':
            fail('DEMO_ACTIVE_CONTENT','Demo 不允许自动外部跳转。')
        for key in ('src','href','action','poster','data'):
            if key in attrs:local_ref(attrs[key],self.name,self.names)
        if 'srcset' in attrs:fail('DEMO_ACTIVE_CONTENT','首期请使用明确的本地 src 资源。')

def validate_demo(value):
    names=[safe_path(f['path']) for f in value['files']]
    if len(set(n.casefold() for n in names))!=len(names):fail('DEMO_DUPLICATE_PATH','Demo 文件路径不能重复或仅大小写不同。')
    if 'index.html' not in names:fail('DEMO_INDEX_REQUIRED','Demo 根目录须包含 index.html。')
    for file in value['files']:
        body=file['content'];body.encode('utf-8',errors='strict')
        if '\x00' in body:fail('DEMO_ENCODING_INVALID','Demo 必须是无 NUL 的 UTF-8 文本。')
        if re.search(r'\b(fetch\s*\(|XMLHttpRequest|WebSocket|EventSource|serviceWorker|importScripts\s*\(|sendBeacon\s*\(|import\s*\(|eval\s*\(|new\s+Function\s*\()',body):
            fail('DEMO_NETWORK_OR_DYNAMIC_CODE','Demo 不支持网络调用、Service Worker 或动态代码加载。')
        if re.search(r'(?:location\s*(?:\.\s*(?:href|assign|replace))?\s*(?:=|\()|window\s*\.\s*open\s*\()',body):
            fail('DEMO_NAVIGATION_UNSUPPORTED','首期 Demo 使用本地状态切换，不允许脚本导航。')
        if re.search(r'@import\b|(?:src|href)\s*=\s*[\x22\x27]\s*(?:https?:|//|data:|javascript:)',body,re.I):
            fail('DEMO_EXTERNAL_RESOURCE','Demo 不允许远程资源、内嵌执行 URL 或 CSS import。')
        for match in re.finditer(r'url\(\s*[\x22\x27]?([^\x22\x27)\s]+)',body,re.I):local_ref(match[1],file['path'],set(names))
        if PurePosixPath(file['path']).suffix.lower() in {'.html','.svg'}:Resources(file['path'],set(names)).feed(body)
        if PurePosixPath(file['path']).suffix.lower()=='.json':json.loads(body)
        for match in re.finditer(r'\b(?:import|export)\b[^;\n]*?\bfrom\s*[\x22\x27]([^\x22\x27]+)',body):
            local_ref(match[1],file['path'],set(names))
    asserted=False
    for step in value['smokeSteps']:
        action=step['action'];val=step.get('value')
        if action=='assertCount' and (type(val) is not int or val<0):fail('DEMO_SMOKE_INVALID','assertCount 的 value 须为非负整数。')
        if action in {'fill','select','assertText'} and (not isinstance(val,str) or not val):fail('DEMO_SMOKE_INVALID','填写、选择和文字断言须提供非空字符串 value。')
        asserted|=action in {'assertText','assertCount'}
    if not asserted:fail('DEMO_SMOKE_ASSERTION_REQUIRED','Demo 至少包含一项真实结果断言。')

def validate_answer(mode,answer,schema):
    if not isinstance(answer,str) or not answer.strip():fail('OUTPUT_EMPTY','模型未返回有效回答，不能标为成功。')
    if len(answer)>MAX_ANSWER:fail('OUTPUT_TOO_LARGE','产研回答超过 100000 字符，未静默截断。')
    def unique_pairs(pairs):
        result={}
        for k,v in pairs:
            if k in result:fail('OUTPUT_JSON_DUPLICATE','JSON 对象包含重复字段。')
            result[k]=v
        return result
    try:value=answer if mode=='chat' else json.loads(answer,object_pairs_hook=unique_pairs,parse_constant=lambda _:fail('OUTPUT_JSON_INVALID','JSON 不支持非有限数值。'))
    except json.JSONDecodeError as error:
        fail('OUTPUT_JSON_INVALID','模型回答须为完整 JSON，不夹围栏或额外说明：'+error.msg+'（第'+str(error.lineno)+'行、第'+str(error.colno)+'列）。')
    except (ValueError,TypeError):fail('OUTPUT_JSON_INVALID','模型回答须为完整 JSON，不夹围栏、代码片段或额外说明。')
    errors=list(Draft202012Validator(schema).iter_errors(value))
    if errors:fail('OUTPUT_SCHEMA_INVALID','模型回答不满足当前固定版本的产研输出 Schema：'+str(errors[0].json_path)+'；'+str(errors[0].validator)+'；'+errors[0].message[:1000])
    if mode=='requirements' and not value['requirement'].strip():fail('OUTPUT_EMPTY','需求正文不能为空。')
    if mode=='demo':validate_demo(value)
    return value

def seal_output(store,run,answer,root_span):
    resolved=contract(run['binding'])
    if not resolved:return None
    cfg,skill,schema=resolved;mode=cfg['mode']
    # Explicit platform orchestration, never presented as an LLM-selected tool call.
    call_id='platform-output-'+run['runId']
    span=store.start_span(run['runId'],'tool',{'name':'product_output_validate_and_seal',
        'sourceType':'platform-fixed-orchestration','skillId':skill['id'],'mode':mode,
        'answerSha256':hashlib.sha256(answer.encode('utf-8')).hexdigest(),
        'schema':{k:schema[k] for k in ('id','version','digest')},'generatedCodeExecuted':False},
        parent_span_id=root_span,call_id=call_id,caller_type='platform')
    try:
        schemas=schema['config'].get('schemas',{})
        if mode not in schemas:fail('OUTPUT_SCHEMA_NOT_BOUND','固定 Schema 缺少当前路由。')
        value=validate_answer(mode,answer,schemas[mode]);outputs={}
        if mode=='requirements':
            outputs['requirements.json']=json.dumps(value,ensure_ascii=False,indent=2).encode('utf-8')
            outputs['requirement.md']=value['requirement'].encode('utf-8')
        if mode=='demo':
            buffer=io.BytesIO()
            with zipfile.ZipFile(buffer,'w',zipfile.ZIP_DEFLATED) as package:
                for file in value['files']:package.writestr(safe_path(file['path']),file['content'].encode('utf-8'))
            outputs['demo.zip']=buffer.getvalue()
            outputs['demo-output.json']=json.dumps(value,ensure_ascii=False,indent=2).encode('utf-8')
        if mode=='materials':
            from .material_output import render
            outputs=render(value,run['request']['question'])
        artifacts=[]
        for name,raw in outputs.items():
            path=Path(run['outputDir'])/name
            with path.open('xb') as out:out.write(raw)
            artifacts.append(store.register_artifact(run['runId'],span,path,expected_sha256=hashlib.sha256(raw).hexdigest(),expected_bytes=len(raw)))
        observed={'status':'SUCCEEDED','mode':mode,'protocol':PROTOCOL,'sourceType':'platform-fixed-orchestration',
            'validation':'JSON_SCHEMA_AND_STATIC_CONTRACT','browserValidation':'NOT_RUN_PLATFORM_CALLER_RESPONSIBILITY',
            'generatedCodeExecuted':False,'artifacts':artifacts}
        store.finish_span(run['runId'],span,'SUCCEEDED',output=observed)
        return {'kind':'skill','id':skill['id'],'version':skill['version'],'spanId':span,'callId':call_id,'status':'SUCCEEDED','callerType':'platform'}
    except Exception as exc:
        store.finish_span(run['runId'],span,'FAILED',error={'code':getattr(exc,'code',type(exc).__name__),'message':str(exc)})
        raise
