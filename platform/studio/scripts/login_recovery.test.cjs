const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const file=path.resolve(__dirname,'../../identity/themes/uap-unified-v1/login/resources/js/login-recovery-v1.js');
const code=fs.readFileSync(file,'utf8');
function run({marker,pending={returnHash:'#/studio'},storageError=false,hasSessionError=true}={}){
 const values=new Map(),redirects=[],status={dataset:{blockedText:'allow cookies and retry'},textContent:''},link={href:'/platform/?reauth=1'},root={dataset:{}};
 if(marker!==undefined)values.set('uap.login.recovery',typeof marker==='string'?marker:JSON.stringify(marker));
 values.set('uap.oidc.pending',JSON.stringify(pending));
 const now=1793856000000;class Clock extends Date{static now(){return now;}}
 const context={URL,Date:Clock,location:{origin:'https://workspace.invalid',replace:url=>redirects.push(url)},sessionStorage:{getItem:key=>{if(storageError)throw Error('storage disabled');return values.get(key)||null;},setItem:(k,v)=>values.set(k,v)},document:{querySelector:()=>hasSessionError?root:null,getElementById:id=>id==='uap-login-return'?link:status}};
 vm.runInNewContext(code,context);return {values,redirects,status,link,root,now,context};
}
test('a missing login cookie returns to a fresh same-origin login and preserves workspace, not credentials',()=>{
 const r=run();assert.equal(r.redirects.length,1);assert.equal(r.redirects[0],'https://workspace.invalid/platform/?reauth=1#/studio');
 assert.equal(JSON.parse(r.values.get('uap.login.recovery')).at,r.now);
 assert.equal(r.root.dataset.recoveryState,'redirecting');assert.equal(r.status.textContent,'');
});
test('repeated cookie failure in one minute stops automatic navigation and exposes a manual recovery link',()=>{
 const r=run({marker:{at:1793855999000}});assert.equal(r.redirects.length,0);assert.equal(r.root.dataset.recoveryState,'manual');assert.equal(r.status.textContent,'allow cookies and retry');
 assert.equal(new URL(r.link.href).pathname,'/platform/');
});
test('expired guard allows a new automatic attempt and untrusted return targets cannot leave the platform',()=>{
 const r=run({marker:{at:1793855939999},pending:{returnHash:'https://outside.invalid/?token=secret'}});
 assert.equal(r.redirects[0],'https://workspace.invalid/platform/?reauth=1');
 assert.ok(![...r.values.values()].filter(v=>v.includes('1793856000000')).some(v=>v.includes('token')));
});
test('blocked or damaged storage safely leaves a working manual link without a redirect loop',()=>{
 for(const input of [{storageError:true},{marker:'invalid-json'},{marker:{at:'bad'}}]){
  const r=run(input);assert.equal(r.redirects.length,0);assert.equal(r.root.dataset.recoveryState,'manual');assert.equal(r.status.textContent,'allow cookies and retry');
 }
});
test('non-session error pages never trigger automatic recovery',()=>{
 const r=run({hasSessionError:false});assert.equal(r.redirects.length,0);assert.equal(r.values.has('uap.login.recovery'),false);
});
test('back navigation to the same session error cannot start multiple login transactions',()=>{
 const r=run();vm.runInNewContext(code,r.context);assert.equal(r.redirects.length,1);assert.equal(r.root.dataset.recoveryState,'manual');
});
