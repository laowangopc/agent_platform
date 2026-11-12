"""Schema and real Worker HTTP-adapter checks against an isolated TEST_ONLY server.

No real bank credential is loaded. Public OpenAPI and anonymous refusal probes
are separate from authenticated data access and platform registration.
"""
from __future__ import annotations
from copy import deepcopy
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import argparse
import asyncio
import hashlib
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request

ROOT=Path(__file__).resolve().parent
PROJECT=ROOT.parents[1]
sys.dont_write_bytecode=True
sys.path.insert(0,str(PROJECT/'platform/worker'))
from jsonschema import Draft202012Validator
from uap_worker import capabilities
from uap_worker.common import WorkerError
from uap_worker.connections import specification
from uap_worker.schemas import check_schema,validate_value

def read(name):return json.loads((ROOT/name).read_text(encoding='utf-8'))

def entity(kind='customer',identifier='TEST_ONLY-ID'):
    return {'data':{'id':identifier},'meta':{'entity_type':kind,'entity_id':identifier,
        'source_system':'TEST_ONLY_FIXTURE','version':1,'quality':'UNKNOWN','data_mode':'TEST_ONLY',
        'source_as_of':None,'expires_at':None}}

def envelope(data,page=None):
    meta={'schema_version':'bank-data/v1','request_id':'TEST_ONLY-REQUEST','queried_at':'2026-11-10T00:00:00Z'}
    if page is not None:meta['page']=page
    return {'data':data,'meta':meta}

def fixtures(tool):
    ident=tool['id'];schema=tool['inputSchema'];props=schema['properties'];incoming={}
    if 'customer_id' in schema.get('required',[]):incoming['customer_id']='TEST_ONLY-CUSTOMER'
    if 'limit' in props:incoming['limit']=2
    if ident=='bank.entities.batch':
        incoming={'entity_type':'product','ids':['TEST_ONLY-PRODUCT']}
        result=envelope([entity('product','TEST_ONLY-PRODUCT')])
    elif ident=='bank.snapshot.read':
        incoming.update(entity_types=['customer','product']);result=envelope({'customer_id':incoming['customer_id'],'revision':7,'entities':{'customer':[entity()],'product':[entity('product')]}})
    elif ident=='bank.facts.check':
        incoming.update(product_id='TEST_ONLY-PRODUCT',amount={'amount_minor':0,'currency':'CNY','scale':2})
        result=envelope({'customer_id':incoming['customer_id'],'product_id':incoming['product_id'],'status':'UNKNOWN','checks':[],
            'bank_verified':False,'decision_kind':'BUSINESS_FACT_CHECK_NOT_ONTOLOGY_REASONING','data_revision':'7'})
    elif ident=='bank.changes.list':
        incoming['after']=0;result=envelope([{'sequence':8,'entity_type':'product','entity_id':'TEST_ONLY-PRODUCT','operation':'UPDATE','version':2}])
    else:
        kind=ident.split('.')[1];result=envelope([entity(kind)],{'revision':7,'next_cursor':None})
    return incoming,result

