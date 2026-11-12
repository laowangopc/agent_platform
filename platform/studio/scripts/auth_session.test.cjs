const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const ts=require('../node_modules/typescript');

const config={authMode:'oidc',issuer:'https://identity.invalid/realms/test',clientId:'studio'};
const endpoints={issuer:config.issuer,token_endpoint:config.issuer+'/token',end_session_endpoint:config.issuer+'/logout'};
const tokens={access_token:'old-access',refresh_token:'refresh-1',id_token:'id-1',expires_in:300,token_type:'Bearer'};
const next={access_token:'new-access',refresh_token:'refresh-2',id_token:'id-2',expires_in:300,token_type:'Bearer'};
const json=(value,status=200)=>new Response(JSON.stringify(value),{status,headers:{'Content-Type':'application/json'}});
function deferred(){let resolve,reject;const promise=new Promise((ok,no)=>{resolve=ok;reject=no;});return {promise,resolve,reject};}

function runtime(fetch){
 const values=new Map(),expired=[];
 const globals={fetch,Response,Headers,URL,URLSearchParams,DOMException,AbortController,TextEncoder,TextDecoder,atob,btoa,Date,setTimeout,clearTimeout,structuredClone,
  location:{href:'http://127.0.0.1:5173/',origin:'http://127.0.0.1:5173',pathname:'/'},
  sessionStorage:{getItem:key=>values.get(key)??null,setItem:(k,v)=>values.set(k,v),removeItem:key=>values.delete(key)},
  window:{dispatchEvent:event=>expired.push(event.type)},Event,history:{replaceState(){}}};
 const context=vm.createContext(globals),cache={};
 function load(name){
  if(cache[name])return cache[name];
  if(name==='display')return {errorMessage:value=>value.message||String(value.status)};
  const source=fs.readFileSync(path.resolve(__dirname,'../src/'+name+'.ts'),'utf8');
  const code=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
  const module={exports:{}};cache[name]=module.exports;
  vm.runInContext('(function(module,exports,require){'+code+'\n})',context)(module,module.exports,id=>load(id.replace('./','')));
  return module.exports;
 }
 const auth=load('auth'),api=load('api');
 return {auth,api,values,expired,connect(value=tokens){auth.rememberTokens(value);api.setToken(value.access_token,force=>auth.accessToken(config,force));}};
}

test('tokens stay in memory and unexpired requests need no renewal',async()=>{
 const r=runtime(async()=>{throw Error('Unexpected HTTP');});r.connect();
 assert.equal(await r.auth.accessToken(config),'old-access');assert.equal(r.values.size,0);
});

test('simultaneous identical reads share HTTP but receive independent editable values',async()=>{
 const gate=deferred();let reads=0;const r=runtime(async()=>{reads++;await gate.promise;return json({items:[{name:'original'}]});});r.connect();
 const one=r.api.api('/same'),two=r.api.api('/same');await new Promise(resolve=>setImmediate(resolve));assert.equal(reads,1);gate.resolve();const [a,b]=await Promise.all([one,two]);a.items[0].name='changed';assert.equal(b.items[0].name,'original');
});
test('finished reads and failed reads are not a persistent authorization cache',async()=>{
 let reads=0;const r=runtime(async()=>++reads===1?json({message:'outage'},503):json({number:reads}));r.connect();await assert.rejects(r.api.api('/retry'));assert.equal((await r.api.api('/retry')).number,2);assert.equal((await r.api.api('/retry')).number,3);
});
test('a mutation invalidates the in-flight read slot without replaying either write',async()=>{
 const gate=deferred();let reads=0,writes=0;const r=runtime(async(url,init)=>{if(init.method==='POST'){writes++;return json({saved:true});}reads++;const ordinal=reads;if(reads===1)await gate.promise;return json({ordinal});});r.connect();const old=r.api.api('/items');await r.api.api('/items',{name:'new'});const fresh=await r.api.api('/items');gate.resolve();await old;assert.equal(fresh.ordinal,2);assert.equal(reads,2);assert.equal(writes,1);
});
test('a pending response body cannot return data after an identity switch',async()=>{
 const gate=deferred();const r=runtime(async()=>({ok:true,status:200,headers:new Headers({'content-type':'application/json'}),json:()=>gate.promise}));r.connect();const pending=r.api.api('/private');await new Promise(resolve=>setImmediate(resolve));r.api.setToken('another-identity');gate.resolve({secret:'old-identity'});await assert.rejects(pending,e=>e.name==='AbortError');
});

