import {Button,Input,Select,Space,Switch} from 'antd';
import type useCollection from './useCollection';
export function CollectionSearch({value,onChange,label='搜索列表'}:{value:string;onChange:(value:string)=>void;label?:string}){return <Input.Search aria-label={label} allowClear value={value} onChange={e=>onChange(e.target.value)} placeholder="名称、编号或状态" style={{width:'min(320px,100%)'}}/>;}
export function CollectionPager({data,size,onSizeChange,label='列表分页'}:{data:ReturnType<typeof useCollection>;size?:number;onSizeChange?:(size:number)=>void;label?:string}){
 return <div className="collection-pager" role="group" aria-label={label}><span role="status">第 {data.page} 页 · 本页 {data.items.length} 条</span><Space wrap>{onSizeChange&&<Select aria-label="每页数量" value={size||20} onChange={onSizeChange} options={[10,20,50,100].map(n=>({value:n,label:n+' 条 / 页'}))}/>}<Button disabled={data.loading||data.page<=1} onClick={data.previous}>上一页</Button><Button disabled={data.loading||!data.hasMore} onClick={data.next}>下一页</Button></Space></div>;
}
export function HistoryToggle({checked,onChange}:{checked:boolean;onChange:(value:boolean)=>void}){return <label className="collection-history-toggle"><Switch size="small" checked={checked} onChange={onChange}/><span>包含历史记录</span></label>;}
