/* The Studio owns identity and navigation. This controller owns only its subtree. */
const browserDocument=globalThis.document,browserWindow=globalThis.window;
const shadow=host.shadowRoot||host.attachShadow({mode:'open'});
let destroyed=false;
const cleanups=[],pendingRequests=new Set(),responseLeases=new WeakMap(),timers=new Set(),intervals=new Set(),objectUrls=new Set(),pauseWaiters=new Set();
const roles=new Set(bridge.identity.roles||[]);
const workbenchAdmin=roles.has('ADMIN'),workbenchMaintain=workbenchAdmin||roles.has('BUILDER');
shadow.innerHTML='<style></style><div class="workbench-body"><nav id="nav" class="workbench-tabs" aria-label="执行工作台功能"></nav><div class="page-header"><div><h2 id="title"></h2><p id="desc"></p></div><div id="header-actions" class="inline"></div></div><div id="content" aria-live="polite"></div><dialog id="dialog" aria-modal="true"><div id="dialogbody"></div></dialog><div id="toast" class="toast" role="status" aria-live="polite" hidden></div></div>';
shadow.querySelector('style').textContent=workbenchStyles;
const body=shadow.querySelector('.workbench-body');
const listen=(target,type,handler,options)=>{target.addEventListener(type,handler,options);cleanups.push(()=>target.removeEventListener(type,handler,options));};
const document={body,querySelector:selector=>shadow.querySelector(selector),querySelectorAll:selector=>shadow.querySelectorAll(selector),
 createElement:tag=>browserDocument.createElement(tag),createTextNode:text=>browserDocument.createTextNode(text),
 get activeElement(){return shadow.activeElement;},addEventListener:(type,handler,options)=>listen(shadow,type,handler,options)};
const window={get scrollY(){return browserWindow.scrollY;},scrollTo:options=>browserWindow.scrollTo(options),
 addEventListener:(type,handler,options)=>listen(browserWindow,type,handler,options),mvpDebugPreset:null};
