/** Same-origin recovery only; no identity cookies, form values or tokens are read. */
(() => {
 const root=document.querySelector('[data-uap-login-recovery="session"]');
 if(!root)return;
 const link=document.getElementById('uap-login-return'),status=document.getElementById('uap-login-recovery-status');
 if(!link||!status)return;
 const key='uap.login.recovery',target=new URL('/platform/?reauth=1',location.origin);
 const blocked=()=>{status.textContent=status.dataset.blockedText;root.dataset.recoveryState='manual';};
 try{
  const pending=JSON.parse(sessionStorage.getItem('uap.oidc.pending')||'null');
  if(['#/business','#/studio'].includes(pending?.returnHash))target.hash=pending.returnHash;
  link.href=target.href;
  const now=Date.now(),previous=JSON.parse(sessionStorage.getItem(key)||'null');
  if(previous&&(!Number.isFinite(previous.at)||now-previous.at<60000)){blocked();return;}
  // Persist the guard before leaving. If storage is unavailable, retain a manual link.
  sessionStorage.setItem(key,JSON.stringify({at:now}));
  root.dataset.recoveryState='redirecting';
  location.replace(target.href);
 }catch{blocked();}
})();
