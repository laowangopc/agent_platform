import {deploymentPath} from './deployment';
import {errorMessage} from './display';
import {SessionExpiredError} from './auth';
export type Data = Record<string, any>;
let bearer='';
let renewToken:((force?:boolean)=>Promise<string>)|undefined;
let sessionRevision=0;
let readRevision=0;
const activeReads=new Map<string,Promise<unknown>>();

export function setToken(token:string,renew?:(force?:boolean)=>Promise<string>){
 sessionRevision++;
 activeReads.clear();readRevision++;
 bearer=token;
 renewToken=token?renew:undefined;
}
export function hasToken(){return !!bearer;}

function expireSession(){
 if(!bearer)return;
 setToken('');
 window.dispatchEvent(new Event('uap-auth-expired'));
}

async function request(path:string,init:RequestInit={}):Promise<Response>{
 const revision=sessionRevision;
 const assertCurrent=()=>{if(revision!==sessionRevision)throw new DOMException('身份会话已切换','AbortError');};
 const renew=async(force=false)=>{
  try{const token=await renewToken!(force);assertCurrent();bearer=token;return token;}
  catch(error){if(revision===sessionRevision&&error instanceof SessionExpiredError)expireSession();throw error;}
 };
 if(bearer&&renewToken)await renew();
 assertCurrent();
 const send=(token:string)=>{
  const headers=new Headers(init.headers);
  if(token)headers.set('Authorization','Bearer '+token);
  else headers.delete('Authorization');
  return fetch(deploymentPath(path),{...init,headers});
 };
 const sentToken=bearer;
 let response=await send(sentToken);
 assertCurrent();
 if(response.status!==401||!bearer)return response;
 // Reauthorize before writes; only rejected reads may be retried automatically.
 if(renewToken&&['GET','HEAD'].includes((init.method||'GET').toUpperCase())){
  const refreshed=bearer!==sentToken?bearer:await renew(true);
  if(init.signal?.aborted)throw new DOMException('操作已取消','AbortError');
  assertCurrent();
  response=await send(refreshed);
  assertCurrent();
 }
 if(response.status===401)expireSession();
 return response;
}

