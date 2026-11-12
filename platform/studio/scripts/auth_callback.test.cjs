const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const ts=require('../node_modules/typescript');
const now=1793556000000;
const config={authMode:'oidc',issuer:'http://localhost:8180/realms/synthetic',clientId:'synthetic-studio'};
const endpoints={issuer:config.issuer,authorization_endpoint:config.issuer+'/authorize',token_endpoint:config.issuer+'/token'};

function callback({pending={},query='code=synthetic-code&state=synthetic-state'}={}){
 const storage=new Map(),calls=[],clean=[],redirects=[];
 const transaction={state:'synthetic-state',verifier:'v'.repeat(64),redirectUri:'http://127.0.0.1:5173/',created:now,issuer:config.issuer,clientId:config.clientId,...pending};
 storage.set('uap.oidc.pending',JSON.stringify(transaction));
 class Clock extends Date{static now(){return now;}}
 const context=vm.createContext({URL,URLSearchParams,DOMException,TextEncoder,TextDecoder,atob,btoa,Date:Clock,
  crypto:require('node:crypto').webcrypto,
  location:{href:'http://127.0.0.1:5173/?'+query+'#/business',origin:'http://127.0.0.1:5173',pathname:'/',hash:'#/business',assign:url=>redirects.push(url),replace:url=>redirects.push(url)},
  history:{replaceState(a,b,value){clean.push(value);}},
  sessionStorage:{getItem:key=>storage.get(key)??null,setItem:(key,value)=>storage.set(key,value),removeItem:key=>storage.delete(key)},
  fetch:async(url,request)=>{calls.push({url,request});if(url.endsWith('/.well-known/openid-configuration'))return {ok:true,json:async()=>endpoints};assert.equal(url,endpoints.token_endpoint);return {ok:true,json:async()=>({access_token:'synthetic-access',refresh_token:'synthetic-refresh',token_type:'Bearer'})};}});
 const source=fs.readFileSync(path.resolve(__dirname,'../src/auth.ts'),'utf8');
 const code=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const deployment={exports:{}};const deploymentCode=ts.transpileModule(fs.readFileSync(path.resolve(__dirname,'../src/deployment.ts'),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;vm.runInContext('(function(module,exports){'+deploymentCode+'\n})',context)(deployment,deployment.exports);
 const loaded={exports:{}};vm.runInContext('(function(module,exports,require){'+code+'\n})',context)(loaded,loaded.exports,id=>{assert.equal(id,'./deployment');return deployment.exports;});
 return {auth:loaded.exports,calls,storage,clean,redirects};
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

test('a fresh workspace enters the account form directly with PKCE and no password grant',async()=>{
 const r=callback({query:''});const result=await r.auth.enterWorkspace(config);
 assert.equal(result.redirected,true);assert.equal(result.tokens,undefined);assert.equal(r.redirects.length,1);
 const target=new URL(r.redirects[0]);assert.equal(target.origin,new URL(config.issuer).origin);
 assert.equal(target.searchParams.get('response_type'),'code');assert.equal(target.searchParams.get('code_challenge_method'),'S256');
 assert.ok(target.searchParams.get('code_challenge'));assert.equal(target.searchParams.has('password'),false);
 assert.equal(r.calls.length,1);assert.ok(r.calls[0].url.endsWith('/.well-known/openid-configuration'));
 const pending=JSON.parse(r.storage.get('uap.oidc.pending'));assert.equal(pending.returnHash,'#/business');
 assert.equal(pending.redirectUri,'http://127.0.0.1:5173/');assert.equal(pending.state,target.searchParams.get('state'));
 assert.ok(!JSON.stringify(pending).includes('access_token'));
});

test('a valid account callback completes once and retains the selected workspace',async()=>{
 const r=callback({pending:{returnHash:'#/studio'}});const result=await r.auth.enterWorkspace(config);
 assert.equal(result.redirected,false);assert.equal(result.tokens.access_token,'synthetic-access');
 assert.equal(r.redirects.length,0);assert.equal(r.clean.at(-1),'/#/studio');assert.equal(r.storage.size,0);
});

test('failed callbacks stop at a recoverable error instead of creating a redirect loop',async()=>{
 const r=callback({query:'code=synthetic-code&state=wrong'});
 await assert.rejects(r.auth.enterWorkspace(config));assert.equal(r.redirects.length,0);assert.equal(r.calls.length,0);
 const other=callback({pending:{returnHash:'https://external.invalid'}});await other.auth.enterWorkspace(config);
 assert.ok(other.clean.every(value=>!value.includes('external.invalid')));assert.equal(other.redirects.length,0);
});

test('a session recovery entry cleans the URL and forces one new code and S256 PKCE login',async()=>{
 const r=callback({query:'reauth=1'});const result=await r.auth.enterWorkspace(config);
 assert.equal(result.redirected,true);assert.equal(r.redirects.length,1);assert.equal(r.clean[0],'/#/business');
 const target=new URL(r.redirects[0]);assert.equal(target.searchParams.get('prompt'),'login');assert.equal(target.searchParams.get('code_challenge_method'),'S256');assert.equal(target.searchParams.get('response_type'),'code');
 assert.equal(r.calls.length,1);assert.notEqual(JSON.parse(r.storage.get('uap.oidc.pending')).state,'synthetic-state');
});

test('concurrent expiry notifications share one new login transaction and clear in-memory credentials',async()=>{
 const r=callback({query:''});r.auth.rememberTokens({access_token:'synthetic-old',token_type:'Bearer'});
 await Promise.all([r.auth.restartLogin(config),r.auth.restartLogin(config),r.auth.restartLogin(config)]);
 assert.equal(r.redirects.length,1);assert.equal(r.calls.length,1);await assert.rejects(r.auth.accessToken(config));
});

test('successful sign-in clears recovery guard, and a forged callback never bypasses validation',async()=>{
 const r=callback();r.storage.set('uap.login.recovery',JSON.stringify({at:now}));await r.auth.completeLogin(config);assert.equal(r.storage.has('uap.login.recovery'),false);
 const invalid=callback({query:'reauth=1&code=forged&state=wrong'});await assert.rejects(invalid.auth.enterWorkspace(config));assert.equal(invalid.calls.length,0);assert.equal(invalid.redirects.length,0);
});
