import {mountWorkbench} from './module.js';

let token='',controller=null;
const login=document.querySelector('#login'),workspace=document.querySelector('#workspace'),form=document.querySelector('#login-form');
const error=document.querySelector('#login-error'),submit=document.querySelector('#connect'),logout=document.querySelector('#logout');
function disconnect(){controller?.dispose();controller=null;token='';workspace.hidden=true;login.hidden=false;logout.hidden=true;document.querySelector('#difference-note').hidden=true;document.querySelector('#access-code').value='';}
function target(path){
  if(typeof path!=='string'||!path.startsWith('/api/workbench/')||path.includes('..')||path.includes('\\'))throw Error('工作台请求地址无效。');
  const url=new URL('/api/admin/'+path.slice('/api/workbench/'.length),location.origin);
  if(url.origin!==location.origin)throw Error('请求来源无效。');
  return url.pathname+url.search;
}
async function request(path,init={}){
  const headers=new Headers(init.headers);headers.set('Authorization','Bearer '+token);
  const response=await fetch(target(path),{...init,headers,cache:'no-store',credentials:'same-origin'});
  if(response.status===401){disconnect();throw Error('访问码无效或已经失效，请重新登录。');}
  return response;
}
form.addEventListener('submit',async event=>{
  event.preventDefault();error.hidden=true;submit.disabled=true;
  const input=document.querySelector('#access-code');token=input.value.trim();input.value='';
  try{
    const response=await request('/api/workbench/overview');if(!response.ok)throw Error('无法读取工作台，请检查访问码和服务状态。');
    const overview=await response.json();
    if(!Array.isArray(overview.runs)||!overview.assets)throw Error('工作台数据尚未就绪。');
    login.hidden=true;workspace.hidden=false;logout.hidden=false;document.querySelector('#difference-note').hidden=false;
    controller=mountWorkbench(workspace,{request,identity:{roles:['ADMIN']},sessionKey:crypto.randomUUID(),
      features:{platformModelPolicy:false},errorMessage:()=> '操作未完成，请查看对应运行和错误记录。'});
  }catch(reason){token='';error.textContent=reason.message||'连接失败，请稍后重试。';error.hidden=false;}
  finally{submit.disabled=false;}
});
logout.addEventListener('click',disconnect);
window.addEventListener('pagehide',disconnect);
