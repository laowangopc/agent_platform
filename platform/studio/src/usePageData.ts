import {useState} from 'react';
import type {Data} from './api';
import {pageObjectType} from './pageRuntime';
import useCollection from './useCollection';
import useDebouncedValue from './useDebouncedValue';

/** A selector reads a bounded page; aggregate components query the server independently. */
export default function usePageData(pkg:Data,page:Data|undefined,business:boolean,identityKey:string){
 const root=pageObjectType(pkg,page),[search,setSearch]=useState(''),q=useDebouncedValue(search);
 const enabled=!!root&&(page?.layout||[]).some((c:Data)=>['field','action'].includes(c.component));
 const data=useCollection('objects',{packageId:pkg.id,version:pkg.version,type:root,business,identityKey,viewQuery:JSON.stringify(page?.query||{}),limit:50,q},enabled);
 const key=JSON.stringify([pkg.id,pkg.version,page?.id,business,identityKey]);
 return {...data,key,business,records:{[root]:data.items},denied:[],root,rows:data.items,load:data.reload,setSearch};
}