const setTimeout=(callback,delay,...args)=>{const id=browserWindow.setTimeout(()=>{timers.delete(id);if(!destroyed)callback(...args);},delay);timers.add(id);return id;};
const clearTimeout=id=>{timers.delete(id);browserWindow.clearTimeout(id);};
const setInterval=(callback,delay,...args)=>{const id=browserWindow.setInterval(()=>{if(!destroyed)callback(...args);},delay);intervals.add(id);return id;};
const clearInterval=id=>{intervals.delete(id);browserWindow.clearInterval(id);};
function workbenchPause(delay){
 return new Promise((resolve,reject)=>{const stop=()=>{clearTimeout(id);pauseWaiters.delete(stop);reject(new DOMException('工作区已关闭','AbortError'));};const id=setTimeout(()=>{pauseWaiters.delete(stop);resolve();},delay);pauseWaiters.add(stop);if(destroyed)stop();});
}
class URL extends globalThis.URL{
 static createObjectURL(blob){const url=globalThis.URL.createObjectURL(blob);objectUrls.add(url);return url;}
 static revokeObjectURL(url){objectUrls.delete(url);globalThis.URL.revokeObjectURL(url);}
}
function workbenchPath(path){
 if(typeof path!=='string'||!path.startsWith('/')||path.startsWith('//'))throw new Error('请求地址无效，请刷新后重试。');
 if(path.startsWith('/api/admin/'))return '/api/workbench/'+path.slice('/api/admin/'.length);
 if(path.startsWith('/api/workbench/'))return path;
 throw new Error('此功能尚未接入当前工作台。');
}
function workbenchSensitive(path){
 const suffix=workbenchPath(path).slice('/api/workbench/'.length).split('?')[0];
 return /^(credentials|callers|archives|open-logs)(\/|$)/.test(suffix)||suffix==='policies/retention'||/\/archives$|\/archive$/.test(suffix);
}
function workbenchCanWrite(path,body){
 if(!workbenchMaintain)return false;
 const suffix=workbenchPath(path).slice('/api/workbench/'.length).split('?')[0];
 if(!workbenchAdmin&&(/^assets\/skill(?:\/|$)/.test(suffix)||suffix==='policies/model'))return false;
 if(!workbenchAdmin&&body&&typeof body==='object'&&body.path)return false;
 return true;
}
async function workbenchRequest(path,method='GET',value){
 if(destroyed)throw new DOMException('工作区已关闭','AbortError');
 const target=workbenchPath(path);
 if(!workbenchAdmin&&workbenchSensitive(target))throw new Error('此项设置需要管理员权限。');
 if(!['GET','HEAD'].includes(method)&&!workbenchCanWrite(target,value))throw new Error('当前账号没有此项修改权限。');
 const controller=new AbortController(),session=viewSession;pendingRequests.add(controller);
 try{
  const response=await bridge.request(target,{method,cache:'no-store',signal:controller.signal,
   headers:value===undefined?undefined:{'Content-Type':'application/json'},body:value===undefined?undefined:JSON.stringify(value)});
  if(destroyed||session!==viewSession)throw new DOMException('工作区已关闭','AbortError');
  responseLeases.set(response,{controller,session});
  return response;
 }catch(error){controller.abort();pendingRequests.delete(controller);throw error;}
}
function releaseWorkbenchResponse(response){
 const lease=responseLeases.get(response);if(!lease)return;
 pendingRequests.delete(lease.controller);responseLeases.delete(response);
}
function assertWorkbenchResponse(response){
 const lease=responseLeases.get(response);
 if(destroyed||!lease||lease.session!==viewSession||lease.controller.signal.aborted)throw new DOMException('工作区已关闭','AbortError');
}
function workbenchPublicEndpoint(path){
 const identity=overview.identity||{},prefix=identity.publicPrefix??overview.publicPrefix;
 if(prefix!==''&&!/^\/t\/[a-f0-9]{64}$/.test(String(prefix)))return '接入地址尚未提供，请刷新确认';
 try{const origin=new URL(identity.publicOrigin||overview.publicOrigin||globalThis.location.origin);if(!['http:','https:'].includes(origin.protocol)||origin.username||origin.password)return '接入地址尚未提供，请刷新确认';return origin.origin+prefix+path;}catch{return '接入地址尚未提供，请刷新确认';}
}
function applyWorkbenchPermissions(){
 if(destroyed)return;
 for(const element of shadow.querySelectorAll('[data-workbench-admin],#retention-settings,#run-archives'))element.hidden=!workbenchAdmin;
 if(!workbenchMaintain){
  for(const element of shadow.querySelectorAll('[data-workbench-write],[data-status],[data-check],#debug-start,#run-replay,#run-cancel,#run-start,#replay-start,#asset-save,#model-test,#diagnosis-form')){
   if(element.tagName==='FORM')element.hidden=true;else{element.disabled=true;element.setAttribute('aria-disabled','true');}
  }
  for(const element of shadow.querySelectorAll('#dialog input,#dialog select,#dialog textarea')){element.disabled=true;element.setAttribute('aria-readonly','true');}
  const diagnosis=shadow.querySelector('#diagnosis-form');if(diagnosis)diagnosis.closest('details').hidden=true;
 }
 if(!workbenchAdmin){
  for(const element of shadow.querySelectorAll('[data-status]')){try{if(JSON.parse(element.dataset.status).kind==='skill')element.disabled=true;}catch{}}
  const kind=shadow.querySelector('#asset-kind')?.value;
  if(current==='assets'&&assetKind==='skill')for(const element of shadow.querySelectorAll('[data-wb-action="add-asset"]'))element.hidden=true;
  if(kind==='skill'){
   const save=shadow.querySelector('#asset-save');if(save)save.disabled=true;
   for(const element of shadow.querySelectorAll('#dialog input,#dialog select,#dialog textarea'))element.disabled=true;
  }
  for(const id of ['asset-path','model-secret','model-key-mode']){const element=shadow.querySelector('#'+id);if(element){element.disabled=true;element.closest('.field')?.setAttribute('data-workbench-admin-field','');}}
 }
}
let applyingPermissions=false;
const permissionObserver=new MutationObserver(()=>{if(applyingPermissions||destroyed)return;applyingPermissions=true;applyWorkbenchPermissions();applyingPermissions=false;});
permissionObserver.observe(shadow,{childList:true,subtree:true});
cleanups.push(()=>permissionObserver.disconnect());
