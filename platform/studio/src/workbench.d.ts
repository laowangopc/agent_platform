declare module 'virtual:uap-workbench'{
 export interface WorkbenchDestination {page?:string;assetKind?:string;runId?:string;revision?:number;}
 export interface WorkbenchBridge {
  request:(path:string,init?:RequestInit)=>Promise<Response>;
  identity:{tenantId?:string;subject?:string;roles?:string[]};
  sessionKey:string;
  errorMessage:(error:unknown)=>string;
  initial?:WorkbenchDestination;
 }
 export interface WorkbenchController {navigate:(destination:WorkbenchDestination)=>void;dispose:()=>void;}
 export function mountWorkbench(host:HTMLElement,bridge:WorkbenchBridge):WorkbenchController;
}
