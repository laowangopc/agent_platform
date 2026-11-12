import {useState} from 'react';
import {Alert,Button,Input,InputNumber,Select} from 'antd';
import {DeleteOutlined,PlusOutlined} from '@ant-design/icons';
import type {Data} from './api';
import {fieldLabel} from './display';
import JsonEditor from './JsonEditor';
import {JsonFormFields} from './JsonEditor';
import BusinessForm,{unsupportedFields} from './BusinessForm';

/** A mapping defines where an existing field is read; it never creates business input fields. */
export function FieldMappingForm({value,onChange,fields}:{value:Data;onChange:(value:Data)=>void;fields:Data[]}){
 const [choice,setChoice]=useState<string>(),[current,setPage]=useState(0);
 if(!value||typeof value!=='object'||Array.isArray(value))return <Alert type="warning" message="原映射结构已保留，请在编辑代码中核对。"/>;
 const rows=Object.entries(value),remaining=fields.filter(f=>!Object.hasOwn(value,f.name)),selected=remaining.some(f=>f.name===choice)?choice:remaining[0]?.name,page=Math.min(current,Math.max(0,Math.ceil(rows.length/10)-1));
 return <div className="contract-map" data-contract-form="field-mapping">{rows.slice(page*10,(page+1)*10).map(([key,source])=>{const field=fields.find(f=>f.name===key);return <div className="contract-map-row" key={key}><div><label>{fieldLabel(key,field?.label)}</label>{typeof source==='string'?<Input aria-label={fieldLabel(key,field?.label)+'的来源字段'} value={source} onChange={e=>onChange({...value,[key]:e.target.value})}/>:<pre>{JSON.stringify(source,null,2)}</pre>}</div><Button type="text" danger aria-label={'删除字段映射 '+fieldLabel(key,field?.label)} icon={<DeleteOutlined aria-hidden="true"/>} onClick={()=>onChange(Object.fromEntries(Object.entries(value).filter(([name])=>name!==key)))}/></div>;})}{rows.length>10&&<div className="collection-pager"><span>第 {page+1} 页 · 共 {rows.length} 项</span><span><Button disabled={!page} onClick={()=>setPage(page-1)}>上一页</Button><Button disabled={(page+1)*10>=rows.length} onClick={()=>setPage(page+1)}>下一页</Button></span></div>}<div className="policy-inline-actions"><Select aria-label="要映射的业务字段" style={{minWidth:180,flex:1}} value={selected} onChange={setChoice} options={remaining.map(f=>({value:f.name,label:fieldLabel(f.name,f.label)}))}/><Button size="small" disabled={!selected} icon={<PlusOutlined aria-hidden="true"/>} onClick={()=>{if(selected){setPage(Math.floor(rows.length/10));onChange({...value,[selected]:''});}}}>添加字段映射</Button></div></div>;
}

