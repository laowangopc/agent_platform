import {Statistic} from 'antd';
import {useEffect,useState} from 'react';
import {api} from './api';
import type {Data} from './api';
import {boundPage,matchesPageQuery} from './pageRuntime';

type PageData={records:Record<string,Data[]>;denied:string[];loading:boolean;root:string;business?:boolean};
export default function PageStatistic({pkg,page,component,data,selected,roles}:{pkg:Data;page?:Data;component:Data;data:PageData;selected?:Data;roles:string[]}){
 const binding=component.binding||{},view=boundPage(page,component),type=view.objectType||data.root,method=binding.aggregate||'sum';
 const definition=(pkg.objectTypes||[]).find((t:Data)=>t.id===type),field=component.field||binding.valueField;
 const title=component.label||'业务指标',unavailable=(value:string)=><Statistic title={title} value={value}/>;
 if(!['sum','avg','min','max','count'].includes(method))return unavailable('统计配置暂不可用');
 if(binding.scope!=='selected')return <ServerStatistic pkg={pkg} page={page} component={component} method={method} type={type} field={field} business={!!data.business} refreshKey={JSON.stringify(data)} />;
 if(data.denied.includes(type))return unavailable('无权查看');
 const records=data.records[type];if(!records)return unavailable(data.loading?'正在读取':'数据未就绪');
 if(binding.scope==='selected'&&(!selected||selected.type!==type))return unavailable('请先选择业务记录');
 const source=binding.scope==='selected'?[selected!]:records;
 const readable=(name:string)=>{
  const f=definition?.fields?.find((f:Data)=>f.name===name);
  return !!f&&f.readable!==false&&(!Array.isArray(f.readRoles)||f.readRoles.some((r:string)=>roles.includes(r)))&&!source.some(o=>o.redactedFields?.includes(name));
 };
 if(Object.keys(view.query?.filter||{}).some(name=>!readable(name)))return unavailable('无权查看');
 const rows=source.filter(o=>matchesPageQuery(o,view.query));
 if(method!=='count'&&!readable(field))return unavailable('无权查看');
 const values=rows.map(o=>o.values?.[field]),numbers=values.filter(v=>typeof v==='number'&&Number.isFinite(v)) as number[];
 let value:number|string='数据不足';
 if(method==='count')value=rows.length;
 else if(numbers.length){
  const sum=numbers.reduce((a,b)=>a+b,0);
  value=method==='avg'?sum/numbers.length:method==='min'?numbers.reduce((a,b)=>Math.min(a,b)):method==='max'?numbers.reduce((a,b)=>Math.max(a,b)):sum;
  if(!Number.isFinite(value))value='数值超出显示范围';
 }
 return <><Statistic title={title} value={value} precision={method==='count'?0:binding.precision??2} suffix={method==='count'?undefined:binding.unit}/>{method!=='count'&&numbers.length<values.length&&<small className="field-help">{values.length-numbers.length} 条缺失或非数值，未计入汇总。</small>}</>;
}
function ServerStatistic({pkg,page,component,method,type,field,business,refreshKey}:{pkg:Data;page?:Data;component:Data;method:string;type:string;field:string;business:boolean;refreshKey:string}){
 const [result,setResult]=useState<Data>(),[failure,setFailure]=useState(''),view=boundPage(page,component),query=JSON.stringify(view.query||{});
 const scope=JSON.stringify([pkg.id,pkg.version,component.id,method,type,field,business,query,refreshKey]);
 useEffect(()=>{let alive=true;const controller=new AbortController();setResult(undefined);setFailure('');const params=new URLSearchParams({packageId:pkg.id,version:pkg.version,type,method,field:field||'',business:String(business),viewQuery:query});void api<Data>('/data/objects/statistic?'+params,undefined,undefined,controller.signal).then(value=>{if(alive)setResult(value);}).catch(e=>{if(alive)setFailure(e.status===403?'无权查看':'暂时无法读取');});return()=>{alive=false;controller.abort();};},[scope]);
 const value=failure||(!result?'正在读取':result.status!=='COMPLETE'?'数据量较大，请用自助查询':result.value===null?'数据不足':result.value);
 return <><Statistic title={component.label||'业务指标'} value={value} precision={method==='count'?0:component.binding?.precision??2} suffix={method==='count'?undefined:component.binding?.unit}/>{result?.status==='COMPLETE'&&method!=='count'&&result.missingCount>0&&<small className="field-help">{result.missingCount} 条缺失或非数值，未计入汇总。</small>}</>;
}
