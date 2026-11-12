import {deploymentPath} from './deployment';
export interface AuthConfig {authMode:'oidc';issuer:string;clientId:string;redirectUri?:string;}
export interface TokenSet {access_token:string;refresh_token?:string;id_token?:string;expires_in?:number;token_type?:string;}
const KEY='uap.oidc.pending';
let activeTokens:TokenSet|undefined;
let refreshFlight:Promise<string>|undefined;
let expiresAt=0;
let sessionRevision=0;
let reauthenticationFlight:Promise<void>|undefined;

export class SessionExpiredError extends Error {
 constructor(){super('登录已失效，请重新登录。');this.name='SessionExpiredError';}
}

export async function authConfig():Promise<AuthConfig>{
 const r=await fetch(deploymentPath('/config.json'),{cache:'no-store'});
 if(!r.ok)throw new Error('无法加载工作空间认证配置');
 const c=await r.json();
 if(c.authMode!=='oidc'||typeof c.issuer!=='string'||typeof c.clientId!=='string')throw new Error('未配置用户登录服务，请联系平台管理员');
 return c;
}

function base64url(bytes:Uint8Array){return btoa(String.fromCharCode(...bytes)).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'');}

async function discovery(c:AuthConfig){
 if(!c.issuer||!c.clientId)throw new Error('身份服务地址和客户端标识未配置');
 let r:Response;
 try{r=await fetch(c.issuer.replace(/\/$/,'')+'/.well-known/openid-configuration',{cache:'no-store'});}
 catch{throw new Error('身份服务无法连接。请确认 Keycloak 或企业身份服务已启动，并检查配置的登录地址。');}
 if(!r.ok)throw new Error('身份服务暂不可用（HTTP '+r.status+'）。请检查身份服务状态。');
 const d=await r.json();
 if(d.issuer!==c.issuer.replace(/\/$/,''))throw new Error('身份服务 issuer 不匹配');
 return d;
}

function tokenExpiry(tokens:TokenSet){
 if(typeof tokens.expires_in==='number'&&Number.isFinite(tokens.expires_in))return Date.now()+Math.max(0,tokens.expires_in)*1000;
 // This claim only schedules renewal. Identity and permissions remain server-verified.
 try{const payload=JSON.parse(atob(tokens.access_token.split('.')[1].replace(/-/g,'+').replace(/_/g,'/')));if(typeof payload.exp==='number')return payload.exp*1000;}catch{/* Renew on an authenticated 401 if no lifetime is supplied. */}
 return Infinity;
}

export function rememberTokens(tokens:TokenSet){sessionRevision++;activeTokens={...tokens};expiresAt=tokenExpiry(tokens);refreshFlight=undefined;}
export function clearTokens(){sessionRevision++;activeTokens=undefined;expiresAt=0;refreshFlight=undefined;sessionStorage.removeItem(KEY);}

export async function accessToken(c:AuthConfig,force=false):Promise<string>{
 if(!activeTokens)throw new SessionExpiredError();
 if(!force&&expiresAt>Date.now()+30000)return activeTokens.access_token;
 if(!activeTokens.refresh_token){if(!force&&expiresAt>Date.now())return activeTokens.access_token;throw new SessionExpiredError();}
 return refreshAccessToken(c);
}

export async function refreshAccessToken(c:AuthConfig):Promise<string>{
 if(refreshFlight)return refreshFlight;
 const current=activeTokens;
 if(!current?.refresh_token)throw new SessionExpiredError();
 const revision=sessionRevision;
 const flight=(async()=>{
  const d=await discovery(c);
  if(revision!==sessionRevision)throw new DOMException('身份会话已切换','AbortError');
  const response=await fetch(d.token_endpoint,{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:new URLSearchParams({grant_type:'refresh_token',refresh_token:current.refresh_token!,client_id:c.clientId})});
  if(revision!==sessionRevision)throw new DOMException('身份会话已切换','AbortError');
  if(response.status===400||response.status===401)throw new SessionExpiredError();
  if(!response.ok)throw new Error('身份服务暂时无法续期，请稍后重试。');
  const next:TokenSet=await response.json();
  if(revision!==sessionRevision)throw new DOMException('身份会话已切换','AbortError');
  if(typeof next.access_token!=='string'||next.token_type?.toLowerCase()!=='bearer')throw new SessionExpiredError();
  activeTokens={...next,refresh_token:next.refresh_token||current.refresh_token,id_token:next.id_token||current.id_token};
  expiresAt=tokenExpiry(next);
  return next.access_token;
 })();
 refreshFlight=flight;
 try{return await flight;}finally{if(refreshFlight===flight)refreshFlight=undefined;}
}

export async function logoutUrl(c:AuthConfig):Promise<string>{
 const d=await discovery(c);
 if(typeof d.end_session_endpoint!=='string')throw new Error('身份服务未配置退出地址，请联系管理员。');
 const redirectUri=c.redirectUri||location.origin+location.pathname;
 const params=new URLSearchParams({client_id:c.clientId,post_logout_redirect_uri:redirectUri});
 if(activeTokens?.id_token)params.set('id_token_hint',activeTokens.id_token);
 return d.end_session_endpoint+'?'+params.toString();
}