test('near expiry rotates refresh tokens before business writes',async()=>{
 const calls=[];
 const r=runtime(async(url,init)=>{
  calls.push({url,init});
  if(url.endsWith('/.well-known/openid-configuration'))return json(endpoints);
  if(url===endpoints.token_endpoint)return json(next);
  assert.equal(new Headers(init.headers).get('Authorization'),'Bearer new-access');return json({saved:true});
 });
 r.connect({...tokens,expires_in:1});
 assert.deepEqual(await r.api.api('/save',{change:'synthetic'}),{saved:true});
 assert.equal(calls.filter(c=>c.url==='/api/save').length,1);
 assert.equal(await r.auth.accessToken(config),'new-access');
 assert.equal(r.values.size,0);
});

test('concurrent expired reads share exactly one refresh request',async()=>{
 const wait=deferred();let refreshes=0;
 const r=runtime(async(url,init)=>{
  if(url.endsWith('/.well-known/openid-configuration'))return json(endpoints);
  if(url===endpoints.token_endpoint){refreshes++;await wait.promise;return json(next);}
  return json({ok:true});
 });
 r.connect({...tokens,expires_in:0});
 const requests=Promise.all([r.api.api('/one'),r.api.api('/two'),r.api.api('/three')]);
 await new Promise(resolve=>setImmediate(resolve));wait.resolve();
 await requests;assert.equal(refreshes,1);
});

test('authenticated 401 read retries once using an actually refreshed credential',async()=>{
 let reads=0,refreshes=0;
 const r=runtime(async(url,init)=>{
  if(url.endsWith('/.well-known/openid-configuration'))return json(endpoints);
  if(url===endpoints.token_endpoint){refreshes++;return json(next);}
  reads++;return new Headers(init.headers).get('Authorization')==='Bearer old-access'?json({message:'expired'},401):json({ok:true});
 });
 r.connect();assert.equal((await r.api.api('/me')).ok,true);
 assert.equal(reads,2);assert.equal(refreshes,1);assert.equal(r.expired.length,0);
});

test('late 401 from old token reuses an already renewed access token',async()=>{
 let oldReads=0,refreshes=0;const late=deferred();
 const r=runtime(async(url,init)=>{
  if(url.endsWith('/.well-known/openid-configuration'))return json(endpoints);
  if(url===endpoints.token_endpoint){refreshes++;return json(next);}
  if(new Headers(init.headers).get('Authorization')==='Bearer old-access'){
   oldReads++;if(oldReads===2)await late.promise;return json({message:'expired'},401);
  }
  return json({ok:true});
 });
 r.connect();const first=r.api.api('/one'),second=r.api.api('/two');
 await first;late.resolve();await second;assert.equal(refreshes,1);
});

test('a write rejected with 401 is not automatically replayed',async()=>{
 let requests=0,refreshes=0;
 const r=runtime(async()=>{requests++;return json({message:'expired'},401);});
 r.auth.rememberTokens(tokens);r.api.setToken(tokens.access_token,async force=>{if(force)refreshes++;return tokens.access_token;});
 await assert.rejects(r.api.api('/write',{command:'synthetic'}));
 assert.equal(requests,1);assert.equal(refreshes,0);assert.equal(r.expired.length,1);
});

test('transient refresh failure preserves session and never submits a write',async()=>{
 let writes=0;
 const r=runtime(async url=>{
  if(url.endsWith('/.well-known/openid-configuration'))return json(endpoints);
  if(url===endpoints.token_endpoint)return json({},503);
  writes++;return json({ok:true});
 });r.connect({...tokens,expires_in:0});
 await assert.rejects(r.api.api('/write',{}));
 assert.equal(writes,0);assert.equal(r.api.hasToken(),true);assert.equal(r.expired.length,0);
});

test('revoked refresh token expires session before executing business requests',async()=>{
 let reads=0;
 const r=runtime(async url=>{
  if(url.endsWith('/.well-known/openid-configuration'))return json(endpoints);
  if(url===endpoints.token_endpoint)return json({error:'invalid_grant'},400);
  reads++;return json({ok:true});
 });r.connect({...tokens,expires_in:0});
 await assert.rejects(r.api.api('/me'));assert.equal(reads,0);assert.equal(r.api.hasToken(),false);assert.equal(r.expired.length,1);
});

