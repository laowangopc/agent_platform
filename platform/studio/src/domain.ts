export type Asset = Record<string, any>;
export interface DomainPackage extends Asset {
 jsonLdContexts?:import('./jsonld').JsonLdContext[];
 id:string; version:string; name:string; description:string; status?:string; digest?:string;
 ontology:{turtle:string;shapes:string}; objectTypes:Asset[]; seedObjects:Asset[];
 rules:Asset[]; inputBindings:Asset[]; mappings:Asset[]; skills:Asset[]; agents:Asset[];
 actions:Asset[]; workflows:Asset[]; pages:Asset[]; tests:Asset[]; report:Asset;
}
export const clone=<T,>(value:T):T=>structuredClone(value);
/** Reject an unfinished structural source edit before builders consume its arrays. */
export function assertPackageEditorShape(value:Asset):void {
 if(!value||Array.isArray(value)||typeof value!=='object')throw new Error('领域包定义需要一个 JSON 对象。');
 for(const key of ['id','version','name','description'])if(value[key]!==undefined&&typeof value[key]!=='string')throw new Error('领域包 '+key+' 需要填写文本。');
 for(const key of ['ontology','report','businessApp','installation'])if(value[key]!=null&&(Array.isArray(value[key])||typeof value[key]!=='object'))throw new Error('领域包 '+key+' 需要一个对象。');
 for(const key of ['objectTypes','seedObjects','rules','inputBindings','mappings','skills','agents','actions','workflows','pages','tests','dependencies','capabilityBindings','domainProfileReferences','semanticMappingReferences']){
  if(value[key]!=null&&(!Array.isArray(value[key])||value[key].some((row:unknown)=>!row||Array.isArray(row)||typeof row!=='object')))throw new Error('领域包 '+key+' 需要一个由对象组成的列表。');
 }
}
export function normalizePackage(source:Asset):DomainPackage {
 assertPackageEditorShape(source);
 const p=clone(source);for(const key of ['objectTypes','seedObjects','rules','inputBindings','mappings','skills','agents','actions','workflows','pages','tests','dependencies','capabilityBindings','domainProfileReferences','semanticMappingReferences'])p[key]??=[];
 p.ontology??={turtle:'',shapes:''};p.report??={title:p.name,template:''};return p as DomainPackage;
}
export function packagePayload(source:Asset):Asset{const p=clone(source);for(const k of ['status','digest','validation','created_at','published_at'])delete p[k];return p;}
export function nextPatch(v:string){const a=v.split('.').map(Number);return a.length===3&&a.every(Number.isFinite)?[a[0],a[1],a[2]+1].join('.'):'0.1.0';}
export function newPackage():DomainPackage{return normalizePackage({id:'my-domain',version:'0.1.0',name:'新应用',description:'',ontology:{turtle:'',shapes:''},report:{title:'业务报告',template:'<!doctype html><html lang="zh-CN"><meta charset="UTF-8"><title>{{ title }}</title><body><h1>{{ title }}</h1><p>{{ result.summary }}</p><h2>决策结果</h2><ul>{% for d in result.decisions %}<li>{{ d.name | default(d.id) }}：{{ d.status }} / {{ d.value }}</li>{% endfor %}</ul><h2>证据摘要</h2><p>{{ evidenceDigest }}</p></body></html>'}});}
export function generatedOntology(pkg:DomainPackage){
 const ns='urn:uap:'+pkg.id+':';const lines=['@prefix uap: <'+ns+'> .','@prefix owl: <http://www.w3.org/2002/07/owl#> .','@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .','@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .'];
 const shapes=['@prefix uap: <'+ns+'> .','@prefix sh: <http://www.w3.org/ns/shacl#> .','@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .'];
 const datatype=(t:string)=>({number:'decimal',integer:'integer',boolean:'boolean',date:'date',string:'string'}[t]||'string');
 const valid=(s:string)=>/^[A-Za-z][A-Za-z0-9_-]*$/.test(s);
 const iri=(value:string)=>{if(!/^[A-Za-z][A-Za-z0-9+.-]*:[^\s<>"{}|^`\\]+$/.test(value))throw new Error('语义标识必须是安全的绝对 URI：'+value);return '<'+value+'>';};
 const classTerm=(type:Asset)=>type.classIri?iri(type.classIri):'uap:'+type.id;
 for(const type of pkg.objectTypes){if(!valid(type.id))throw new Error('对象标识需要以英文字母开头，只能包含字母、数字、下划线和连字符');const cls=classTerm(type);lines.push(cls+' a owl:Class .');const constraints=[];
  for(const f of type.fields||[]){if(!valid(f.name))throw new Error('字段标识不合法：'+f.name);if(f.propertyId&&!valid(f.propertyId))throw new Error('属性标识不合法：'+f.propertyId);const prop=f.propertyIri?iri(f.propertyIri):'uap:'+(f.propertyId||f.name);const target=f.refType?pkg.objectTypes.find(row=>row.id===f.refType):undefined;if(f.refType&&!target)throw new Error('关联对象不存在：'+f.refType);lines.push(prop+' a owl:'+(f.refType?'ObjectProperty':'DatatypeProperty')+' .');constraints.push('sh:property [ sh:path '+prop+' ; '+(target?'sh:nodeKind sh:IRI ; sh:class '+classTerm(target):'sh:datatype xsd:'+datatype(f.type))+' ; sh:maxCount 1'+(f.required?' ; sh:minCount 1':'')+' ]');}
  shapes.push('uap:'+type.id+'Shape a sh:NodeShape ; sh:targetClass '+cls+(constraints.length?' ; '+constraints.join(' ; '):'')+' .');
 }
 const merge=(old:string,generated:string)=>old.replace(/# BEGIN UAP GENERATED[\s\S]*?# END UAP GENERATED\n?/g,'').trim()+'\n\n# BEGIN UAP GENERATED\n'+generated+'\n# END UAP GENERATED\n';
 return {turtle:merge(pkg.ontology.turtle,lines.join('\n')),shapes:merge(pkg.ontology.shapes,shapes.join('\n'))};
}
