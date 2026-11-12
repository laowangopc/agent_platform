import {useState} from 'react';
import {Alert,Space,Table} from 'antd';
import type {TableProps} from 'antd';
import type {Data} from './api';
import useCollection from './useCollection';
import useDebouncedValue from './useDebouncedValue';
import {CollectionPager,CollectionSearch,HistoryToggle} from './CollectionControls';

export default function PagedTable({kind,query={},history=false,...props}:TableProps<Data>&{kind:string;query?:Record<string,unknown>;history?:boolean}){
 const [search,setSearch]=useState(''),[size,setSize]=useState(20),[archived,setArchived]=useState(false),q=useDebouncedValue(search);
 const data=useCollection(kind,{...query,q,limit:size,includeArchived:archived});
 return <><Space wrap className="collection-toolbar"><CollectionSearch value={search} onChange={setSearch}/>{history&&<HistoryToggle checked={archived} onChange={setArchived}/>}</Space>{data.error&&<Alert type="error" message={data.error}/>}<Table {...props} dataSource={data.items} loading={data.loading} pagination={false}/><CollectionPager data={data} size={size} onSizeChange={setSize}/></>;
}