export async function beginLogin(c:AuthConfig,{promptLogin=false,replace=false}:{promptLogin?:boolean;replace?:boolean}={}){
 const d=await discovery(c);
 const verifier=base64url(crypto.getRandomValues(new Uint8Array(48))),state=base64url(crypto.getRandomValues(new Uint8Array(32)));
 const redirectUri=c.redirectUri||location.origin+location.pathname;
 const challenge=base64url(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(verifier))));
 const returnHash=['#/business','#/studio'].includes(location.hash)?location.hash:'#/business';
 sessionStorage.setItem(KEY,JSON.stringify({state,verifier,redirectUri,returnHash,created:Date.now(),issuer:c.issuer,clientId:c.clientId}));
 const u=new URL(d.authorization_endpoint);
 u.search=new URLSearchParams({client_id:c.clientId,redirect_uri:redirectUri,response_type:'code',scope:'openid profile',ui_locales:'zh-CN',state,code_challenge:challenge,code_challenge_method:'S256'}).toString();
 if(promptLogin)u.searchParams.set('prompt','login');
 if(replace)location.replace(u.href);else location.assign(u.href);
}

/** Expiration creates one fresh PKCE transaction; failed writes are never replayed. */
export function restartLogin(c:AuthConfig):Promise<void>{
 if(reauthenticationFlight)return reauthenticationFlight;
 clearTokens();
 const flight=beginLogin(c,{promptLogin:true,replace:true});
 reauthenticationFlight=flight;
 return flight.catch(error=>{if(reauthenticationFlight===flight)reauthenticationFlight=undefined;throw error;});
}

// Enter the product directly: an existing identity session completes SSO;
// a fresh visitor sees the branded account form without an extra entry button.
export async function enterWorkspace(c:AuthConfig):Promise<{tokens?:TokenSet;redirected:boolean}>{
 const current=new URL(location.href);
 if(current.searchParams.getAll('reauth').length===1&&current.searchParams.get('reauth')==='1'&&!current.searchParams.has('code')&&!current.searchParams.has('error')){
  history.replaceState({},'',location.pathname+location.hash);
  await restartLogin(c);return {redirected:true};
 }
 const tokens=await completeLogin(c);
 if(tokens)return {tokens,redirected:false};
 await beginLogin(c);
 return {redirected:true};
}

export async function completeLogin(c:AuthConfig):Promise<TokenSet|undefined>{
 const url=new URL(location.href);
 if(!url.searchParams.has('code')&&!url.searchParams.has('error'))return;
 const raw=sessionStorage.getItem(KEY);
 sessionStorage.removeItem(KEY);
 history.replaceState({},'',location.pathname+location.hash);
 if(url.searchParams.has('error'))throw new Error('本次登录未完成，请重新登录；仍无法登录时联系管理员。');
 const invalid='登录请求已失效或不匹配，请重新登录。';
 if(!raw||url.searchParams.getAll('code').length!==1||url.searchParams.getAll('state').length!==1)throw new Error(invalid);
 let pending:{state?:unknown;issuer?:unknown;created?:unknown;verifier?:unknown;redirectUri?:unknown;clientId?:unknown;returnHash?:unknown};
 try{pending=JSON.parse(raw);}catch{throw new Error(invalid);}
 const redirectUri=c.redirectUri||location.origin+location.pathname;
 if(!pending||typeof pending.state!=='string'||!pending.state||pending.state!==url.searchParams.get('state')||pending.issuer!==c.issuer||pending.clientId!==c.clientId||pending.redirectUri!==redirectUri||typeof pending.created!=='number'||!Number.isFinite(pending.created)||Date.now()-pending.created>600000||pending.created>Date.now()+30000||typeof pending.verifier!=='string'||!/^[-A-Za-z0-9._~]{43,128}$/.test(pending.verifier))throw new Error(invalid);
 if(url.searchParams.has('iss')&&(url.searchParams.getAll('iss').length!==1||url.searchParams.get('iss')!==c.issuer.replace(/\/$/,'')))throw new Error(invalid);
 const d=await discovery(c);
 const r=await fetch(d.token_endpoint,{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:new URLSearchParams({grant_type:'authorization_code',code:url.searchParams.get('code')!,client_id:c.clientId!,redirect_uri:redirectUri,code_verifier:pending.verifier as string})});
 if(!r.ok)throw new Error('无法换取登录凭据，请重新登录');
 const data:TokenSet=await r.json();
 if(typeof data.access_token!=='string'||data.token_type?.toLowerCase()!=='bearer')throw new Error('身份服务未返回有效访问凭据');
 sessionStorage.removeItem('uap.login.recovery');
 if(typeof pending.returnHash==='string'&&['#/business','#/studio'].includes(pending.returnHash))history.replaceState({},'',location.pathname+pending.returnHash);
 return data;
}
