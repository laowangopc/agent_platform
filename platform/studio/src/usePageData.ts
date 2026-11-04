import {useCallback,useEffect,useRef,useState} from 'react';
import {api,enc} from './api';
import type {Data} from './api';
import {pageObjectType} from './pageRuntime';
import {errorMessage} from './display';

/** Page statistics and the main selector share authorized HTTP data, with no stale cross-page results. */
export default function usePageData(pkg:Data,page:Data|undefined,business:boolean,identityKey:string){
 const root=pageObjectType(pkg,page);
 const requested=Array.from(new Set([root,...(page?.layout||[])
  .filter((c:Data)=>c.component==='statistic').map((c:Data)=>c.binding?.objectType||root)].filter(Boolean))) as string[];
 const typesKey=JSON.stringify(requested),key=JSON.stringify([pkg.id,pkg.version,page?.id,typesKey,business,identityKey]);
 const generation=useRef(0);
 const [state,setState]=useState<{key:string;records:Record<string,Data[]>;denied:string[];loading:boolean;error:string;revision:number}>({key:'',records:{},denied:[],loading:false,error:'',revision:0});
 const load=useCallback(async()=>{
  const current=++generation.current;
  setState(previous=>({key,records:{},denied:[],loading:true,error:'',revision:previous.key===key?previous.revision:0}));
  const records:Record<string,Data[]>={},denied:string[]=[],types=JSON.parse(typesKey) as string[];
  try{
   // Bound concurrency even for large authored layouts.
   for(let start=0;start<types.length&&current===generation.current;start+=8)await Promise.all(types.slice(start,start+8).map(async type=>{
    const path=business?'/business/apps/'+enc(pkg.id)+'/objects/'+enc(type)+'?appVersion='+enc(pkg.version):'/objects/'+enc(type)+'?packageId='+enc(pkg.id)+'&version='+enc(pkg.version);
    try{records[type]=await api<Data[]>(path);}catch(error){if((error as {status?:number})?.status===403)denied.push(type);else throw error;}
   }));
   if(current===generation.current)setState({key,records,denied,loading:false,error:denied.includes(root)?'你无权查看此页面的业务记录。':'',revision:current});
  }catch(error){if(current===generation.current)setState({key,records:{},denied:[],loading:false,error:errorMessage(error),revision:current});}
 },[key,typesKey,pkg.id,pkg.version,business,root]);
 useEffect(()=>{void load();return ()=>{generation.current++;};},[load]);
 const active:typeof state=state.key===key?state:{key,records:{},denied:[],loading:true,error:'',revision:0};
 return {...active,root,rows:active.records[root]||[],load};
}