async def verify(output):
    catalog=read('tool-definitions.json');templates={x['id']:x for x in read('connection-templates.json')['connections']}
    checks=[];samples=[]
    def check(name,condition):
        checks.append({'case':name,'passed':bool(condition)})
        if not condition:raise AssertionError(name)
    def rejects(schema,value,name):
        try:validate_value(schema,value,name)
        except WorkerError:check(name,True);return
        raise AssertionError(name+' unexpectedly accepted')
    contract=json.loads((PROJECT/'platform/contracts/CapabilitySpec.schema.json').read_text(encoding='utf-8'))
    for tool in catalog['tools']:
        incoming,result=fixtures(tool);samples.append({'toolId':tool['id'],'input':incoming,'output':result,'classification':'TEST_ONLY_SCHEMA_AND_HTTP_FIXTURE'})
        for field in ['inputSchema','outputSchema']:check_schema(tool[field],tool['id']+'.'+field)
        validate_value(tool['inputSchema'],incoming,'valid fixture input');validate_value(tool['outputSchema'],result,'valid fixture output')
        spec={**templates[tool['connectionId']]['config'],'id':tool['id'],'adapter':'http'}
        Draft202012Validator(contract).validate(spec);check(tool['id']+' schema and CapabilitySpec admission',True)
        rejects(tool['inputSchema'],{**incoming,'url':'http://unapproved.invalid'},tool['id']+' cannot select upstream URL')
        rejects(tool['inputSchema'],{**incoming,'Authorization':'not a model argument'},tool['id']+' cannot provide credentials')
        rejects(tool['inputSchema'],{**incoming,'_subject':'other-customer'},tool['id']+' cannot override platform subject')
        rejects(tool['outputSchema'],{'data':result['data']},tool['id']+' missing provenance envelope refused')
        if 'limit' in tool['inputSchema']['properties']:
            for limit in [0,201]:rejects(tool['inputSchema'],{**incoming,'limit':limit},tool['id']+' rejects limit '+str(limit))
        if 'cursor' in tool['inputSchema']['properties']:
            rejects(tool['inputSchema'],{**incoming,'cursor':'next'},tool['id']+' next page requires revision')
            validate_value(tool['inputSchema'],{**incoming,'cursor':'next','expected_revision':7},'version-pinned next page')
        if 'customer_id' in tool['inputSchema'].get('required',[]):
            rejects(tool['inputSchema'],{k:v for k,v in incoming.items() if k!='customer_id'},tool['id']+' explicit customer context required')
    batch=next(x for x in catalog['tools'] if x['id']=='bank.entities.batch')
    rejects(batch['inputSchema'],{'entity_type':'product','ids':['ID']*101},'batch more than 100 IDs refused')
    rejects(batch['inputSchema'],{'entity_type':'product','ids':[]},'empty batch refused')
    validate_value(batch['outputSchema'],envelope([entity('product')]),'id-only batch is unambiguous')
    original=read('sources/openapi-bank-data-1.0.0.json')
    original_batch=deepcopy(original['paths']['/query']['post']['responses']['200']['content']['application/json']['schema'])
    original_batch['components']=original['components']
    check('source id-only batch oneOf ambiguity reproduced and recorded',not Draft202012Validator(original_batch).is_valid(envelope([entity('product')])))
    check('source oneOf id-only ambiguity resolved by entity discriminator',True)
    product=next(x for x in catalog['tools'] if x['id']=='bank.product.list')
    for value in [None,{'amount_minor':0,'currency':'CNY','scale':2}]:
        row=entity('product');row['data']['minimum_purchase']=value;validate_value(product['outputSchema'],envelope([row]),'preserve null or zero money')
    wrong=entity('product');wrong['data']['minimum_purchase']={'amount_minor':True,'currency':'CNY','scale':2}
    rejects(product['outputSchema'],envelope([wrong]),'boolean is not a Money integer')
    rejects(product['outputSchema'],envelope([entity('customer')]),'wrong resource entity metadata refused')
    checktool=next(x for x in catalog['tools'] if x['id']=='bank.facts.check');arg,_=fixtures(checktool)
    rejects(checktool['inputSchema'],{**arg,'channel':'mobile'},'inactive 1.1 check field not silently added')

    fixtures_by_path={t['sourcePath']:fixtures(t)[1] for t in catalog['tools']};received=[];fixture_status=[200]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def handle_request(self):
            from urllib.parse import urlsplit,parse_qs
            u=urlsplit(self.path);body=json.loads(self.rfile.read(int(self.headers.get('Content-Length','0')))) if self.command=='POST' else parse_qs(u.query)
            received.append({'path':u.path,'method':self.command,'keys':sorted(body),'authorizationPresent':self.headers.get('Authorization')=='Bearer TEST_ONLY_NOT_REAL'})
            status=fixture_status[0]
            result=fixtures_by_path[u.path] if status==200 else {'error':{'code':'TEST_ONLY_'+str(status),'message':'Isolated intentional refusal'},'meta':{'schema_version':'bank-data/v1','request_id':'TEST_ONLY-ERROR','queried_at':'2026-11-10T00:00:00Z'}}
            raw=json.dumps(result).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
        do_GET=handle_request;do_POST=handle_request
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    names=['UAP_LOCAL_MODE','UAP_CORE_BASE_URL','UAP_MCP_ALLOW_PRIVATE','UAP_CONNECTION_ALLOWED_HOSTS','UAP_WORKER_DATA']
    before={k:os.environ.get(k) for k in names};context={'tenantId':'TEST_ONLY-TENANT','subject':'TEST_ONLY-SUBJECT','runId':'TEST_ONLY-RUN'}
    try:
        with tempfile.TemporaryDirectory(prefix='worker-fixture-',dir=output) as state:
            os.environ.update(UAP_LOCAL_MODE='true',UAP_MCP_ALLOW_PRIVATE='true',UAP_CONNECTION_ALLOWED_HOSTS='127.0.0.1',UAP_WORKER_DATA=state);os.environ.pop('UAP_CORE_BASE_URL',None)
            specs={}
            for tool in catalog['tools']:
                connection=deepcopy(templates[tool['connectionId']]);connection['config']['url']='http://127.0.0.1:'+str(server.server_port)+tool['sourcePath'];connection['config'].pop('secretHeaders',None)
                connection['config'].update(tenants=[context['tenantId']],subjects=[context['subject']]);connection['secrets']={'headers':{'Authorization':'Bearer TEST_ONLY_NOT_REAL'}}
                spec=specification(connection,'read',context);spec['id']=tool['id'];specs[tool['id']]=spec
                incoming,_=fixtures(tool);result=await capabilities.call(tool['id'],incoming,context,trusted_config=spec,required_effect='read')
                check(tool['id']+' actual Worker HTTP adapter round trip',result['status']=='COMPLETED' and result['effect']=='read')
                check(tool['id']+' only allowed transport keys',received[-1]['keys']==sorted(incoming) and received[-1]['authorizationPresent'])
            wrong_scope=deepcopy(connection);wrong_scope['config']['subjects']=['ANOTHER-TEST-SUBJECT']
            try:specification(wrong_scope,'read',context)
            except WorkerError as error:check('connection subject scope is enforced by actual Worker',error.code=='CONNECTION_SCOPE_DENIED')
            else:raise AssertionError('Wrong subject was accepted')
            wrong_host=deepcopy(connection);wrong_host['config']['allowedHosts']=[]
            try:specification(wrong_host,'read',context)
            except WorkerError as error:check('connection host allowlist is enforced by actual Worker',error.code=='CONNECTION_HOST_DENIED')
            else:raise AssertionError('Unapproved host was accepted')
            spec=deepcopy(specs['bank.facts.check']);spec.pop('operationSpec');arg,_=fixtures(checktool)
            try:await capabilities.call(checktool['id'],arg,context,trusted_config=spec,required_effect='read')
            except WorkerError as error:check('unverified read POST blocked',error.code=='CONNECTOR_EFFECT_INVALID')
            else:raise AssertionError('Unverified POST was executed')
            for status in [401,403,409,422,429,503]:
                fixture_status[0]=status;count=len(received)
                try:await capabilities.call(product['id'],{'limit':1},context,trusted_config=specs[product['id']],required_effect='read')
                except WorkerError as error:check('upstream '+str(status)+' is failure without automatic replay',error.code=='CONNECTOR_FAILED' and len(received)==count+1)
                else:raise AssertionError('HTTP error became a successful empty result')
    finally:
        server.shutdown();server.server_close();thread.join(timeout=3)
        for key,value in before.items():
            if value is None:os.environ.pop(key,None)
            else:os.environ[key]=value
    public={'status':'NOT_RUN'}
    try:
        with urllib.request.urlopen('http://127.0.0.1:5215/api/data/v1/openapi.json',timeout=4) as response:source=json.load(response)
        public={'status':'READ_ONLY_VERIFIED','activeVersion':source['info']['version'],'authenticatedBankDataCalls':0}
        check('captured source version still active',source['info']['version']=='1.0.0')
        try:urllib.request.urlopen('http://127.0.0.1:5215/api/data/v1/products?limit=1',timeout=4)
        except urllib.error.HTTPError as error:check('actual bank refuses anonymous product access',error.code==401)
        else:raise AssertionError('Anonymous bank data access unexpectedly allowed')
    except (urllib.error.URLError,TimeoutError) as error:public={'status':'UNAVAILABLE','exceptionType':type(error).__name__,'authenticatedBankDataCalls':0}
    evidence={'status':'PASS','recordedAt':datetime.now(timezone.utc).isoformat(),'tools':len(catalog['tools']),'passed':len(checks),'checks':checks,
        'schemaValidation':'Actual platform validator and CapabilitySpec','transportValidation':'Actual unchanged Worker against isolated HTTP TEST_ONLY server','publicBankProbe':public,
        'authenticatedBankDataCalls':0,'realModelCalls':0,'platformRegistered':False,'cloudDeployed':False,'ontologyBound':False,
        'formalBusinessAcceptance':False,
        'sourceContractFindings':[{'path':'/query response data.items.oneOf','finding':'An id-only projected entity matches multiple generic entity branches in the captured source OpenAPI','resolution':'Tool schemas constrain meta.entity_type to each declared resource; raw payload and bank source are unchanged','verified':True}],
        'notPerformed':['Actual supplied bearer authorization and bank instance reads','Short-lived token refresh','Customer-to-platform identity binding','All-pages revision consistency orchestration','New bank-specific detailed error adapter','Ontology mapping/reasoning/recommendation','Cloud reachability and platform registration']}
    (ROOT/'fixtures.json').write_text(json.dumps({'classification':'TEST_ONLY','cases':samples},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (ROOT/'validation.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (output/'ACCEPTANCE.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'status':'PASS','tools':len(catalog['tools']),'passed':len(checks),'registered':False,'realBankAuthenticated':False}))

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    asyncio.run(verify(args.output))
