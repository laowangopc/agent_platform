import {useRef,useState} from 'react';
import {Alert,Button,Input,InputNumber,Select,Switch} from 'antd';
import {ArrowLeftOutlined,DeleteOutlined,PlusOutlined} from '@ant-design/icons';
import FieldHelp from './FieldHelp';
import type {JsonObject} from './jsonEditorModel';
import {addSchemaField,objectSchema,removeSchemaField,renameSchemaField,schemaFieldType,schemaIssue,schemaObject,schemaProperties,schemaTypes,setSchemaRequired,updateSchemaField} from './schemaEditorModel';

function Label({name,help,example,children}:{name:string;help?:string;example?:unknown;children:React.ReactNode}){
 return <div className="schema-input"><div className="field-label-row"><label>{name}</label><FieldHelp label={name} help={help} example={example}/></div>{children}</div>;
}
function SampleValue({name,type,value,onChange}:{name:string;type:unknown;value:any;onChange:(value:any)=>void}){
 if(type==='boolean'&&(value===undefined||typeof value==='boolean'))return <Select aria-label={name} allowClear value={value} onChange={onChange} options={[{value:true,label:'是'},{value:false,label:'否'}]}/>;
 if((type==='number'||type==='integer')&&(value===undefined||typeof value==='number'))return <InputNumber aria-label={name} value={value} precision={type==='integer'?0:undefined} onChange={v=>onChange(v??undefined)}/>;
 if(type==='string'&&(value===undefined||typeof value==='string'))return <Input aria-label={name} value={value??''} onChange={e=>onChange(e.target.value)}/>;
 return <div className="schema-original-value"><span>在编辑代码中维护</span>{value!==undefined&&<pre>{JSON.stringify(value,null,2)}</pre>}</div>;
}
function FieldDetail({schema,fieldKey,onChange,onRename,onBack}:{schema:JsonObject;fieldKey:string;onChange:(schema:JsonObject)=>void;onRename:(key:string)=>void;onBack:()=>void}){
 const definition=schemaProperties(schema)[fieldKey],record=schemaObject(definition),[id,setId]=useState(fieldKey),[idError,setIdError]=useState('');
 const set=(patch:JsonObject)=>onChange(updateSchemaField(schema,fieldKey,patch));
 function rename(){try{const next=renameSchemaField(schema,fieldKey,id);onChange(next);onRename(id.trim());setId(id.trim());setIdError('');}catch(e){setIdError((e as Error).message);}}
 const known=new Set(['title','type','description','examples','default','minimum','maximum','minLength','maxLength','enum','x-ui-level']);
 const extras=record?Object.fromEntries(Object.entries(definition).filter(([key])=>!known.has(key))):{};
 return <div className="schema-detail" data-json-invalid={!!idError} data-guidance-issue={idError||undefined}>
  <div className="schema-detail-heading"><Button type="text" size="small" icon={<ArrowLeftOutlined aria-hidden="true"/>} onClick={onBack}>返回填写项目</Button><strong>{record&&definition.title||fieldKey}</strong></div>
  {!record?<><Alert type={typeof definition==='boolean'?'info':'error'} showIcon message={typeof definition==='boolean'?'这项使用整体接收规则，请在编辑代码中维护。':'这项缺少有效的字段定义，请修正后再保存。'}/>{typeof definition!=='boolean'&&<Button onClick={()=>onChange({...schema,properties:{...schemaProperties(schema),[fieldKey]:{title:fieldKey,type:'string'}}})}>修正为文本填写项</Button>}</>:<>
   <div className="schema-detail-grid">
    <Label name="显示名称" help="业务人员实际看到的名称。" example="客户名称"><Input aria-label="填写项名称" value={definition.title??''} onChange={e=>set({title:e.target.value})}/></Label>
    <Label name="内容类型" help="按这项资料的内容选择；列表与分组的内部结构在编辑代码中维护。"><Select aria-label="填写内容类型" value={Array.isArray(definition.type)?'complex':definition.type} onChange={type=>set({type,...(type==='array'&&!Object.hasOwn(definition,'items')?{items:{type:'string'}}:{})})} options={[...schemaTypes,...(Array.isArray(definition.type)?[{value:'complex',label:'组合类型'}]:[])]}/></Label>
    <div className="schema-required-setting"><span>必须填写</span><Switch aria-label="必须填写" checked={Array.isArray(schema.required)&&schema.required.includes(fieldKey)} onChange={v=>onChange(setSchemaRequired(schema,fieldKey,v))}/></div>
   </div>
   <details className="schema-detail-section"><summary>填写说明</summary><div className="schema-detail-grid">
    <Label name="说明" help="说明业务人员应提供哪些资料。"><Input.TextArea aria-label="填写项说明" rows={2} value={definition.description??''} onChange={e=>set({description:e.target.value})}/></Label>
    <Label name="参考示例" help="只用于填写帮助，不作为默认输入。"><SampleValue name="填写项参考示例" type={definition.type} value={definition.examples?.[0]} onChange={v=>{const tail=Array.isArray(definition.examples)?definition.examples.slice(1):[];const examples=v===undefined?tail:[v,...tail];set({examples:examples.length?examples:undefined});}}/></Label>
   </div></details>
   <details className="schema-detail-section"><summary>校验与接口设置</summary><div className="schema-detail-grid">
    <div data-json-invalid={!!idError||id!==fieldKey}><Label name="字段编号" help="接口使用的稳定编号，同一组内不能重复。" example="customerName"><Input aria-label="填写项字段编号" value={id} onChange={e=>{setId(e.target.value);setIdError('');}} onBlur={rename} onPressEnter={rename}/></Label>{idError&&<p role="alert" className="json-form-error">{idError}</p>}</div>
    <Label name="展示位置"><Select aria-label="填写项展示位置" value={definition['x-ui-level']??'auto'} options={[{value:'auto',label:'自动安排'},{value:'basic',label:'基础信息'},{value:'advanced',label:'补充信息'}]} onChange={v=>set({'x-ui-level':v==='auto'?undefined:v})}/></Label>
    <Label name="默认输入"><SampleValue name="填写项默认输入" type={definition.type} value={definition.default} onChange={v=>set({default:v})}/></Label>
    {['number','integer'].includes(definition.type)&&<><Label name="最小值"><InputNumber aria-label="填写项最小值" value={definition.minimum} onChange={v=>set({minimum:v??undefined})}/></Label><Label name="最大值"><InputNumber aria-label="填写项最大值" value={definition.maximum} onChange={v=>set({maximum:v??undefined})}/></Label></>}
    {definition.type==='string'&&<><Label name="最少字数"><InputNumber aria-label="填写项最少字数" min={0} precision={0} value={definition.minLength??0} onChange={v=>set({minLength:v??undefined})}/></Label><Label name="最多字数"><InputNumber aria-label="填写项最多字数" min={0} precision={0} value={definition.maxLength} onChange={v=>set({maxLength:v??undefined})}/></Label><Label name="限定填写内容" help="逐项输入允许填写的内容；未配置时不增加此项限制。">{definition.enum===undefined||Array.isArray(definition.enum)&&definition.enum.every((v:any)=>typeof v==='string')?<Select aria-label="填写项限定内容" mode="tags" value={definition.enum??[]} onChange={v=>set({enum:v.length?v:undefined})}/>:<pre className="schema-original-code">{JSON.stringify(definition.enum,null,2)}</pre>}</Label></>}
   </div></details>
   {Object.keys(extras).length>0&&<details className="schema-detail-section"><summary>其他原始规则</summary><pre className="schema-original-code">{JSON.stringify(extras,null,2)}</pre></details>}
  </>}
  <div className="schema-detail-actions"><Button type="primary" onClick={onBack}>完成此项</Button></div>
 </div>;
}

