import type {Data} from './api';
export const policyRoles=['ADMIN','BUILDER','OPERATOR','REVIEWER'] as const;
export const policyRecord=(v:unknown):v is Data=>v!==null&&typeof v==='object'&&!Array.isArray(v);
export function roleMode(value:unknown):'inherit'|'deny'|'restricted'{return value===undefined?'inherit':Array.isArray(value)&&value.length===0?'deny':'restricted';}
export function patchPolicy(value:Data,key:string,next:unknown):Data{
 const result={...value};if(next===undefined)delete result[key];else Object.defineProperty(result,key,{value:next,writable:true,enumerable:true,configurable:true});return result;
}
export const patchConstraint=patchPolicy;
export function putFieldRule(value:Data,name:string,next:Data|undefined):Data{return {...value,fieldRules:patchPolicy(value.fieldRules??{},name,next)};}
const roleIssue=(value:unknown)=>!Array.isArray(value)||!value.every(r=>typeof r==='string'&&(policyRoles as readonly string[]).includes(r));
const keys=(v:Data,allowed:string[])=>Object.keys(v).filter(key=>!allowed.includes(key));
const text=(v:unknown)=>typeof v==='string'&&v.trim().length>0;
export function objectPolicyIssue(value:unknown,fields:Data[]):string|undefined{
 if(!policyRecord(value))return '访问与状态设置应采用对象结构，请在编辑代码中核对。';
 const extra=keys(value,['readRoles','createRoles','updateRoles','deleteRoles','fieldRules','stateMachine']);
 if(extra.length)return '存在未识别的访问配置：'+extra.join('、')+'。请在编辑代码中核对。';
 for(const key of ['readRoles','createRoles','updateRoles','deleteRoles'])if(Object.hasOwn(value,key)&&roleIssue(value[key]))return '操作权限应选择平台支持的角色，请核对原配置。';
 if(Object.hasOwn(value,'fieldRules')){
  if(!policyRecord(value.fieldRules))return '填写限制应按已有业务字段配置。';
  for(const [name,rule] of Object.entries(value.fieldRules)){
   const field=fields.find(f=>f.name===name);
   if(!field)return '填写限制引用了不存在的业务字段：'+name+'。';
   if(!policyRecord(rule)||keys(rule,['min','max','minLength','maxLength','enum']).length)return '填写限制包含不受支持的配置，请在编辑代码中核对。';
   for(const key of ['min','max','minLength','maxLength'])if(Object.hasOwn(rule,key)){
    const number=rule[key],length=key.endsWith('Length');
    if(typeof number!=='number'||!Number.isFinite(number)||length&&(!Number.isInteger(number)||number<0||number>2147483647))return '填写限制中的数值无效。';
    if(length?field.type!=='string':!['number','integer'].includes(field.type))return '填写限制与业务字段的内容类型不匹配。';
   }
   for(const [a,b] of [['min','max'],['minLength','maxLength']])if(rule[a]!==undefined&&rule[b]!==undefined&&rule[a]>rule[b])return '填写限制的最小值不能大于最大值。';
   if(Object.hasOwn(rule,'enum')&&!Array.isArray(rule.enum))return '允许填写的内容需要采用列表。';
  }
 }
 if(Object.hasOwn(value,'stateMachine')){
  const state=value.stateMachine;
  if(!policyRecord(state))return '状态流转设置需要采用对象结构。';
  if(Object.keys(state).length){
   if(keys(state,['field','initial','transitions']).length)return '状态流转包含不受支持的配置，请在编辑代码中核对。';
   const field=fields.find(f=>f.name===state.field);
   if(!field||field.type!=='string'||field.required!==true||field.refType)return '请选择一个必填的文本字段记录状态。';
   if(!text(state.initial))return '请填写初始状态。';
   if(!Array.isArray(state.transitions))return '请配置允许的状态流转列表。';
   const seen=new Set<string>();
   for(const row of state.transitions){
    if(!policyRecord(row)||keys(row,['from','to','roles']).length||!text(row.from)||!text(row.to))return '请填写每条流转的原状态和目标状态。';
    const key=row.from+'\u0000'+row.to;if(seen.has(key))return '相同的状态流转不能重复添加。';seen.add(key);
    if(Object.hasOwn(row,'roles')&&roleIssue(row.roles))return '流转权限应选择平台支持的角色。';
   }
  }
 }
 return undefined;
}
export function actionPolicyIssue(value:unknown):string|undefined{
 if(value===null||value===undefined)return undefined;
 if(!policyRecord(value)||keys(value,['preconditions']).length)return '执行前检查只支持检查条件，请在编辑代码中核对原配置。';
 if(!Object.hasOwn(value,'preconditions'))return undefined;
 if(!Array.isArray(value.preconditions)||value.preconditions.length>32)return '执行前检查最多支持32个条件。';
 const seen=new Set<string>();
 for(const row of value.preconditions){
  if(!policyRecord(row)||keys(row,['id','expression']).length||!text(row.id)||!text(row.expression)||row.expression.length>16000)return '每个检查条件需要编号和有效的条件表达式。';
  if(seen.has(row.id))return '检查条件编号不能重复。';seen.add(row.id);
 }
 return undefined;
}
export function appendPrecondition(value:Data):Data{
 const rows=value.preconditions??[],used=new Set(rows.map((r:Data)=>r.id));let n=1;while(used.has('condition-'+n))n++;
 return {...value,preconditions:[...rows,{id:'condition-'+n,expression:''}]};
}
