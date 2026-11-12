import {createContext,useCallback,useContext,useId,useLayoutEffect,useMemo,useRef,useState,type ReactNode} from 'react';
import {Button} from 'antd';
import {ReloadOutlined} from '@ant-design/icons';

type Action={id:string;run:()=>unknown;busy:boolean;disabled:boolean};
type Registry={action:Action|undefined;register:(action:Action)=>void;remove:(id:string)=>void};
const RefreshContext=createContext<Registry|undefined>(undefined);

/** A page owns one header action; modules provide the actual refresh without remounting. */
export function PageRefreshProvider({children}:{children:ReactNode}){
 const [action,setAction]=useState<Action>();
 const register=useCallback((value:Action)=>setAction(value),[]);
 const remove=useCallback((id:string)=>setAction(current=>current?.id===id?undefined:current),[]);
 const value=useMemo(()=>({action,register,remove}),[action,register,remove]);
 return <RefreshContext.Provider value={value}>{children}</RefreshContext.Provider>;
}

/** The latest callback stays current while drafts, filters and selection remain mounted. */
export function usePageRefresh(run:()=>unknown,busy=false,disabled=false,active=true){
 const context=useContext(RefreshContext),id=useId(),latest=useRef(run);latest.current=run;
 const register=context?.register,remove=context?.remove;
 useLayoutEffect(()=>{
  if(!register||!remove||!active)return;
  register({id,run:()=>latest.current(),busy,disabled});
  return()=>remove(id);
 },[register,remove,id,busy,disabled,active]);
 return !!context;
}

export function PageRefreshButton({fallback,loading=false}:{fallback:()=>unknown;loading?:boolean}){
 const context=useContext(RefreshContext),[pending,setPending]=useState(false),active=useRef(false);
 const action=context?.action,busy=pending||(action? action.busy:loading);
 async function refresh(){
  if(active.current||busy||action?.disabled)return;
  active.current=true;setPending(true);
  try{await (action?action.run():fallback());}finally{active.current=false;setPending(false);}
 }
 return <Button className="page-refresh" aria-label="刷新" aria-busy={busy} icon={<ReloadOutlined aria-hidden="true"/>} loading={busy} disabled={busy||action?.disabled} onClick={()=>void refresh()}>刷新</Button>;
}
