// Same source supports a dedicated origin and a shared-host path prefix.
export function deploymentPath(path:string){
 const base=(typeof document==='undefined'?'':document.querySelector('meta[name="uap-base"]')?.getAttribute('content')||'').replace(/\/$/,'');
 return path.startsWith('/')?base+path:path;
}
