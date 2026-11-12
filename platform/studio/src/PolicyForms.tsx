import {useEffect,useRef,useState} from 'react';
import {Alert,Button,Input,InputNumber,Select} from 'antd';
import {DeleteOutlined,PlusOutlined} from '@ant-design/icons';
import type {Data} from './api';
import {fieldLabel,roleLabel} from './display';
import FieldHelp from './FieldHelp';
import {actionPolicyIssue,appendPrecondition,objectPolicyIssue,patchConstraint,patchPolicy,policyRecord,policyRoles,putFieldRule,roleMode} from './policyFormModel';

function Label({label,help,example,children}:{label:string;help?:string;example?:unknown;children:React.ReactNode}){
 return <div className="policy-field"><div className="field-label-row"><label>{label}</label><FieldHelp label={label} help={help} example={example}/></div>{children}</div>;
}
function Original({value}:{value:unknown}){return <details className="schema-detail-section"><summary>查看原始配置</summary><pre className="schema-original-code">{JSON.stringify(value,null,2)}</pre></details>;}
function Roles({label,value,onChange}:{label:string;value:unknown;onChange:(v:string[]|undefined)=>void}){
 const [pending,setPending]=useState(false),sent=useRef(value);
 useEffect(()=>{if(value!==sent.current){sent.current=value;setPending(false);}},[value]);
 if(value!==undefined&&(!Array.isArray(value)||value.some(r=>typeof r!=='string')))return <Alert type="warning" showIcon message={label+'的原始格式需要在编辑代码中核对。'}/>;
 const rows=value as string[]|undefined,mode=pending&&!rows?.length?'restricted':roleMode(value),issue=pending&&!rows?.length?'请为'+label+'选择角色，或明确选择禁止此操作。':undefined;
 const commit=(next:string[]|undefined,draft=false)=>{sent.current=next;setPending(draft);onChange(next);};
 return <div className="policy-role" data-guidance-issue={issue}><Label label={label} help="沿用平台权限时不增加对象级角色限制；禁止此操作会明确保存为空角色列表。平台授权仍由服务端校验。"><Select aria-label={label} value={mode} style={{width:'100%'}} options={[{value:'inherit',label:'沿用平台权限'},{value:'restricted',label:'指定角色'},{value:'deny',label:'禁止此操作'}]} onChange={next=>commit(next==='inherit'?undefined:next==='deny'?[]:rows?.length?rows:[],next==='restricted')}/></Label>{mode==='restricted'&&<Select aria-label={label+'的角色'} aria-invalid={!!issue} mode="multiple" value={rows??[]} style={{width:'100%'}} maxTagCount="responsive" options={[...policyRoles,...(rows??[]).filter(r=>!(policyRoles as readonly string[]).includes(r))].map(value=>({value,label:roleLabel(value)}))} onChange={next=>commit(next,true)}/>}</div>;
}
function Pager({length,page,onChange}:{length:number;page:number;onChange:(page:number)=>void}){
 return length>5?<div className="collection-pager"><span>第 {page+1} 页 · 共 {length} 条</span><span><Button size="small" disabled={page===0} onClick={()=>onChange(page-1)}>上一页</Button><Button size="small" disabled={(page+1)*5>=length} onClick={()=>onChange(page+1)}>下一页</Button></span></div>:null;
}
function AllowedValues({value,onChange,type}:{value:unknown;onChange:(value:unknown[]|undefined)=>void;type:string}){
 const rows=value as unknown[]|undefined;
 if(rows!==undefined&&(!Array.isArray(rows)||rows.some(v=>v!==null&&typeof v==='object')))return <Original value={value}/>;
 if(!rows)return <Button size="small" onClick={()=>onChange([])}>限定允许内容</Button>;
 const numeric=['number','integer'].includes(type);
 return <div className="policy-allowed-values">{rows.map((v,index)=><div className="policy-value-row" key={index}>{numeric&&typeof v==='number'?<InputNumber aria-label={'允许内容 '+(index+1)} value={v} precision={type==='integer'?0:undefined} changeOnBlur={false} onChange={next=>onChange(rows.map((old,at)=>at===index?next:old))}/>:type==='boolean'&&typeof v==='boolean'?<Select aria-label={'允许内容 '+(index+1)} value={v} options={[{value:true,label:'是'},{value:false,label:'否'}]} onChange={next=>onChange(rows.map((old,at)=>at===index?next:old))}/>:typeof v==='string'?<Input aria-label={'允许内容 '+(index+1)} value={v} onChange={e=>onChange(rows.map((old,at)=>at===index?e.target.value:old))}/>:<span>{JSON.stringify(v)}</span>}<Button danger type="text" aria-label={'删除允许内容 '+(index+1)} icon={<DeleteOutlined aria-hidden="true"/>} onClick={()=>onChange(rows.filter((_,at)=>at!==index))}/></div>)}<div className="policy-inline-actions"><Button size="small" onClick={()=>onChange([...rows,numeric?0:type==='boolean'?false:''])}>添加允许内容</Button><Button size="small" type="text" onClick={()=>onChange(undefined)}>取消内容限定</Button></div></div>;
}
function FieldRules({value,fields,onChange}:{value:Data;fields:Data[];onChange:(value:Data)=>void}){
 const rules=policyRecord(value.fieldRules)?value.fieldRules:{},rows=Object.entries(rules),candidates=fields.filter(f=>!Object.hasOwn(rules,f.name));
 const [choice,setChoice]=useState<string>(),[chosenPage,setPage]=useState(0),selected=candidates.some(f=>f.name===choice)?choice:candidates[0]?.name,page=Math.min(chosenPage,Math.max(0,Math.ceil(rows.length/5)-1));
 if(value.fieldRules!==undefined&&!policyRecord(value.fieldRules))return <Original value={value.fieldRules}/>;
 return <div className="policy-rule-list">{rows.slice(page*5,(page+1)*5).map(([name,rule])=>{
  const f=fields.find(f=>f.name===name),label=fieldLabel(name,f?.label),record=policyRecord(rule);
  const set=(key:string,next:unknown)=>onChange(putFieldRule(value,name,patchConstraint(rule,key,next)));
  return <section className="policy-card" key={name}><div className="policy-card-heading"><strong>{label}</strong><Button type="text" danger aria-label={'删除填写限制 '+label} icon={<DeleteOutlined aria-hidden="true"/>} onClick={()=>onChange(putFieldRule(value,name,undefined))}/></div>{!record||!f?<Original value={rule}/>:<div className="json-form-grid">{(f.type==='string'?[['minLength','最少字数'],['maxLength','最多字数']]:['number','integer'].includes(f.type)?[['min','最小值'],['max','最大值']]:[]).map(([key,title])=><Label key={key} label={title}><InputNumber aria-label={label+'的'+title} value={rule[key]} min={key.endsWith('Length')?0:undefined} precision={key.endsWith('Length')?0:undefined} changeOnBlur={false} onChange={next=>set(key,next??undefined)} style={{width:'100%'}}/></Label>)}<div className="json-form-field-wide"><Label label="允许填写的内容" help="取消限定表示不额外限制内容；明确的空列表表示没有可填写选项。"><AllowedValues type={f.type} value={rule.enum} onChange={next=>set('enum',next)}/></Label></div></div>}</section>;
 })}<Pager length={rows.length} page={page} onChange={setPage}/><div className="policy-inline-actions"><Select aria-label="需要限制的填写项" style={{minWidth:160,flex:1}} value={selected} options={candidates.map(f=>({value:f.name,label:fieldLabel(f.name,f.label)}))} onChange={setChoice}/><Button size="small" icon={<PlusOutlined aria-hidden="true"/>} disabled={!selected} onClick={()=>{if(selected){onChange(putFieldRule(value,selected,{}));setPage(Math.floor(rows.length/5));}}}>添加填写限制</Button></div></div>;
}
function StateChanges({value,fields,onChange}:{value:Data;fields:Data[];onChange:(value:Data)=>void}){
 const state=policyRecord(value.stateMachine)?value.stateMachine:undefined,active=state&&Object.keys(state).length>0;
 const [chosenPage,setPage]=useState(0),rows:Data[]=Array.isArray(state?.transitions)?state.transitions:[],page=Math.min(chosenPage,Math.max(0,Math.ceil(rows.length/5)-1));
 const patch=(key:string,next:unknown)=>onChange({...value,stateMachine:patchPolicy(state??{},key,next)});
 if(value.stateMachine!==undefined&&!policyRecord(value.stateMachine)||state?.transitions!==undefined&&!Array.isArray(state.transitions))return <Original value={value.stateMachine}/>;
 return !active?<Button size="small" icon={<PlusOutlined aria-hidden="true"/>} onClick={()=>onChange({...value,stateMachine:{field:'',initial:'',transitions:[]}})}>设置状态流转</Button>:<div className="policy-rule-list"><div className="json-form-grid"><Label label="记录状态的字段" help="选择已定义的必填文本字段，且不能是关联对象字段。"><Select aria-label="记录状态的字段" value={state.field||undefined} style={{width:'100%'}} options={fields.filter(f=>f.type==='string'&&f.required===true&&!f.refType).map(f=>({value:f.name,label:fieldLabel(f.name,f.label)}))} onChange={next=>patch('field',next)}/></Label><Label label="初始状态" help="新建记录必须使用这个状态。" example="待处理"><Input aria-label="初始状态" value={state.initial??''} onChange={e=>patch('initial',e.target.value)}/></Label></div>{rows.slice(page*5,(page+1)*5).map((row,local)=>{const index=page*5+local,set=(key:string,next:unknown)=>patch('transitions',rows.map((old,at)=>at===index?patchPolicy(old,key,next):old));return <section className="policy-card" key={index}><div className="policy-card-heading"><strong>流转规则 {index+1}</strong><Button type="text" danger aria-label={'删除流转规则 '+(index+1)} icon={<DeleteOutlined aria-hidden="true"/>} onClick={()=>patch('transitions',rows.filter((_,at)=>at!==index))}/></div>{!policyRecord(row)?<Original value={row}/>:<div className="json-form-grid"><Label label="原状态"><Input aria-label={'流转 '+(index+1)+' 原状态'} value={row.from??''} onChange={e=>set('from',e.target.value)}/></Label><Label label="目标状态"><Input aria-label={'流转 '+(index+1)+' 目标状态'} value={row.to??''} onChange={e=>set('to',e.target.value)}/></Label><div className="json-form-field-wide"><Roles label={'流转 '+(index+1)+' 权限'} value={row.roles} onChange={next=>set('roles',next)}/></div></div>}</section>;})}<Pager length={rows.length} page={page} onChange={setPage}/><div className="policy-inline-actions"><Button size="small" icon={<PlusOutlined aria-hidden="true"/>} onClick={()=>{patch('transitions',[...rows,{from:'',to:''}]);setPage(Math.floor(rows.length/5));}}>添加流转规则</Button><Button size="small" type="text" danger onClick={()=>onChange(patchPolicy(value,'stateMachine',undefined))}>移除状态流转设置</Button></div></div>;
}
export function ObjectPolicyForm({value,onChange,fields}:{value:unknown;onChange:(value:Data)=>void;fields:Data[]}){
 const issue=objectPolicyIssue(value,fields);
 if(!policyRecord(value))return <div data-guidance-issue={issue}><Alert showIcon type="warning" message={issue}/><Original value={value}/></div>;
 const unknown=Object.keys(value).some(key=>!['readRoles','createRoles','updateRoles','deleteRoles','fieldRules','stateMachine'].includes(key));
 return <div className="policy-form" data-policy-form="object" data-guidance-issue={issue}>
  {issue&&<Alert type="warning" showIcon message={issue}/>}
  <div className="json-form-grid">{[['readRoles','查看记录权限'],['createRoles','新增记录权限'],['updateRoles','修改记录权限'],['deleteRoles','删除记录权限']].map(([key,label])=><Roles key={key} label={label} value={value[key]} onChange={next=>onChange(patchPolicy(value,key,next))}/>)}</div>
  <details className="schema-detail-section"><summary>填写限制</summary><FieldRules value={value} fields={fields} onChange={onChange}/></details>
  <details className="schema-detail-section"><summary>状态流转</summary><StateChanges value={value} fields={fields} onChange={onChange}/></details>
  {unknown&&<Original value={value}/>}
 </div>;
}
export function ActionPolicyForm({value,onChange}:{value:unknown;onChange:(value:Data)=>void}){
 const [chosenPage,setPage]=useState(0),issue=actionPolicyIssue(value),record=value==null?{}:value;
 if(!policyRecord(record)||Object.keys(record).some(k=>k!=='preconditions')||record.preconditions!==undefined&&!Array.isArray(record.preconditions))return <div data-guidance-issue={issue}><Alert type="warning" showIcon message={issue}/><Original value={value}/></div>;
 const rows:Data[]=record.preconditions??[],page=Math.min(chosenPage,Math.max(0,Math.ceil(rows.length/5)-1));
 const patch=(index:number,key:string,next:unknown)=>onChange({...record,preconditions:rows.map((old,at)=>at===index?patchPolicy(old,key,next):old)});
 return <div className="policy-form policy-rule-list" data-policy-form="action" data-guidance-issue={issue}>{rows.slice(page*5,(page+1)*5).map((row,local)=>{const index=page*5+local;return <section className="policy-card" key={index}><div className="policy-card-heading"><strong>检查条件 {index+1}</strong><Button type="text" danger aria-label={'删除检查条件 '+(index+1)} icon={<DeleteOutlined aria-hidden="true"/>} onClick={()=>onChange({...record,preconditions:rows.filter((_,at)=>at!==index)})}/></div>{!policyRecord(row)?<Original value={row}/>:<><Label label="条件表达式" help="执行前由平台检查；结果为否、未知或缺少依据时停止执行。" example="inputs.amount > 0"><Input.TextArea aria-label={'检查条件 '+(index+1)+' 的表达式'} rows={3} value={row.expression??''} onChange={e=>patch(index,'expression',e.target.value)}/></Label><details className="schema-detail-section"><summary>更多设置</summary><Label label="条件编号" help="用于在检查记录中区分条件，同一动作内不能重复。"><Input aria-label={'检查条件 '+(index+1)+' 的编号'} value={row.id??''} onChange={e=>patch(index,'id',e.target.value)}/></Label></details></>}</section>;})}<Pager length={rows.length} page={page} onChange={setPage}/><Button size="small" icon={<PlusOutlined aria-hidden="true"/>} disabled={rows.length>=32} onClick={()=>{onChange(appendPrecondition(record));setPage(Math.floor(rows.length/5));}}>添加检查条件</Button></div>;
}
