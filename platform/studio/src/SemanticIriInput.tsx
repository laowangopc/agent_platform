import {useEffect,useState} from 'react';
import {AutoComplete} from 'antd';
import {api,Data,enc} from './api';
export default function SemanticIriInput({value,onChange,pkg,kind='concept'}:{value?:string;onChange:(value:string|undefined)=>void;pkg:Data;kind?:'concept'|'property'}){
 const [options,setOptions]=useState<{value:string;label:string}[]>([]);
 useEffect(()=>{let alive=true;const iris=new Set<string>();for(const type of pkg.objectTypes||[]){if(kind==='concept'&&type.classIri)iris.add(type.classIri);if(kind==='property')for(const field of type.fields||[])if(field.propertyIri)iris.add(field.propertyIri);}const refs=pkg.semanticMappingReferences||[];void Promise.allSettled(refs.map((ref:Data)=>api<Data>('/semantic-mappings/'+enc(ref.mappingId||ref.id)+'/versions/'+enc(ref.version)))).then(results=>{if(!alive)return;for(const result of results)if(result.status==='fulfilled')for(const row of result.value.definition?.mappings||[])for(const key of ['sourceIri','targetIri'])if(row[key])iris.add(row[key]);setOptions([...iris].sort().map(value=>({value,label:value})));});return ()=>{alive=false;};},[pkg.semanticMappingReferences,pkg.objectTypes,kind]);
 return <AutoComplete aria-label={kind==='concept'?'对象概念 URI':'字段属性 URI'} style={{width:'100%'}} value={value||''} onChange={value=>onChange(value||undefined)} options={options} placeholder={kind==='concept'?'选择已映射概念或输入绝对 URI':'选择已映射属性或输入绝对 URI'} filterOption={(input,option)=>String(option?.value||'').toLowerCase().includes(input.toLowerCase())}/>;
}
