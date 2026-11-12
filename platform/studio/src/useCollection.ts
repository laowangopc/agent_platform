import {useCallback,useEffect,useRef,useState} from 'react';
import {api,type Data} from './api';
import {errorMessage} from './display';

export interface CollectionResult {items:Data[];hasMore:boolean;nextCursor:string;limit:number;agentRuntime?:Data;browserExecutor?:Data;}
export function collectionPath(kind:string,query:Record<string,unknown>={}){
 const params=new URLSearchParams();for(const [key,value] of Object.entries(query))if(value!==undefined&&value!==null&&value!=='')params.set(key,String(value));
 return (kind==='design-assets'?'/workbench/design/assets':'/data/'+encodeURIComponent(kind))+'?'+params.toString();
}
/** Only the active page is kept. A query change invalidates cursors and late responses. */
export default function useCollection(kind:string,query:Record<string,unknown>={},enabled=true){
 const queryKey=JSON.stringify(Object.entries(query).sort(([a],[b])=>a.localeCompare(b))),scope=kind+':'+queryKey;
 const [state,setState]=useState<{scope:string;result:CollectionResult;page:number;cursors:string[];loading:boolean;error:string}>({scope,result:{items:[],hasMore:false,nextCursor:'',limit:Number(query.limit)||20},page:1,cursors:[''],loading:false,error:''});
 const ticket=useRef(0),current=useRef(scope),controller=useRef<AbortController|undefined>(undefined);current.current=scope;
 const load=useCallback(async(page=1,cursors=[''])=>{
  if(!enabled)return;controller.current?.abort();const abort=new AbortController();controller.current=abort;const id=++ticket.current,captured=scope;setState(s=>({...s,scope,page,cursors,loading:true,error:'',result:s.scope===scope&&s.page===page?s.result:{items:[],hasMore:false,nextCursor:'',limit:Number(query.limit)||20}}));
  try{const result=await api<CollectionResult>(collectionPath(kind,{...Object.fromEntries(JSON.parse(queryKey)),cursor:cursors[page-1]}),undefined,undefined,abort.signal);if(id===ticket.current&&current.current===captured)setState({scope,result,page,cursors,loading:false,error:''});}
  catch(e){if(id===ticket.current&&current.current===captured)setState(s=>({...s,loading:false,error:errorMessage(e)}));}
 },[scope,enabled,kind,queryKey]);
 useEffect(()=>{void load();return()=>{ticket.current++;controller.current?.abort();};},[load]);
 const active=state.scope===scope?state:{...state,scope,result:{items:[],hasMore:false,nextCursor:'',limit:Number(query.limit)||20},page:1,cursors:[''],loading:enabled,error:''};
 const next=()=>{if(active.loading||!active.result.hasMore)return;const cursors=[...active.cursors.slice(0,active.page),active.result.nextCursor];return load(active.page+1,cursors);};
 const previous=()=>{if(active.page>1&&!active.loading)return load(active.page-1,active.cursors);};
 return {...active.result,page:active.page,revision:ticket.current,loading:active.loading,error:active.error,next,previous,reload:()=>load(active.page,active.cursors),restart:()=>load()};
}
