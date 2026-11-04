import {Button,Input,InputNumber,Select,Space,Switch,Table} from 'antd';
import {DeleteOutlined,PlusOutlined} from '@ant-design/icons';
import {Data} from './api';
import {JsonEditor} from './EditorParts';

/** The form and optional JSON view edit the same JSON Schema value. */
export default function SchemaFields({value,onChange}:{value:Data;onChange:(value:Data)=>void}){
 const entries=Object.entries(value.properties||{}).map(([id,field])=>({id,...field as Data}));
 function edit(oldId:string,patch:Data){const row=entries.find(field=>field.id===oldId)!;const next={...row,...patch},properties={...value.properties};delete properties[oldId];const {id,...definition}=next;properties[id]=definition;onChange({...value,type:'object',properties,required:(value.required||[]).map((key:string)=>key===oldId?id:key)});}
 function add(){let n=1;while(value.properties?.['field'+n])n++;onChange({...value,type:'object',properties:{...value.properties,['field'+n]:{title:'新字段',type:'string'}}});}
 const limits=(row:Data)=><details><summary>默认值与约束</summary><div style={{minWidth:200}}><label>默认值</label>{row.type==='boolean'?<Select allowClear value={row.default} style={{width:'100%'}} onChange={v=>edit(row.id,{default:v})} options={[{value:true,label:'是'},{value:false,label:'否'}]}/>:['number','integer'].includes(row.type)?<InputNumber style={{width:'100%'}} value={row.default} onChange={v=>edit(row.id,{default:v??undefined})}/>:<Input value={typeof row.default==='string'?row.default:''} onChange={e=>edit(row.id,{default:e.target.value||undefined})}/>} {['number','integer'].includes(row.type)&&<><label>最小值</label><InputNumber style={{width:'100%'}} value={row.minimum} onChange={v=>edit(row.id,{minimum:v??undefined})}/><label>最大值</label><InputNumber style={{width:'100%'}} value={row.maximum} onChange={v=>edit(row.id,{maximum:v??undefined})}/></>}{row.type==='string'&&<><label>允许选项（每行一项）</label><Input.TextArea rows={3} value={(row.enum||[]).join('\n')} onChange={e=>edit(row.id,{enum:e.target.value?e.target.value.split('\n'):undefined})}/></>}</div></details>;
 return <><Table size="small" rowKey="id" pagination={false} dataSource={entries} scroll={{x:950}} columns={[
 {title:'字段标识',render:(_:unknown,row:Data)=><Input aria-label="字段标识" defaultValue={row.id} onBlur={e=>{if(e.target.value!==row.id)edit(row.id,{id:e.target.value});}}/>},
 {title:'中文名称',render:(_:unknown,row:Data)=><Input value={row.title||''} onChange={e=>edit(row.id,{title:e.target.value})}/>},
 {title:'类型',width:150,render:(_:unknown,row:Data)=><Select style={{width:140}} value={row.type||'string'} onChange={type=>edit(row.id,{type,...(type==='array'?{items:{type:'string'}}:{})})} options={[['string','文本'],['number','数值'],['integer','整数'],['boolean','是/否'],['array','文本列表'],['object','对象']].map(([value,label])=>({value,label}))}/>},
 {title:'必填',width:70,render:(_:unknown,row:Data)=><Switch checked={(value.required||[]).includes(row.id)} onChange={required=>onChange({...value,required:required?[...new Set([...(value.required||[]),row.id])]:(value.required||[]).filter((key:string)=>key!==row.id)})}/>},
 {title:'说明',render:(_:unknown,row:Data)=><Input value={row.description||''} onChange={e=>edit(row.id,{description:e.target.value})}/>},
 {title:'约束',width:115,render:(_:unknown,row:Data)=>limits(row)},
 {title:'',width:45,render:(_:unknown,row:Data)=><Button danger type="text" aria-label={'删除字段'+row.id} icon={<DeleteOutlined/>} onClick={()=>{const properties={...value.properties};delete properties[row.id];onChange({...value,properties,required:(value.required||[]).filter((key:string)=>key!==row.id)});}}/>}
 ]}/><Space style={{marginTop:12}}><Button icon={<PlusOutlined/>} onClick={add}>添加字段</Button></Space><details style={{marginTop:12}}><summary>高级：完整 JSON Schema</summary><JsonEditor value={value} onChange={onChange}/></details></>;
}
