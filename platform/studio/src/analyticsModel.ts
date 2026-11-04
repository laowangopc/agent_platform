export type AnalyticsRecord = Record<string, any>;
export type FilterRule = {field:string;operator:string;value?:unknown;id?:string};
export type FilterGroup = {combinator:string;rules:Array<FilterRule|FilterGroup>;not?:boolean};
export type QueryField = {name:string;label:string;type:string;refType?:string};
export const filterOperators=[
 {name:'eq',label:'等于'},{name:'ne',label:'不等于'},{name:'gt',label:'大于'},
 {name:'gte',label:'大于或等于'},{name:'lt',label:'小于'},{name:'lte',label:'小于或等于'},
 {name:'contains',label:'包含文字'},{name:'startsWith',label:'开头是'},
 {name:'in',label:'属于列表'},{name:'isNull',label:'为空',arity:'unary' as const},{name:'isNotNull',label:'不为空',arity:'unary' as const},
];
const parameterPattern=/^\{\{([A-Za-z][A-Za-z0-9_]{0,63})\}\}$/;
export function availableQueryFields(types:AnalyticsRecord[],root:string):QueryField[]{
 const out:QueryField[]=[];
 function walk(typeId:string,path:string,label:string,depth:number){
  const type=types.find(t=>t.id===typeId);if(!type)return;
  out.push({name:path+'$id',label:label+'记录编号',type:'string'});
  for(const f of type.fields||[]){
   if(f.name==='$id')continue;
   const field={name:path+f.name,label:label+(f.label||f.name),type:f.type||'string',...(f.refType?{refType:f.refType}:{})};
   out.push(field);
   if(f.refType&&depth<3)walk(f.refType,path+f.name+'.',field.label+' / ',depth+1);
  }
 }
 walk(root,'','',0);return out;
}
export function filterGroup(filters:AnalyticsRecord[]):FilterGroup{
 return {combinator:'and',rules:filters.map(f=>({field:f.field,operator:f.op,value:f.parameter?'{{'+f.parameter+'}}':typeof f.value==='boolean'?String(f.value):f.value}))};
}
export function serializeFilters(group:FilterGroup,fields:QueryField[]=[]):AnalyticsRecord[]{
 if(group.combinator!=='and'||group.not)throw new Error('目前仅支持同时满足所有条件。');
 return group.rules.map(rule=>{
  if('rules' in rule)throw new Error('请把筛选条件放在同一层。');
  if(!rule.field||!filterOperators.some(o=>o.name===rule.operator))throw new Error('请选择筛选字段和比较方式。');
  const result:AnalyticsRecord={field:rule.field,op:rule.operator};
  if(['isNull','isNotNull'].includes(rule.operator))return result;
  const parameter=typeof rule.value==='string'?parameterPattern.exec(rule.value.trim()):null;
  if(parameter){if(rule.operator==='in')throw new Error('列表筛选请直接填写列表值。');return {...result,parameter:parameter[1]};}
  const convert=(value:unknown)=>fields.find(f=>f.name===rule.field)?.type==='boolean'&&typeof value==='string'&&['true','false'].includes(value)?value==='true':value;
  if(rule.operator==='in'){
   const values=Array.isArray(rule.value)?rule.value:String(rule.value??'').split(',').map(v=>v.trim());
   if(!values.length||values.some(v=>v===''))throw new Error('请填写列表值，多个值用英文逗号分隔。');
   return {...result,value:values.map(convert)};
  }
  return {...result,value:convert(rule.value??'')};
 });
}
export function queryParameters(filters:AnalyticsRecord[],fields:QueryField[],previous:AnalyticsRecord[]=[]):AnalyticsRecord[]{
 const seen=new Set<string>(),out:AnalyticsRecord[]=[];
 for(const filter of filters){
  if(!filter.parameter||seen.has(filter.parameter))continue;
  seen.add(filter.parameter);
  const existing=previous.find(p=>p.name===filter.parameter);
  const field=fields.find(f=>f.name===filter.field);
  out.push(existing||{name:filter.parameter,type:field?.type||'string',required:true});
 }
 return out;
}
export function newAnalyticsQuery(snapshotId:string,objectType:string):AnalyticsRecord{
 return {snapshotId,objectType,fields:['$id'],filters:[],parameters:{},groupBy:[],aggregates:[],metricRefs:[],orderBy:[],offset:0,limit:50};
}
/** Stored API queries may omit fields. A grouped query must never inherit the
 * ordinary record projection's $id, which is not necessarily a grouping key. */
export function hydrateAnalyticsQuery(saved:AnalyticsRecord):AnalyticsRecord{
 const grouped=!!(saved.groupBy?.length||saved.aggregates?.length||saved.metricRefs?.length);
 const fields=saved.fields===undefined?(grouped?[...(saved.groupBy||[])]:['$id']):saved.fields;
 return {...newAnalyticsQuery('',''),...saved,fields};
}
export function buildAnalyticsQuery(query:AnalyticsRecord,group:FilterGroup,fields:QueryField[]=[]):AnalyticsRecord{
 const normalized=hydrateAnalyticsQuery(query);
 const filters=serializeFilters(group,fields);
 if(!normalized.snapshotId||!normalized.objectType)throw new Error('请先选择数据版本和业务对象。');
 if(!(normalized.fields?.length||normalized.aggregates?.length||normalized.metricRefs?.length))throw new Error('请至少选择一个结果字段或指标。');
 const used=new Set(filters.filter(f=>f.parameter).map(f=>f.parameter));
 const parameters=Object.fromEntries(Object.entries(normalized.parameters||{}).filter(([name])=>used.has(name)));
 return {...normalized,filters,parameters,offset:Number(normalized.offset||0),limit:Number(normalized.limit||50)};
}
export function displayAnalyticsValue(value:unknown):string{
 if(value===null||value===undefined)return '—';
 if(typeof value==='boolean')return value?'是':'否';
 if(typeof value==='object')return JSON.stringify(value);
 return String(value);
}
