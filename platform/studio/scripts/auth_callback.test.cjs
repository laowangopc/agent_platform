const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const ts=require('../node_modules/typescript');
const now=1793556000000;
const config={authMode:'oidc',issuer:'http://localhost:8180/realms/synthetic',clientId:'synthetic-studio'};
const endpoints={issuer:config.issuer,authorization_endpoint:config.issuer+'/authorize',token_endpoint:config.issuer+'/token'};

function callback({pending={},query='code=synthetic-code&state=synthetic-state'}={}){
 const storage=new Map(),calls=[],clean=[];
 const transaction={state:'synthetic-state',verifier:'v'.repeat(64),redirectUri:'http://127.0.0.1:5173/',created:now,issuer:config.issuer,clientId:config.clientId,...pending};
 storage.set('uap.oidc.pending',JSON.stringify(transaction));
 class Clock extends Date{static now(){return now;}}
 const context=vm.createContext({URL,URLSearchParams,DOMException,TextEncoder,TextDecoder,atob,btoa,Date:Clock,
  location:{href:'http://127.0.0.1:5173/?'+query+'#/business',origin:'http://127.0.0.1:5173',pathname:'/',hash:'#/business'},
  history:{replaceState(a,b,value){clean.push(value);}},
  sessionStorage:{getItem:key=>storage.get(key)??null,setItem:(key,value)=>storage.set(key,value),removeItem:key=>storage.delete(key)},
  fetch:async(url,request)=>{calls.push({url,request});if(url.endsWith('/.well-known/openid-configuration'))return {ok:true,json:async()=>endpoints};assert.equal(url,endpoints.token_endpoint);return {ok:true,json:async()=>({access_token:'synthetic-access',refresh_token:'synthetic-refresh',token_type:'Bearer'})};}});
 const source=fs.readFileSync(path.resolve(__dirname,'../src/auth.ts'),'utf8');
 const code=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const loaded={exports:{}};vm.runInContext('(function(module,exports){'+code+'\n})',context)(loaded,loaded.exports);
 return {auth:loaded.exports,calls,storage,clean};
}

test('valid callback uses the bound verifier and removes callback data without persisting tokens',async()=>{
 const r=callback();const tokens=await r.auth.completeLogin(config);assert.equal(tokens.access_token,'synthetic-access');assert.equal(r.storage.size,0);
 assert.equal(r.clean[0],'/#/business');assert.equal(r.calls.length,2);
 const body=r.calls[1].request.body;assert.equal(body.get('code_verifier'),'v'.repeat(64));assert.equal(body.get('redirect_uri'),'http://127.0.0.1:5173/');assert.equal(body.get('client_id'),config.clientId);
});

test('expired, future, wrong-client and wrong-redirect transactions never reach the token service',async()=>{
 for(const pending of [{created:now-600001},{created:now+30001},{created:'invalid'},{issuer:'http://other.invalid'},{clientId:'other-client'},{redirectUri:'http://other.invalid/'},{verifier:'short'}]){
  const r=callback({pending});await assert.rejects(r.auth.completeLogin(config));assert.equal(r.calls.length,0);assert.equal(r.storage.size,0);
 }
});

test('state mismatch, duplicate parameters and a wrong response issuer cannot exchange the code',async()=>{
 for(const query of ['code=synthetic-code&state=wrong','code=one&code=two&state=synthetic-state','code=one&state=synthetic-state&state=synthetic-state','code=one&state=synthetic-state&iss=http%3A%2F%2Fother.invalid']){
  const r=callback({query});await assert.rejects(r.auth.completeLogin(config));assert.equal(r.calls.length,0);assert.equal(r.storage.size,0);
 }
});

test('provider error content is not reflected into the user-facing message',async()=>{
 const r=callback({query:'error=private-marker&error_description=private-details&state=synthetic-state'});
 await assert.rejects(r.auth.completeLogin(config),error=>!error.message.includes('private-marker')&&!error.message.includes('private-details'));
 assert.equal(r.calls.length,0);assert.equal(r.storage.size,0);
});
