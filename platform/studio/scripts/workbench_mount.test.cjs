const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const ts=require('../node_modules/typescript');
const root=path.resolve(__dirname,'..');
const tick=()=>new Promise(resolve=>setImmediate(resolve));

function loadTs(file,context,imports=require('node:module').createRequire(file)){
 const source=fs.readFileSync(file,'utf8'),module={exports:{}};
 const code=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,esModuleInterop:true}}).outputText;
 vm.runInContext('(function(module,exports,require){'+code+'\n})',context)(module,module.exports,imports);
 return module.exports;
}
function apiRuntime(fetch){
 const context=vm.createContext({fetch,Response,Headers,ReadableStream,DOMException,AbortController,TextEncoder,TextDecoder,Event,window:{dispatchEvent(){}}});
 return loadTs(path.join(root,'src/api.ts'),context,id=>id==='./deployment'?loadTs(path.join(root,'src/deployment.ts'),context):id==='./auth'?{SessionExpiredError:class extends Error{}}:{errorMessage:e=>e.message||String(e.status)});
}

test('workbench JSON, downloads and SSE share the existing in-memory authorization',async()=>{
 const calls=[],runtime=apiRuntime(async(url,init)=>{calls.push({url,init});return new Response('TEST_ONLY',{headers:{'Content-Type':'text/event-stream'}});});
 runtime.setToken('TEST_ONLY_BEFORE',async()=> 'TEST_ONLY_REFRESHED');
 const response=await runtime.authorizedResponse('/api/workbench/runs/example/events',{headers:{Accept:'text/event-stream'}});
 assert.equal(await response.text(),'TEST_ONLY');
 assert.equal(new Headers(calls[0].init.headers).get('Authorization'),'Bearer TEST_ONLY_REFRESHED');
 assert.equal(new Headers(calls[0].init.headers).get('Accept'),'text/event-stream');
 for(const target of ['https://other.invalid/api/workbench/overview','//other.invalid/api/workbench/overview','/api/workbench/../credentials','/api/workbench/%2e%2e/credentials','/api/workbench/x%2fy','/api/workbench/overview#fragment'])await assert.rejects(runtime.authorizedResponse(target));
 assert.equal(calls.length,1);
});

test('a response body cannot cross an OIDC identity change after response headers',async()=>{
 let source;
 const runtime=apiRuntime(async()=>new Response(new ReadableStream({start(controller){source=controller;}})));
 runtime.setToken('TEST_ONLY_FIRST');
 const response=await runtime.authorizedResponse('/api/workbench/runs/example/export');
 const body=response.text();runtime.setToken('TEST_ONLY_SECOND');
 source.enqueue(new TextEncoder().encode('first identity evidence'));
 await assert.rejects(body,error=>error.name==='AbortError');
});

