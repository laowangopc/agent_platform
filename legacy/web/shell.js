import {mountWorkbench} from './module.js';

let token='',controller=null,connecting=false,loginAbort=null;
const login=document.querySelector('#login'),workspace=document.querySelector('#workspace'),form=document.querySelector('#login-form');
const error=document.querySelector('#login-error'),submit=document.querySelector('#connect'),logout=document.querySelector('#logout'),input=document.querySelector('#access-code');
const headerWorkspace=document.querySelector('.header-workspace'),headerActions=document.querySelector('.header-actions'),menu=document.querySelector('#menu-toggle');
function showAuthenticated(active){
  document.body.classList.toggle('authenticated',active);
  login.hidden=active;workspace.hidden=!active;logout.hidden=!active;
  headerWorkspace.hidden=!active;headerActions.hidden=!active;document.querySelector('.login-context').hidden=active;
}
function disconnect(){
  loginAbort?.abort();controller?.dispose();controller=null;token='';showAuthenticated(false);
  document.querySelector('#difference-note').hidden=true;input.value='';input.type='password';
  document.querySelector('#show-code').textContent='显示';document.querySelector('#show-code').setAttribute('aria-pressed','false');
  menu.setAttribute('aria-expanded','false');document.title='屹通 · 通用智能体平台';
}
function target(path){
  if(typeof path!=='string'||!path.startsWith('/api/workbench/')||path.includes('..')||path.includes('\\\\'))throw Error('工作台请求地址无效。');
  const url=new URL('/api/admin/'+path.slice('/api/workbench/'.length),location.origin);
  if(url.origin!==location.origin)throw Error('请求来源无效。');
  return url.pathname+url.search;
}
async function request(path,init={}){
  const headers=new Headers(init.headers);headers.set('Authorization','Bearer '+token);
  const response=await fetch(target(path),{...init,headers,cache:'no-store',credentials:'same-origin'});
  if(response.status===401){disconnect();error.textContent='访问码无效或当前会话已失效，请重新登录。';error.hidden=false;input.focus();throw Error(error.textContent);}
  return response;
}
form.addEventListener('submit',async event=>{
  event.preventDefault();if(connecting)return;connecting=true;error.hidden=true;submit.disabled=true;submit.setAttribute('aria-busy','true');
  document.querySelector('#connect-label').textContent='正在连接工作台…';token=input.value.trim();input.value='';
  loginAbort=new AbortController();const timeout=setTimeout(()=>loginAbort?.abort(),20000);
  try{
    const response=await request('/api/workbench/overview',{signal:loginAbort.signal});
    if(!response.ok)throw Error('暂时无法读取工作台，请检查服务状态后重试。');
    const overview=await response.json();
    if(!Array.isArray(overview.runs)||!overview.assets)throw Error('工作台数据尚未就绪，请稍后重试。');
    showAuthenticated(true);
    controller=mountWorkbench(workspace,{request,identity:{roles:['ADMIN']},sessionKey:crypto.randomUUID(),
      features:{platformModelPolicy:false,standaloneShell:true},initialOverview:overview,
      onPageChange:({title})=>{document.querySelector('#current-page-label').textContent=title;document.title=title+' · 屹通智能体平台';},
      onMenuChange:open=>{menu.setAttribute('aria-expanded',String(open));menu.setAttribute('aria-label',open?'关闭导航':'打开导航');},
      errorMessage:data=>data?.message||'操作未完成，请查看对应运行和错误记录。'});
  }catch(reason){
    controller?.dispose();controller=null;token='';showAuthenticated(false);
    error.textContent=reason.name==='AbortError'?'连接超时，未创建任何任务。请检查网络后重试。':reason.message||'连接失败，请稍后重试。';
    error.hidden=false;input.focus();
  }finally{
    clearTimeout(timeout);loginAbort=null;connecting=false;submit.disabled=false;submit.removeAttribute('aria-busy');
    document.querySelector('#connect-label').textContent='进入工作台';
  }
});
document.querySelector('#show-code').addEventListener('click',event=>{
  const visible=input.type==='password';input.type=visible?'text':'password';event.currentTarget.textContent=visible?'隐藏':'显示';
  event.currentTarget.setAttribute('aria-label',visible?'隐藏访问码':'显示访问码');event.currentTarget.setAttribute('aria-pressed',String(visible));input.focus();
});
document.querySelector('#search-launcher').addEventListener('click',()=>controller?.openSearch());
document.querySelector('#guide-launcher').addEventListener('click',()=>controller?.showGuide());
menu.addEventListener('click',()=>controller?.toggleMenu());
logout.addEventListener('click',()=>{disconnect();input.focus();});
window.addEventListener('pagehide',disconnect);
