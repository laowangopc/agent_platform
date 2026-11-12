import {useState} from 'react';
import {Button,Descriptions,Space} from 'antd';
import {errorMessage,fieldLabel,valueLabel} from './display';

/** Read-only display of authorized metadata. Protocol keys and original JSON stay unchanged. */
export default function RecordView({value,field,depth=0}:{value:unknown;field?:string;depth?:number}){
 if(value===null||value===undefined||typeof value!=='object')return <>{field==='message'||field==='error'?errorMessage(value):valueLabel(value,field)}</>;
 if(depth>3)return <DeferredRecord value={value} field={field}/>;
 if(Array.isArray(value))return <RecordArray value={value} field={field} depth={depth}/>;
 return <RecordObject value={value} depth={depth}/>;
}
function DeferredRecord({value,field}:{value:unknown;field?:string}){const [open,setOpen]=useState(false);return <details onToggle={e=>setOpen(e.currentTarget.open)}><summary>展开详细记录</summary>{open&&<RecordView value={value} field={field}/>}</details>;}
function RecordArray({value,field,depth}:{value:unknown[];field?:string;depth:number}){const [current,setCurrent]=useState(0),page=Math.min(current,Math.max(0,Math.ceil(value.length/20)-1));return value.length?<Space direction="vertical" style={{width:'100%'}}>{value.slice(page*20,(page+1)*20).map((item,index)=><div key={page*20+index}><RecordView value={item} field={field} depth={depth+1}/></div>)}{value.length>20&&<Space><Button size="small" disabled={!page} onClick={()=>setCurrent(page-1)}>上一页</Button><span>第 {page+1} 页 · 共 {value.length} 项</span><Button size="small" disabled={(page+1)*20>=value.length} onClick={()=>setCurrent(page+1)}>下一页</Button></Space>}</Space>:<>暂无记录</>;}
function RecordObject({value,depth}:{value:object;depth:number}){
 const [count,setCount]=useState(20),all=Object.entries(value),entries=all.slice(0,count);
 return entries.length?<><Descriptions size="small" column={1} bordered items={entries.map(([key,item])=>({key,label:<span title={key}>{fieldLabel(key)}</span>,children:<RecordView value={item} field={key} depth={depth+1}/>}))}/>{all.length>count&&<Button type="link" onClick={()=>setCount(count+20)}>继续查看字段（剩余 {all.length-count} 项）</Button>}</>:<>暂无记录</>;
}