class ElementStub{
 constructor(tag='div'){this.tagName=tag.toUpperCase();this.dataset={};this.children=[];this.open=false;this.isConnected=true;this.disabled=false;this.attributes={};this.writes=0;}
 set innerHTML(value){this.html=value;this.children=[];this.writes++;}get innerHTML(){return this.html||'';}
 set textContent(value){this.text=value;this.writes++;}get textContent(){return this.text||'';}
 setAttribute(key,value){this.attributes[key]=value;}removeAttribute(key){delete this.attributes[key];}hasAttribute(key){return key in this.attributes;}
 append(...children){this.children.push(...children);}addEventListener(){}removeEventListener(){}querySelectorAll(){return [];}querySelector(){return null;}closest(){return null;}close(){this.open=false;}focus(){}
}
class ShadowStub extends ElementStub{
 set innerHTML(value){this.html=value;this.nodes=new Map(['style','.workbench-body','#nav','#title','#desc','#header-actions','#content','#dialog','#dialogbody','#toast'].map(id=>[id,new ElementStub(id==='#dialog'?'dialog':'div')]));}
 get innerHTML(){return this.html;}
 querySelector(selector){return this.nodes.get(selector)||null;}
 replaceChildren(){for(const node of this.nodes.values())node.isConnected=false;this.nodes.clear();this.disposed=true;}
}
function mountedRuntime(request,capture){
 const shadow=new ShadowStub(),host={shadowRoot:shadow},document={createElement:tag=>new ElementStub(tag),createTextNode:text=>({textContent:text}),addEventListener(){},removeEventListener(){}};
 const context=vm.createContext({document,window:{setTimeout,clearTimeout,setInterval,clearInterval,scrollY:0,scrollTo(){},addEventListener(){},removeEventListener(){}},location:{origin:'http://127.0.0.1:15173'},
  Element:ElementStub,MutationObserver:class{observe(){}disconnect(){}},URL,DOMException,AbortController,Response,Headers,TextEncoder,TextDecoder,ReadableStream});
 const {workbenchPlugin}=loadTs(path.join(root,'workbenchPlugin.mjs'),context);
 const plugin=workbenchPlugin();plugin.configResolved({root});
 const source=plugin.load.call({addWatchFile(){}},'\0virtual:uap-workbench'),module={exports:{}};
 const testSource=capture?source.replace('navigateWorkbench(bridge.initial||{});','bridge.capture({formsSubmit});\nnavigateWorkbench(bridge.initial||{});'):source;
 const compiled=ts.transpileModule(testSource,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 vm.runInContext('(function(module,exports){'+compiled+'\n})',context)(module,module.exports);
 const controller=module.exports.mountWorkbench(host,{request,identity:{roles:['ADMIN']},sessionKey:'TEST_ONLY_TENANT/SUBJECT',errorMessage:()=> '测试错误',capture});
 return {controller,shadow,source};
}

test('native mount has no second login and disposes a request while its body is still reading',async()=>{
 let signal,bodyStarted=false,abortSeen=false;
 const instance=mountedRuntime(async(url,init)=>{
  assert.equal(url,'/api/workbench/overview');signal=init.signal;
  return {ok:true,status:200,headers:new Headers({'Content-Type':'application/json'}),json(){bodyStarted=true;return new Promise((resolve,reject)=>signal.addEventListener('abort',()=>{abortSeen=true;reject(new DOMException('disposed','AbortError'));},{once:true}));}};
 });
 await tick();assert.equal(bodyStarted,true);assert.equal(signal.aborted,false);
 assert.doesNotMatch(instance.source,/sessionStorage|localStorage|new Function\s*\(|\beval\s*\(|onclick="|<iframe/);
 instance.controller.dispose();await tick();
 assert.equal(signal.aborted,true);assert.equal(abortSeen,true);assert.equal(instance.shadow.disposed,true);
 instance.controller.dispose(); // StrictMode cleanup remains idempotent.
});

test('late responses from a disposed native mount cannot repopulate its DOM',async()=>{
 let resolve;
 const instance=mountedRuntime(async()=>({ok:true,status:200,headers:new Headers({'Content-Type':'application/json'}),json:()=>new Promise(done=>resolve=done)}));
 await tick();instance.controller.dispose();resolve({runs:[],assets:{},credentials:[]});await tick();
 assert.equal(instance.shadow.nodes.size,0);
});

test('a pending old form cannot write its abort error into a newly mounted dialog',async()=>{
 let hooks,rejectForm;
 const instance=mountedRuntime(async(url,init)=>({ok:true,status:200,headers:new Headers({'Content-Type':'application/json'}),json:()=>new Promise((resolve,reject)=>init.signal.addEventListener('abort',()=>reject(new DOMException('disposed','AbortError')),{once:true}))}),value=>hooks=value);
 const button=new ElementStub('button');button.textContent='保存';
 const submitted=hooks.formsSubmit(button,'正在保存',()=>new Promise((resolve,reject)=>rejectForm=reject),{error:'#asset-error'});
 instance.controller.dispose();
 const replacement=new ElementStub();instance.shadow.nodes.set('#asset-error',replacement);
 rejectForm(new DOMException('previous identity disposed','AbortError'));await submitted;await tick();
 assert.equal(replacement.writes,0);assert.equal(replacement.hidden,undefined);
});
