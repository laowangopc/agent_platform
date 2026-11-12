import {Collapse,Descriptions,Table,Tag} from 'antd';
import {Data} from './api';

export default function ABoxEvidence({manifest}:{manifest?:Data[]}){
 if(!manifest?.length)return null;
 const rows=manifest.flatMap(binding=>{const projection=binding.projection||binding;return (projection.sources||[]).map((source:Data)=>({...source,key:(binding.bundleId||'')+'@'+(binding.version||'')+'/'+source.sourceId,bundleId:binding.bundleId,bundleVersion:binding.version,asOf:projection.asOf}));});
 return <Collapse className="bottom-card" items={[{key:'abox',label:'本次使用的实例资料',children:<>
  <Descriptions size="small" column={1} items={manifest.map((binding,index)=>{const p=binding.projection||binding;return {key:index,label:binding.bundleId?(binding.bundleId+' · '+binding.version):'当前资料',children:<><Tag>{p.status==='SELECTED'?'已按固定范围选取':'仅保留为依据'}</Tag>{p.factCount||0} 条实例事实{p.asOf?' · '+p.asOf:''}</>};})}/>
  {rows.length>0&&<Table size="small" rowKey="key" dataSource={rows} pagination={{pageSize:5,hideOnSinglePage:true}} scroll={{x:650}} columns={[{title:'原始文件',dataIndex:'originalPath'},{title:'实际使用分组',dataIndex:'graphIris',render:(values:string[])=>values.map(v=>v==='@default'?'默认分组':v).join('、')},{title:'事实数',dataIndex:'factCount'},{title:'原件摘要',dataIndex:'originalSha256',render:(v:string)=><span className="mono" title={v}>{v?.slice(0,16)}</span>}]}/>}
  <p className="muted">仅选定的实例事实进入本次推理；原文件、规范化事实和固定版本的对应关系随证据保存。选取资料不代表业务批准。</p>
 </>}]}/>;
}
