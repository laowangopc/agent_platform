import {Statistic} from 'antd';
import type {Data} from './api';
import {boundPage,matchesPageQuery} from './pageRuntime';

type PageData={records:Record<string,Data[]>;denied:string[];loading:boolean;root:string};
export default function PageStatistic({pkg,page,component,data,selected,roles}:{pkg:Data;page?:Data;component:Data;data:PageData;selected?:Data;roles:string[]}){
 const binding=component.binding||{},view=boundPage(page,component),type=view.objectType||data.root,method=binding.aggregate||'sum';
 const definition=(pkg.objectTypes||[]).find((t:Data)=>t.id===type),field=component.field||binding.valueField;
 const title=component.label||'业务指标',unavailable=(value:string)=><Statistic title={title} value={value}/>;
 if(!['sum','avg','min','max','count'].includes(method))return unavailable('统计配置暂不可用');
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
