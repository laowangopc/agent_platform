import {Alert,Button,Checkbox,Input,Select,Space,Table} from 'antd';
import {DeleteOutlined,PlusOutlined} from '@ant-design/icons';
import {useState} from 'react';
import {Asset,DomainPackage} from './domain';
import {CARDINALITIES,CHARACTERISTICS,availableFields,newRelationship,relationshipIssues} from './relationshipModel';

/** Phase 4 slice 4 item 1: relationships between object types, each backed by one reference field. */
export default function RelationshipEditor({pkg,onChange}:{pkg:DomainPackage;onChange:(patch:Partial<DomainPackage>)=>void}){
 const rows:Asset[]=pkg.relationships||[],types:Asset[]=pkg.objectTypes||[];
 const [pick,setPick]=useState<string>();
 const set=(next:Asset[])=>onChange({relationships:next});
 const put=(i:number,value:Asset)=>set(rows.map((r,j)=>j===i?value:r));
 const free=availableFields(types,rows),issues=relationshipIssues(types,rows);
 const typeName=(id:string)=>types.find(t=>t.id===id)?.name||id;
 return <>
  <Alert type="info" showIcon message="关系建立在对象的关联字段上。未在这里列出的关联字段按默认关系处理（多对一）。点击“业务资料规则”中的“从对象模型更新定义”，由语义引擎生成关系公理与数据约束。"/>
  {issues.length>0&&<Alert style={{marginTop:12}} type="warning" showIcon message="关系设置还有问题" description={<ul>{issues.map(x=><li key={x}>{x}</li>)}</ul>}/>}
  <div className="toolbar"><Space wrap><Select style={{minWidth:320}} placeholder="选择一个关联字段" value={pick} onChange={setPick} options={free.map(f=>({value:f.source+'.'+f.sourceField,label:f.label}))}/><Button icon={<PlusOutlined aria-hidden="true"/>} disabled={!pick} onClick={()=>{if(!pick)return;set([...rows,newRelationship(types,rows,pick)]);setPick(undefined);}}>添加关系</Button></Space></div>
  <Table rowKey={r=>r.source+'.'+r.sourceField} dataSource={rows} pagination={false} size="small" scroll={{x:1200}} columns={[
   {title:'关系',width:220,render:(_:unknown,r:Asset,i:number)=><Space direction="vertical"><Input aria-label="关系编号" value={r.id} onChange={e=>put(i,{...r,id:e.target.value})}/><Input aria-label="关系名称" placeholder="名称，例如：持有人" value={r.label||''} onChange={e=>put(i,{...r,label:e.target.value})}/></Space>},
   {title:'两端',width:220,render:(_:unknown,r:Asset)=><span>{typeName(r.source)} · {r.sourceField} → {typeName(r.target)}</span>},
   {title:'数量',width:260,render:(_:unknown,r:Asset,i:number)=><Select aria-label="关系数量" style={{width:250}} value={r.cardinality||'many'} onChange={cardinality=>put(i,{...r,cardinality})} options={CARDINALITIES.map(c=>({value:c.value,label:c.label}))}/>},
   {title:'反向',width:260,render:(_:unknown,r:Asset,i:number)=><Space direction="vertical"><Input aria-label="反向编号" placeholder="反向编号（可选）" value={r.inverse?.id||''} onChange={e=>{const id=e.target.value;const {inverse,...rest}=r;put(i,id?{...rest,inverse:{...(inverse||{}),id}}:rest);}}/>{r.inverse&&<Input aria-label="反向名称" placeholder="反向名称，例如：持有" value={r.inverse.label||''} onChange={e=>put(i,{...r,inverse:{...r.inverse,label:e.target.value}})}/>}{r.inverse&&<Checkbox checked={!!r.inverse.required} onChange={e=>put(i,{...r,inverse:{...r.inverse,required:e.target.checked}})}>每个{typeName(r.target)}至少关联一个</Checkbox>}</Space>},
   {title:'特征',width:220,render:(_:unknown,r:Asset,i:number)=><Select aria-label="关系特征" mode="multiple" style={{width:210}} value={r.characteristics||[]} onChange={characteristics=>put(i,{...r,characteristics})} options={CHARACTERISTICS.map(c=>({value:c.value,label:c.label}))}/>},
   {title:'关系属性',width:200,render:(_:unknown,r:Asset,i:number)=><Select aria-label="关联对象类型" allowClear placeholder="无" style={{width:190}} value={r.linkObjectType} onChange={linkObjectType=>{const {linkObjectType:_old,...rest}=r;put(i,linkObjectType?{...rest,linkObjectType}:rest);}} options={types.filter(t=>t.id!==r.source&&t.id!==r.target).map(t=>({value:t.id,label:t.name||t.id}))}/>},
   {title:'',width:60,render:(_:unknown,_r:Asset,i:number)=><Button aria-label="删除关系" icon={<DeleteOutlined aria-hidden="true"/>} onClick={()=>set(rows.filter((_x,j)=>j!==i))}/>},
  ]}/>
 </>;
}