test('logout while renewal is in flight cannot resurrect an identity',async()=>{
 const ready=deferred(),wait=deferred();let reads=0;
 const r=runtime(async url=>{
  if(url.endsWith('/.well-known/openid-configuration'))return json(endpoints);
  if(url===endpoints.token_endpoint){ready.resolve();await wait.promise;return json(next);}
  reads++;return json({ok:true});
 });r.connect({...tokens,expires_in:0});
 const pending=r.api.api('/me');await ready.promise;r.api.setToken('');r.auth.clearTokens();wait.resolve();
 await assert.rejects(pending,error=>error.name==='AbortError');
 assert.equal(r.api.hasToken(),false);assert.equal(reads,0);await assert.rejects(r.auth.accessToken(config));
});

test('late successful response from a signed-out identity is discarded',async()=>{
 const ready=deferred(),wait=deferred();const r=runtime(async()=>{ready.resolve();await wait.promise;return json({privateData:true});});
 r.connect();const pending=r.api.api('/me');await ready.promise;r.api.setToken('');r.auth.clearTokens();wait.resolve();
 await assert.rejects(pending,error=>error.name==='AbortError');assert.equal(r.expired.length,0);
});

test('late revoked response cannot sign out a newly logged-in identity',async()=>{
 const ready=deferred(),wait=deferred();const r=runtime(async()=>{ready.resolve();await wait.promise;return json({},401);});
 r.connect();const pending=r.api.api('/me');await ready.promise;r.connect(next);wait.resolve();
 await assert.rejects(pending,error=>error.name==='AbortError');assert.equal(r.api.hasToken(),true);assert.equal(r.expired.length,0);
});

test('persistent 401 has bounded retry and one expiry notification',async()=>{
 let count=0;const r=runtime(async()=>{count++;return json({message:'expired'},401);});
 r.api.setToken(tokens.access_token,async()=>tokens.access_token);
 await assert.rejects(r.api.api('/me'));assert.equal(count,2);assert.equal(r.expired.length,1);
});

test('forbidden business permission does not trigger renewal or logout',async()=>{
 let forceRefreshes=0;const r=runtime(async()=>json({message:'forbidden'},403));
 r.api.setToken(tokens.access_token,async force=>{if(force)forceRefreshes++;return tokens.access_token;});
 await assert.rejects(r.api.api('/forbidden'));assert.equal(forceRefreshes,0);assert.equal(r.api.hasToken(),true);assert.equal(r.expired.length,0);
});

test('a database outage is shown as a service failure and preserves the login',async()=>{
 let forceRefreshes=0;const r=runtime(async()=>json({code:'SERVICE_UNAVAILABLE',message:'Database is temporarily unavailable'},503));
 r.api.setToken(tokens.access_token,async force=>{if(force)forceRefreshes++;return tokens.access_token;});
 await assert.rejects(r.api.api('/me'),error=>error.status===503&&error.code==='SERVICE_UNAVAILABLE');
 assert.equal(forceRefreshes,0);assert.equal(r.api.hasToken(),true);assert.equal(r.expired.length,0);
});

test('logout uses trusted end-session endpoint and original client redirect',async()=>{
 const r=runtime(async()=>json(endpoints));r.connect();r.values.set('uap.oidc.pending','old-pkce');
 const url=new URL(await r.auth.logoutUrl(config));
 assert.equal(url.origin,'https://identity.invalid');assert.equal(url.searchParams.get('id_token_hint'),'id-1');
 assert.equal(url.searchParams.get('client_id'),'studio');assert.equal(url.searchParams.get('post_logout_redirect_uri'),'http://127.0.0.1:5173/');
 r.auth.clearTokens();assert.equal(r.values.size,0);await assert.rejects(r.auth.accessToken(config));
});

test('no refresh or logout request is sent to mismatched discovery issuer',async()=>{
 let requests=0;const r=runtime(async()=>{requests++;return json({...endpoints,issuer:'https://other.invalid'});});
 r.connect({...tokens,expires_in:0});await assert.rejects(r.auth.accessToken(config));assert.equal(requests,1);
});
