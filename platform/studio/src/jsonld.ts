import {Data} from './api';

export type JsonLdContext={id:string;version:string;digest:string;context:Data};
export function canonicalJson(value:unknown):string{
 if(value===null||typeof value!=='object')return JSON.stringify(value);
 if(Array.isArray(value))return '['+value.map(canonicalJson).join(',')+']';
 return '{'+Object.keys(value).sort().map(key=>JSON.stringify(key)+':'+canonicalJson((value as Data)[key])).join(',')+'}';
}
export async function lockContext(id:string,version:string,context:Data):Promise<JsonLdContext>{
 const bytes=new TextEncoder().encode(canonicalJson(context));
 const hash=await crypto.subtle.digest('SHA-256',bytes);
 return {id,version,context,digest:Array.from(new Uint8Array(hash)).map(x=>x.toString(16).padStart(2,'0')).join('')};
}
export function objectContext(pkg:Data):Data{
 const base='urn:uap:'+pkg.id+':',context:Data={id:'@id',type:'@type'};
 for(const type of pkg.objectTypes||[]){context['type_'+type.id]=type.classIri||base+type.id;
  for(const field of type.fields||[]){const datatype=({number:'decimal',integer:'integer',boolean:'boolean',date:'date',string:'string'} as Data)[field.type]||'string';context['field_'+type.id.length+'_'+type.id+'_'+field.name]={'@id':field.propertyIri||base+(field.propertyId||field.name),'@type':field.refType?'@id':'http://www.w3.org/2001/XMLSchema#'+datatype};}
 }
 return context;
}
export function reference(context:JsonLdContext){return {id:context.id,version:context.version,digest:context.digest};}
export function downloadJson(value:unknown,name:string,type='application/json'){
 const url=URL.createObjectURL(new Blob([JSON.stringify(value,null,2)+'\n'],{type:type+';charset=utf-8'}));
 const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
