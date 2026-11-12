import type {Data} from './api';
import type {FormGuide} from './formGuidance';

const object=(v:unknown):v is Data=>v!==null&&typeof v==='object'&&!Array.isArray(v);
const supported=(schema:Data)=>!['$ref','allOf','anyOf','oneOf','if'].some(key=>Object.hasOwn(schema,key));

/** Fill only absent inputs. Never treat examples, false, zero, null or an empty value as absent. */
export function resolveSchemaDefaults(schema:Data|boolean,value:Data):Data{
 if(!object(schema)||!supported(schema)||!object(value))return structuredClone(value);
 function resolve(rule:any,input:any,missing:boolean):any{
  if(!object(rule)||!supported(rule)||rule.readOnly===true)return missing?undefined:structuredClone(input);
  if(missing&&Object.hasOwn(rule,'default')){input=structuredClone(rule.default);missing=false;}
  if(missing){
   const nested=object(rule.properties)?resolveSchemaDefaults(rule,{}):{};
   return Object.keys(nested).length?nested:undefined;
  }
  if(object(input))return resolveSchemaDefaults(rule,input);
  if(Array.isArray(input))return input.map(row=>resolve(rule.items,row,false));
  return input;
 }
 const result=structuredClone(value);
 for(const [key,rule] of Object.entries(schema.properties||{})){
  const present=Object.hasOwn(value,key)&&value[key]!==undefined,next=resolve(rule,value[key],!present);
  if(present||next!==undefined)Object.defineProperty(result,key,{value:next,writable:true,enumerable:true,configurable:true});
 }
 return result;
}
export function schemaDefaults(schema:Data|boolean):Data{
 const initial=object(schema)&&supported(schema)&&object(schema.default)?schema.default:{};
 return resolveSchemaDefaults(schema,initial);
}

/** Runtime-facade inheritance, without inserting inherited settings into the saved package. */
export function effectiveBusinessApp(pkg:Data):Data{
 const raw=object(pkg.businessApp)?pkg.businessApp:{};
 const defaults={name:pkg.name,description:pkg.description??'',agentId:pkg.agents?.[0]?.id??'',mode:'deterministic',enabled:true,hidden:false,samplePrompts:[],inputSchema:{type:'object',properties:{}}};
 const result:Data={...defaults,...raw};
 for(const key of ['agentId','mode'])if(typeof result[key]==='string'&&!result[key].trim())result[key]=(defaults as Data)[key];
 if(object(result.inputSchema)&&!Object.keys(result.inputSchema).length)result.inputSchema=structuredClone(defaults.inputSchema);
 return result;
}

/** Display actual defaults while keeping source drafts and saved field presence intact. */
export function guidedValues(value:Data,guide:FormGuide,defaults:Data={}):Data{
 const result={...value};
 for(const f of guide.fields){
  if(f.secret||Object.hasOwn(value,f.key)&&value[f.key]!==undefined)continue;
  if(Object.hasOwn(defaults,f.key))result[f.key]=structuredClone(defaults[f.key]);
  else if(Object.hasOwn(f,'defaultValue'))result[f.key]=structuredClone(f.defaultValue);
 }
 return result;
}

/** The schedule editor's visible initial choices must also be its submitted choices. */
export function effectiveScheduleTiming(value:Data={}):Data{
 const kind=value.kind??'DAILY';
 return {...value,kind,timeZone:value.timeZone??'Asia/Manila',...(kind==='INTERVAL'?{intervalMinutes:value.intervalMinutes??60}:{hour:value.hour??9,minute:value.minute??0})};
}