/** Native workbench views share this exact in-memory OIDC lifecycle. */
export async function authorizedResponse(path:string,init:RequestInit={}):Promise<Response>{
 if(typeof path!=='string'||!path.startsWith('/api/workbench/')||/[\\#\u0000]/u.test(path))throw new Error('工作台请求地址无效');
 for(const part of path.split('?')[0].split('/')){
  let decoded:string;try{decoded=decodeURIComponent(part);}catch{throw new Error('工作台请求地址无效');}
  if(decoded==='.'||decoded==='..'||/[\\/]/u.test(decoded))throw new Error('工作台请求地址无效');
 }
 const revision=sessionRevision,response=await request(path,init);
 if(!response.body)return response;
 const reader=response.body.getReader();let released=false;
 const release=()=>{if(!released){released=true;reader.releaseLock();}};
 const current=()=>{if(revision!==sessionRevision)throw new DOMException('身份会话已切换','AbortError');};
 const stream=new ReadableStream<Uint8Array>({
  async pull(controller){
   try{current();const next=await reader.read();current();if(next.done){release();controller.close();}else controller.enqueue(next.value);}
   catch(error){try{await reader.cancel(error);}catch{/* The source may already be aborted. */}finally{release();controller.error(error);}}
  },
  async cancel(reason){try{await reader.cancel(reason);}finally{release();}}
 });
 return new Response(stream,{status:response.status,statusText:response.statusText,headers:response.headers});
}

async function failure(r:Response):Promise<never>{
 const e=await r.json().catch(()=>({message:r.statusText}));
 const error=new Error(errorMessage({...e,status:r.status}));
 Object.assign(error,{code:e.code||String(r.status),technicalMessage:e.message,status:r.status});
 throw error;
}

export async function upload<T=Data>(path:string,body:FormData):Promise<T>{
 const r=await request('/api'+path,{method:'POST',body});
 if(!r.ok)return failure(r);
 return r.json();
}

export async function fileDownload(path:string,name:string){
 const r=await request('/api'+path);
 if(!r.ok)return failure(r);
 const url=URL.createObjectURL(await r.blob());
 const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}

export async function events(after:string|undefined,onEvent:(data:Data)=>void,signal:AbortSignal){
 let cursor=after,attempt=0;
 while(!signal.aborted){
  const r=await request('/api/events'+(cursor?'?after='+encodeURIComponent(cursor):''),{headers:{Accept:'text/event-stream',...(cursor?{'Last-Event-ID':cursor}:{})},signal});
  if(!r.ok)return failure(r);
  if(!r.body)throw new Error('事件服务未返回数据流');
  const reader=r.body.getReader(),decoder=new TextDecoder();let buffer='';
  const newline=String.fromCharCode(10),cr=String.fromCharCode(13);
  try{
   for(;;){
    const {done,value}=await reader.read();if(done)break;
    buffer+=decoder.decode(value,{stream:true});
    if(buffer.length>2_000_000)throw new Error('事件流数据超过限制');
    let index;
    while((index=buffer.indexOf(newline+newline))>=0||(index=buffer.indexOf(cr+newline+cr+newline))>=0){
     const separator=buffer.startsWith(cr,index)?4:2,chunk=buffer.slice(0,index);
     buffer=buffer.slice(index+separator);
     const lines=chunk.split(newline).map(l=>l.endsWith(cr)?l.slice(0,-1):l);
     const id=lines.find(l=>l.startsWith('id:'))?.slice(3).trim();if(id)cursor=id;
     const data=lines.filter(l=>l.startsWith('data:')).map(l=>l.slice(5).trimStart()).join(newline);
     if(data){let parsed;try{parsed=JSON.parse(data);}catch{parsed={message:data};}onEvent({...parsed,eventId:cursor});attempt=0;}
    }
   }
  }finally{reader.releaseLock();}
  if(signal.aborted)return;
  if(++attempt>5)throw new Error('事件流多次断开，请重新订阅');
  await new Promise<void>((resolve,reject)=>{
   const timer=setTimeout(()=>{signal.removeEventListener('abort',abort);resolve();},Math.min(1000*2**attempt,10000));
   function abort(){clearTimeout(timer);reject(new DOMException('操作已取消','AbortError'));}
   signal.addEventListener('abort',abort,{once:true});
  });
 }
}

export async function api<T=any>(path:string,body?:unknown,method?:string,signal?:AbortSignal):Promise<T>{
 const verb=(method||(body===undefined?'GET':'POST')).toUpperCase(),read=verb==='GET'&&body===undefined;
 const identityRevision=sessionRevision;
 if(!read){readRevision++;activeReads.clear();}
 const key=sessionRevision+':'+readRevision+':'+path;
 const load=async()=>{const r=await request('/api'+path,{method:verb,headers:body!==undefined?{'Content-Type':'application/json'}:undefined,body:body===undefined?undefined:JSON.stringify(body),signal});if(!r.ok)return failure(r);if(r.status===204)return undefined;return (r.headers.get('content-type')?.includes('application/json')||r.headers.get('content-type')?.includes('application/ld+json'))?r.json():r.text();};
 const current=(value:unknown)=>{if(identityRevision!==sessionRevision)throw new DOMException('身份会话已切换','AbortError');return value;};
 if(!read||signal)return current(await load()) as T;
 let pending=activeReads.get(key);if(!pending){pending=load();activeReads.set(key,pending);void pending.finally(()=>{if(activeReads.get(key)===pending)activeReads.delete(key);}).catch(()=>{});}
 return structuredClone(current(await pending)) as T;
}

export const enc=encodeURIComponent;
export const pkgPath=(pkg:Data)=>`/packages/${enc(pkg.id)}/versions/${enc(pkg.version)}`;