/** Business fields have their own editor; schema keywords never become business rows. */
export default function SchemaDefinitionForm({value,onChange,label='填写项目'}:{value:JsonObject;onChange:(value:JsonObject)=>void;label?:string}){
 const root=useRef<HTMLDivElement>(null),[selected,setSelected]=useState<string>(),[page,setPage]=useState(0);const properties=schemaProperties(value),entries=Object.entries(properties),currentPage=Math.min(page,Math.max(0,Math.ceil(entries.length/10)-1)),issue=schemaIssue(value);
 const select=(key?:string)=>{const invalid=root.current?.querySelector<HTMLElement>('[data-json-invalid="true"]');if(invalid){invalid.scrollIntoView({block:'nearest'});invalid.querySelector<HTMLElement>('input')?.focus();return;}setSelected(key);};
 const extra=Object.fromEntries(Object.entries(value).filter(([key])=>!['type','properties','required','additionalProperties'].includes(key)));
 const object=objectSchema(value),row=selected!==undefined&&Object.hasOwn(properties,selected);
 return <div ref={root} className="schema-definition" data-schema-editor={label} data-guidance-issue={issue}>
  {row?<FieldDetail key={selected} schema={value} fieldKey={selected!} onChange={onChange} onRename={setSelected} onBack={()=>select()}/>:<>
   <div className="schema-list-heading"><strong>{label}</strong><FieldHelp label={label} help="逐项设置用户需要提供的信息；同一项的名称、内容类型和必填要求放在一起。"/>{object&&<Button size="small" icon={<PlusOutlined aria-hidden="true"/>} onClick={()=>{const next=addSchemaField(value);onChange(next.schema);setSelected(next.key);}}>添加填写项</Button>}</div>
   {object?<div className="schema-field-list">{entries.slice(currentPage*10,(currentPage+1)*10).map(([key,field])=><div className="schema-field-row" key={key}>
    <button type="button" className="schema-field-name" onClick={()=>select(key)} aria-label={'编辑填写项 '+(schemaObject(field)&&field.title||key)}><strong>{schemaObject(field)&&field.title||key}</strong></button>
    <span className={'schema-field-kind '+(!schemaObject(field)&&typeof field!=='boolean'?'schema-field-error':'')}>{schemaFieldType(field)}</span>
    <span className="schema-field-required">{Array.isArray(value.required)&&value.required.includes(key)?'必填':''}</span>
    <div className="schema-field-actions"><Button size="small" type="text" onClick={()=>select(key)}>编辑</Button><Button type="text" size="small" danger icon={<DeleteOutlined aria-hidden="true"/>} aria-label={'删除填写项 '+(schemaObject(field)&&field.title||key)} onClick={()=>onChange(removeSchemaField(value,key))}/></div>
   </div>)}{!entries.length&&<p className="schema-empty">尚未设置填写项</p>}</div>:<Alert type="info" showIcon message={'当前接收'+schemaFieldType(value)+'，完整规则可在编辑代码中维护。'}/>}
   {entries.length>10&&<div className="collection-pager"><span>第 {currentPage+1} 页 · 共 {entries.length} 项</span><span><Button size="small" disabled={!currentPage} onClick={()=>setPage(currentPage-1)}>上一页</Button><Button size="small" disabled={(currentPage+1)*10>=entries.length} onClick={()=>setPage(currentPage+1)}>下一页</Button></span></div>}
   {issue&&<Alert type="error" showIcon message={issue}/>}
   <details className="schema-detail-section"><summary>整体验证规则</summary><div className="schema-detail-grid">
    <Label name="接收内容类型" help="业务表单通常按填写项接收资料，其他类型在编辑代码中维护。"><Select aria-label="接收内容类型" allowClear value={Array.isArray(value.type)?'complex':value.type??'unrestricted'} options={[{value:'unrestricted',label:'不限类型'},...schemaTypes.map(t=>({...t,label:t.value==='object'?'按填写项接收':t.label})),...(Array.isArray(value.type)?[{value:'complex',label:'组合类型'}]:[])]} onChange={type=>{const next={...value};if(type===undefined||type==='unrestricted')delete next.type;else if(type!=='complex')next.type=type;onChange(next);}}/></Label>
    {object&&<Label name="接收未列出的内容" help="决定是否接收上面填写项之外的数据。"><Select aria-label="接收未列出的内容" allowClear value={schemaObject(value.additionalProperties)?'schema':value.additionalProperties??true} options={[{value:true,label:'允许'},{value:false,label:'不允许'},...(schemaObject(value.additionalProperties)?[{value:'schema',label:'按原有规则'}]:[])]} onChange={v=>{if(v==='schema')return;const next={...value};if(v===undefined)delete next.additionalProperties;else next.additionalProperties=v;onChange(next);}}/></Label>}
   </div>{Array.isArray(value.required)&&value.required.some(key=>!Object.hasOwn(properties,key))&&<p className="schema-preserved-note">未列入填写项的原有必填规则已保留，可在编辑代码中核对。</p>}</details>
   {Object.keys(extra).length>0&&<details className="schema-detail-section"><summary>其他原始配置</summary><pre className="schema-original-code">{JSON.stringify(extra,null,2)}</pre></details>}
  </>}
 </div>;
}
