import {useState} from 'react';
import {Select} from 'antd';
import {type Data} from './api';
import useCollection from './useCollection';
import useDebouncedValue from './useDebouncedValue';
import {statusLabel} from './display';

export default function PackageSelect({value,onChange,selected}:{value:string;onChange:(value:string)=>void;selected?:Data}){
 const [search,setSearch]=useState(''),query=useDebouncedValue(search),data=useCollection('packages',{q:query,limit:50});
 const rows=selected&&!data.items.some(row=>row.id+'@'+row.version===value)?[selected,...data.items]:data.items;
 return <Select showSearch filterOption={false} onSearch={setSearch} aria-label="当前应用" className="package-select" value={value||undefined} placeholder="选择应用" onChange={onChange} loading={data.loading} notFoundContent={data.error||'没有匹配的应用'} options={rows.map(p=>({value:p.id+'@'+p.version,label:p.name+' · '+p.version+' · '+statusLabel(p.status)}))} popupRender={menu=><>{menu}<div className="select-more" onMouseDown={e=>e.preventDefault()}><button disabled={data.page<=1||data.loading} onClick={()=>{void data.previous();}}>上一批</button><span>第 {data.page} 批</span><button disabled={!data.hasMore||data.loading} onClick={()=>{void data.next();}}>下一批</button></div></>}/>;
}
