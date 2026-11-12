import type {JsonObject} from './jsonEditorModel';

export const schemaTypes=[{value:'string',label:'文本'},{value:'number',label:'数字'},{value:'integer',label:'整数'},{value:'boolean',label:'是 / 否'},{value:'array',label:'列表'},{value:'object',label:'分组资料'}];
export function schemaObject(value:unknown):value is JsonObject{return !!value&&typeof value==='object'&&!Array.isArray(value);}
export function objectSchema(value:JsonObject):boolean{return value.type===undefined||value.type==='object';}
export function schemaProperties(value:JsonObject):JsonObject{return schemaObject(value.properties)?value.properties:{};}
export function schemaFieldType(value:unknown):string{
 if(value===true)return '不限';if(value===false)return '不接受输入';
 if(!schemaObject(value))return '定义异常';
 if(Array.isArray(value.type))return '组合类型';
 return schemaTypes.find(t=>t.value===value.type)?.label||'按原规则';
}
export function addSchemaField(value:JsonObject):{schema:JsonObject;key:string}{
 const properties=schemaProperties(value);let n=1;while(Object.hasOwn(properties,'field'+n))n++;const key='field'+n;
 return {key,schema:{...value,...(value.type===undefined?{type:'object'}:{}),properties:{...properties,[key]:{title:'新填写项',type:'string'}}}};
}
export function updateSchemaField(value:JsonObject,key:string,patch:JsonObject):JsonObject{
 const properties=schemaProperties(value);if(!schemaObject(properties[key]))throw Error('请先修正这项填写项的原始定义。');
 return {...value,properties:{...properties,[key]:Object.fromEntries(Object.entries({...properties[key],...patch}).filter(([,v])=>v!==undefined))}};
}
export function setSchemaRequired(value:JsonObject,key:string,required:boolean):JsonObject{
 const old=Array.isArray(value.required)?value.required:[];
 return {...value,required:required?[...new Set([...old,key])]:old.filter(k=>k!==key)};
}
export function renameSchemaField(value:JsonObject,oldKey:string,raw:string):JsonObject{
 const key=raw.trim(),properties=schemaProperties(value);if(!key)throw Error('请填写字段编号。');
 if(key===oldKey)return value;if(Object.hasOwn(properties,key))throw Error('该字段编号已存在，请换一个。');
 return {...value,properties:Object.fromEntries(Object.entries(properties).map(([k,v])=>[k===oldKey?key:k,v])),...(Array.isArray(value.required)?{required:value.required.map(k=>k===oldKey?key:k)}:{})};
}
export function removeSchemaField(value:JsonObject,key:string):JsonObject{
 return {...value,properties:Object.fromEntries(Object.entries(schemaProperties(value)).filter(([k])=>k!==key)),...(Array.isArray(value.required)?{required:value.required.filter(k=>k!==key)}:{})};
}
/** Check editable schema shape, without rewriting extensions or complex valid schemas. */
export function schemaIssue(value:JsonObject):string|undefined{
 if(value.properties!==undefined&&!schemaObject(value.properties))return '填写项目应使用字段配置，请在编辑代码中修正。';
 for(const [key,field] of Object.entries(schemaProperties(value))){if(typeof field!=='boolean'&&!schemaObject(field))return '“'+key+'”的字段定义不完整，请修正后再保存。';}
 return undefined;
}
