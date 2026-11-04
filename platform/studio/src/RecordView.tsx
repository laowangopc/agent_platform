import {Descriptions,Space} from 'antd';
import {errorMessage,fieldLabel,valueLabel} from './display';

/** Read-only display of authorized metadata. Protocol keys and original JSON stay unchanged. */
export default function RecordView({value,field,depth=0}:{value:unknown;field?:string;depth?:number}){
 if(value===null||value===undefined||typeof value!=='object')return <>{field==='message'||field==='error'?errorMessage(value):valueLabel(value,field)}</>;
 if(depth>3)return <details><summary>展开详细记录</summary><RecordView value={value} field={field}/></details>;
 if(Array.isArray(value))return value.length?<Space direction="vertical" style={{width:'100%'}}>{value.slice(0,30).map((item,index)=><div key={index}><RecordView value={item} field={field} depth={depth+1}/></div>)}{value.length>30&&<details><summary>另有 {value.length-30} 项记录</summary><RecordView value={value.slice(30)} field={field} depth={depth}/></details>}</Space>:<>暂无记录</>;
 const entries=Object.entries(value);
 return entries.length?<Descriptions size="small" column={1} bordered items={entries.map(([key,item])=>({key,label:<span title={key}>{fieldLabel(key)}</span>,children:<RecordView value={item} field={key} depth={depth+1}/>}))}/>:<>暂无记录</>;
}