function FieldFilters({value,onChange,fields}:{value:Data;onChange:(value:Data)=>void;fields:Data[]}){
 const [choice,setChoice]=useState<string>(),[currentPage,setPage]=useState(0);
 if(!value||typeof value!=='object'||Array.isArray(value))return <Alert type="warning" message="原筛选值已保留，请在编辑代码中核对。"/>;
 const rows=Object.entries(value),remaining=fields.filter(f=>!Object.hasOwn(value,f.name)),selected=remaining.some(f=>f.name===choice)?choice:remaining[0]?.name,page=Math.min(currentPage,Math.max(0,Math.ceil(rows.length/10)-1));
 return <div className="contract-map">{rows.slice(page*10,(page+1)*10).map(([key,current])=>{const field=fields.find(f=>f.name===key),label=fieldLabel(key,field?.label),set=(next:unknown)=>onChange({...value,[key]:next});return <div className="contract-map-row" key={key}><div><label>{label}</label>{typeof current==='boolean'?<Select aria-label={label+'的筛选值'} value={current} options={[{value:true,label:'是'},{value:false,label:'否'}]} onChange={set} style={{width:'100%'}}/>:typeof current==='number'?<InputNumber aria-label={label+'的筛选值'} value={current} changeOnBlur={false} onChange={set} style={{width:'100%'}}/>:typeof current==='string'?<Input aria-label={label+'的筛选值'} value={current} onChange={e=>set(e.target.value)}/>:<pre>{JSON.stringify(current,null,2)}</pre>}</div><Button type="text" danger aria-label={'删除筛选 '+label} icon={<DeleteOutlined aria-hidden="true"/>} onClick={()=>onChange(Object.fromEntries(rows.filter(([name])=>name!==key)))}/></div>;})}{rows.length>10&&<div className="collection-pager"><span>第 {page+1} 页 · 共 {rows.length} 项</span><span><Button disabled={!page} onClick={()=>setPage(page-1)}>上一页</Button><Button disabled={(page+1)*10>=rows.length} onClick={()=>setPage(page+1)}>下一页</Button></span></div>}<div className="policy-inline-actions"><Select aria-label="要筛选的业务字段" value={selected} onChange={setChoice} style={{minWidth:160,flex:1}} options={remaining.map(f=>({value:f.name,label:fieldLabel(f.name,f.label)}))}/><Button size="small" disabled={!selected} onClick={()=>{const field=fields.find(f=>f.name===selected);if(field){setPage(Math.floor(rows.length/10));onChange({...value,[field.name]:field.type==='boolean'?false:['integer','number'].includes(field.type)?0:''});}}}>添加筛选条件</Button></div></div>;
}
export function PageQueryForm({value,onChange,fields}:{value:Data;onChange:(value:Data)=>void;fields:Data[]}){
 if(!value||typeof value!=='object'||Array.isArray(value))return <Alert type="warning" message="原查询结构已保留，请在编辑代码中核对。"/>;
 return <div data-contract-form="page-query"><JsonFormFields guide="page-query" fields={['objectId']} value={Object.fromEntries(Object.entries(value).filter(([key])=>key==='objectId'))} onChange={next=>onChange({...Object.fromEntries(Object.entries(value).filter(([key])=>key!=='objectId')),...next})}/><details className="schema-detail-section"><summary>字段筛选</summary><FieldFilters fields={fields} value={value.filter??{}} onChange={filter=>onChange({...value,filter})}/></details></div>;
}
export function PageBindingForm({value,onChange,fields}:{value:Data;onChange:(value:Data)=>void;fields:Data[]}){
 if(!value||typeof value!=='object'||Array.isArray(value))return <Alert type="warning" message="原数据设置已保留，请在编辑代码中核对。"/>;
 return <div data-contract-form="page-binding"><JsonFormFields guide="page-binding" fields={['objectType','columns','groupBy','valueField','aggregate','scope','precision','pageSize']} value={Object.fromEntries(Object.entries(value).filter(([key])=>!['query','filter'].includes(key)))} onChange={next=>onChange({...next,...(Object.hasOwn(value,'query')?{query:value.query}:{}),...(Object.hasOwn(value,'filter')?{filter:value.filter}:{})})}/><details className="schema-detail-section"><summary>查询条件</summary><PageQueryForm fields={fields} value={value.query??{}} onChange={query=>onChange({...value,query})}/></details><details className="schema-detail-section"><summary>额外字段筛选</summary><FieldFilters fields={fields} value={value.filter??{}} onChange={filter=>onChange({...value,filter})}/></details></div>;
}

/** Business input fields follow the selected schema; advanced free values explicitly select a value type. */
export default function SchemaInputEditor({schema,value,onChange,label='业务输入'}:{schema?:Data|boolean;value:Data;onChange:(value:Data)=>void;label?:string}){
 const record=schema&&typeof schema==='object'?schema:undefined,hasFields=!!record&&Object.keys(record.properties??{}).length>0;
 return <JsonEditor label={label} rootType="object" valueMode="custom" value={value} onChange={onChange} renderForm={hasFields&&!unsupportedFields(schema!).length?(v,set)=><BusinessForm schema={schema!} value={v} onChange={set}/>:undefined}/>;
}
