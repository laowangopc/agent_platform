import {Button,Card,Input,InputNumber,Select} from 'antd';
import {Data} from './api';
import {fieldLabel,valueLabel} from './display';

export function objectFieldSchema(field:Data):Data{return {type:field.type==='date'?'string':field.type,format:field.type==='date'?'date':undefined,title:fieldLabel(field.name,field.label),...field.schema,...(field.enum?{enum:field.enum}:{})};}

export function schemaDefaults(schema:Data|boolean):Data{
 if(typeof schema==='boolean')return {};
 const value:Data={};for(const [key,raw] of Object.entries(schema.properties||{})){const field=raw as Data;if(field.default!==undefined)value[key]=structuredClone(field.default);else if(field.type==='object'){const nested=schemaDefaults(field);if(Object.keys(nested).length||(schema.required||[]).includes(key))value[key]=nested;}}
 return value;
}
function fieldType(schema:Data){return Array.isArray(schema.type)?schema.type.find((v:string)=>v!=='null'):schema.type;}
export function unsupportedFields(schema:Data|boolean,path=''):string[]{
 if(schema===false)return [path||'业务表单'];if(schema===true)return [];
 if(schema.type&&schema.type!=='object'&&!(Array.isArray(schema.type)&&schema.type.includes('object')))return [path||'业务表单'];
 if(['$ref','allOf','anyOf','oneOf','if'].some(key=>Object.hasOwn(schema,key)))return [path||'业务表单'];
 return Object.entries(schema.properties||{}).flatMap(([key,value])=>{const field=value as Data,type=fieldType(field),name=path?path+'.'+key:key;if(type==='object')return unsupportedFields(field,name);if(type==='array'){if(fieldType(field.items||{})==='object')return unsupportedFields(field.items,name+'[]');if(!['string','number','integer','boolean'].includes(fieldType(field.items||{})))return [name];}return ['string','number','integer','boolean','array'].includes(type)||field.enum?[]:[name];});
}
export function validateBusinessInputs(schema:Data|boolean,value:Data,path=''):string[]{
 if(schema===false)return ['此操作当前不接受提交，请联系应用维护人员。'];if(schema===true)return [];
 const errors:string[]=[];
 const same=(a:unknown,b:unknown):boolean=>{
  if(a===b)return true;if(!a||!b||typeof a!=='object'||typeof b!=='object')return false;
  if(Array.isArray(a)||Array.isArray(b))return Array.isArray(a)&&Array.isArray(b)&&a.length===b.length&&a.every((v,i)=>same(v,b[i]));
  const left=a as Data,right=b as Data;return Object.keys(left).length===Object.keys(right).length&&Object.keys(left).every(k=>Object.hasOwn(right,k)&&same(left[k],right[k]));
 };
 function check(field:Data,item:unknown,label:string,present=true,required=false){
  if(!present||item===undefined){if(required)errors.push('请填写'+label);return;}
  const types=Array.isArray(field.type)?field.type:field.type?[field.type]:[];
  if(item===null){if(types.length&&!types.includes('null'))errors.push(label+'不能为空');else if(field.enum&&!field.enum.some((v:unknown)=>same(v,item)))errors.push(label+'请选择可用选项');return;}
  const type=fieldType(field);
  const matches=!types.length||types.some((t:string)=>t==='object'?typeof item==='object'&&!Array.isArray(item):t==='array'?Array.isArray(item):t==='integer'?typeof item==='number'&&Number.isFinite(item)&&Number.isInteger(item):t==='number'?typeof item==='number'&&Number.isFinite(item):typeof item===t);
  if(!matches){errors.push(label+'格式不正确');return;}
  if(field.enum&&!field.enum.some((v:unknown)=>same(v,item)))errors.push(label+'请选择可用选项');
  if(Object.hasOwn(field,'const')&&!same(field.const,item))errors.push(label+'不符合固定值要求');
  if(typeof item==='string'){
   const size=Array.from(item).length;
   if(field.minLength!==undefined&&size<field.minLength)errors.push(label+'至少'+field.minLength+'个字符');
   if(field.maxLength!==undefined&&size>field.maxLength)errors.push(label+'最多'+field.maxLength+'个字符');
   if(field.pattern){try{if(!new RegExp(field.pattern,'u').test(item))errors.push(label+'格式不符合要求');}catch{errors.push(label+'的填写规则暂不可用，请联系应用维护人员');}}
   if(field.format==='date'){
    const stamp=/^\d{4}-\d{2}-\d{2}$/.test(item)?new Date(item+'T00:00:00Z'):undefined;
    if(!stamp||!Number.isFinite(stamp.getTime())||stamp.toISOString().slice(0,10)!==item)errors.push(label+'请填写有效日期');
   }
  }
  if(typeof item==='number'){
   if(field.minimum!==undefined&&item<field.minimum)errors.push(label+'不能小于'+field.minimum);
   if(field.maximum!==undefined&&item>field.maximum)errors.push(label+'不能大于'+field.maximum);
   if(field.exclusiveMinimum!==undefined&&item<=field.exclusiveMinimum)errors.push(label+'须大于'+field.exclusiveMinimum);
   if(field.exclusiveMaximum!==undefined&&item>=field.exclusiveMaximum)errors.push(label+'须小于'+field.exclusiveMaximum);
  }
  if(Array.isArray(item)){
   if(field.minItems!==undefined&&item.length<field.minItems)errors.push(label+'至少填写'+field.minItems+'项');
   if(field.maxItems!==undefined&&item.length>field.maxItems)errors.push(label+'最多填写'+field.maxItems+'项');
   if(field.uniqueItems&&item.some((v,i)=>item.slice(0,i).some(old=>same(v,old))))errors.push(label+'不能有重复项');
   item.forEach((entry,i)=>check(field.items||{},entry,label+' / 第'+(i+1)+'项'));
  }else if(type==='object'||(typeof item==='object'&&field.properties)){
   const record=item as Data,props=field.properties||{};
   for(const [key,raw] of Object.entries(props)){const child=raw as Data;check(child,record[key],(label?label+' / ':'')+fieldLabel(key,child.title),Object.hasOwn(record,key),(field.required||[]).includes(key));}
   for(const key of field.required||[])if(!Object.hasOwn(props,key)&&!Object.hasOwn(record,key))errors.push((label||'表单')+'缺少必填内容');
   if(field.additionalProperties===false&&Object.keys(record).some(k=>!Object.hasOwn(props,k)))errors.push((label||'表单')+'包含未配置的内容，请刷新后重试');
  }
 }
 check({...schema,type:schema.type||'object'},value,path);
 return errors;
}
function ArrayFields({schema,value,onChange,disabled,prefix}:{schema:Data;value:unknown;onChange:(value:unknown[])=>void;disabled:boolean;prefix:string}){const rows=Array.isArray(value)?value:[],item=schema.items||{},type=fieldType(item);return <div>{rows.map((row,index)=><Card key={index} size="small" className="bottom-card" title={'第 '+(index+1)+' 项'} extra={<Button size="small" danger disabled={disabled} onClick={()=>onChange(rows.filter((_,other)=>other!==index))}>移除</Button>}>{type==='object'?<BusinessForm schema={item} value={row||{}} onChange={next=>onChange(rows.map((old,other)=>index===other?next:old))} disabled={disabled} prefix={prefix+'-'+index}/>:<BusinessForm schema={{type:'object',properties:{value:{...item,title:'值'}}}} value={{value:row}} onChange={next=>onChange(rows.map((old,other)=>index===other?next.value:old))} disabled={disabled} prefix={prefix+'-'+index}/>}</Card>)}<Button disabled={disabled||(schema.maxItems!==undefined&&rows.length>=schema.maxItems)} onClick={()=>onChange([...rows,type==='object'?schemaDefaults(item):type==='boolean'?false:['number','integer'].includes(type)?0:''])}>添加一项</Button></div>;}
export default function BusinessForm({schema,value,onChange,disabled=false,prefix='business'}:{schema:Data|boolean;value:Data;onChange:(v:Data)=>void;disabled?:boolean;prefix?:string}){
 if(typeof schema==='boolean')return schema?null:<p>此操作当前不接受提交，请联系应用维护人员。</p>;
 return <div className="business-fields">{Object.entries(schema.properties||{}).map(([key,raw])=>{const field=raw as Data,type=fieldType(field),id=prefix+'-'+key,label=fieldLabel(key,field.title),set=(v:unknown)=>onChange({...value,[key]:v}),current=value[key],required=(schema.required||[]).includes(key);return <div className="business-field" key={key}><label htmlFor={id}>{label}{required&&<span className="required"> *</span>}</label>{type==='object'?<fieldset aria-label={label}><BusinessForm schema={field} value={current||{}} onChange={set} disabled={disabled} prefix={id}/></fieldset>:field.enum?<Select id={id} aria-label={label} disabled={disabled} allowClear={!required} value={current} onChange={set} options={field.enum.filter((v:unknown)=>v!==null).map((v:unknown,i:number)=>({value:v,label:field.enumNames?.[i]?valueLabel(field.enumNames[i]):valueLabel(v,key)}))}/>:type==='boolean'?<Select id={id} aria-label={label} disabled={disabled} allowClear={!required} placeholder="请选择" value={current} onChange={set} options={[{value:true,label:'是'},{value:false,label:'否'}]}/>:['number','integer'].includes(type)?<InputNumber id={id} aria-label={label} disabled={disabled} value={current} min={field.minimum} max={field.maximum} precision={type==='integer'?0:undefined} onChange={set}/>:type==='array'&&fieldType(field.items||{})==='string'?<Select id={id} aria-label={label} mode="tags" disabled={disabled} value={current||[]} onChange={set} tokenSeparators={[',','，']}/>:type==='array'?<ArrayFields schema={field} value={current} onChange={set} disabled={disabled} prefix={id}/>:type==='string'?field.format==='date'?<Input id={id} aria-label={label} type="date" disabled={disabled} value={current||''} onChange={e=>set(e.target.value)}/>:field.maxLength>300||field.multiline?<Input.TextArea id={id} aria-label={label} disabled={disabled} rows={3} maxLength={field.maxLength} value={current||''} onChange={e=>set(e.target.value)}/>:<Input id={id} aria-label={label} disabled={disabled} maxLength={field.maxLength} value={current||''} onChange={e=>set(e.target.value)} placeholder={field.examples?.[0]!==undefined?String(field.examples[0]):undefined}/>:<p className="muted">此字段需要建设人员配置专用表单。</p>}{field.description&&<small>{valueLabel(field.description)}</small>}</div>;})}</div>;
}
