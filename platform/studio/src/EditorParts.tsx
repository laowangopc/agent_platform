import {useEffect,useState} from 'react';
import {Alert,Button,Empty,Input,Modal,Space} from 'antd';
import {DeleteOutlined,PlusOutlined} from '@ant-design/icons';
import {Asset} from './domain';
export function JsonEditor({value,onChange,rows=8,label='JSON 配置'}:{value:unknown;onChange:(v:any)=>void;rows?:number;label?:string}){
 const [text,setText]=useState(JSON.stringify(value??{},null,2)),[error,setError]=useState('');
 useEffect(()=>setText(JSON.stringify(value??{},null,2)),[value]);
 return <div className="json-editor"><Input.TextArea aria-label={label} className="mono" rows={rows} value={text} onChange={e=>{setText(e.target.value);try{const parsed=JSON.parse(e.target.value);setError('');onChange(parsed);}catch{setError('JSON 语法未完成，当前内容尚未写入定义。');}}}/>{error&&<Alert type="warning" message={error}/>}</div>;
}
export function AssetEditor({items,kind,onChange,create,children,showName=true}:{items:Asset[];kind:string;onChange:(v:Asset[])=>void;create:()=>Asset;children:(v:Asset,update:(v:Asset)=>void)=>React.ReactNode;showName?:boolean}){
 const [selected,setSelected]=useState(items[0]?.id||'');
 useEffect(()=>{if(!items.some(i=>i.id===selected))setSelected(items[0]?.id||'');},[items,selected]);
 const index=items.findIndex(i=>i.id===selected),value=items[index];
 return <div className="asset-editor"><div className="asset-rail"><div className="asset-rail-header"><strong>{kind}</strong><Button aria-label={'添加'+kind} type="text" icon={<PlusOutlined/>} onClick={()=>{const n=create();const ids=new Set(items.map(i=>i.id));let suffix=items.length+1;while(ids.has(n.id+'-'+suffix))suffix++;n.id=n.id+'-'+suffix;onChange([...items,n]);setSelected(n.id);}}/></div>{items.map(i=><button className={selected===i.id?'selected':''} key={i.id} onClick={()=>setSelected(i.id)}><strong>{i.name||i.id}</strong><small>{i.id}</small></button>)}{!items.length&&<small className="muted">点击 + 添加{kind}</small>}</div><div className="asset-content">{value?<><div className="asset-fields"><div><label>标识</label><Input value={value.id} onChange={e=>{const next=[...items];next[index]={...value,id:e.target.value};onChange(next);setSelected(e.target.value);}}/></div>{showName&&<div><label>名称</label><Input value={value.name||''} onChange={e=>onChange(items.map((v,i)=>i===index?{...v,name:e.target.value}:v))}/></div>}<Button danger type="text" icon={<DeleteOutlined/>} aria-label={'删除'+kind} onClick={()=>Modal.confirm({title:'删除 '+(value.name||value.id)+'？',content:'保存时会验证引用关系，请同时更新引用此资产的配置。',onOk:()=>onChange(items.filter((_,i)=>i!==index))})}/></div>{children(value,v=>onChange(items.map((o,i)=>i===index?v:o)))}</>:<Empty description={'添加'+kind+'后配置内容。'}/>}</div></div>;
}
export function FieldLabel({name,help,children}:{name:string;help?:string;children:React.ReactNode}){return <div className="editor-field"><label>{name}</label>{children}{help&&<small className="field-help">{help}</small>}</div>;}
export function SectionActions({children}:{children:React.ReactNode}){return <Space wrap style={{marginBottom:18}}>{children}</Space>;}
