import {useEffect,useRef} from 'react';
import {Alert} from 'antd';
import {mountWorkbench,type WorkbenchController,type WorkbenchDestination} from 'virtual:uap-workbench';
import {authorizedResponse,type Data} from './api';
import {errorMessage} from './display';
import {platformAccess} from './accessModel';

export default function ExecutionWorkbench({who,destination}:{who:Data;destination?:WorkbenchDestination}){
 const host=useRef<HTMLDivElement>(null),controller=useRef<WorkbenchController|undefined>(undefined);
 const access=platformAccess(who),sessionKey=JSON.stringify([who.tenantId,who.subject,access.roles]);
 const requested=useRef(destination),applied=useRef(destination);requested.current=destination;
 useEffect(()=>{
  if(!host.current||!platformAccess(who).canStudio||platformAccess(who).strategyOnly)return;
  const mounted=mountWorkbench(host.current,{request:authorizedResponse,identity:who,sessionKey,errorMessage,initial:requested.current});
  controller.current=mounted;applied.current=requested.current;
  return()=>{controller.current=undefined;mounted.dispose();};
 },[sessionKey]);
 useEffect(()=>{if(destination&&destination!==applied.current){controller.current?.navigate(destination);applied.current=destination;}},[destination]);
 if(!access.canStudio||access.strategyOnly)return <Alert type="warning" message="当前账号尚未开通执行工作台权限，请联系管理员。"/>;
 return <div className="execution-workbench" ref={host} data-workbench-shell="studio"/>;
}
