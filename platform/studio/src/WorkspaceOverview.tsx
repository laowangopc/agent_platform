import {useEffect,useRef,useState} from 'react';
import {Button,Empty,Tabs,Tag} from 'antd';
import {AppstoreOutlined,ArrowRightOutlined,PlusOutlined} from '@ant-design/icons';
import {type Data} from './api';
import {statusLabel,uiLabel} from './display';
import SourceModeBadge from './SourceModeBadge';
import {runDisplaySubtitle,runDisplayTitle,runKindLabel} from './runPresentation';

export default function WorkspaceOverview({packages,runs,onNavigate,onPackage,onCreate}:{packages:Data[];runs:Data[];onNavigate:(id:string)=>void;onPackage:(pkg:Data)=>void;onCreate:()=>void}){
 const [view,setView]=useState('packages'),chosen=useRef(false);
 useEffect(()=>{if(!chosen.current)setView(packages.length||!runs.length?'packages':'runs');},[packages.length,runs.length]);
 return <section className="workspace-overview" aria-label="建设工作概览">
  <Tabs className="overview-tabs" activeKey={view} onChange={value=>{chosen.current=true;setView(value);}} items={[
   {key:'packages',label:'继续制作'+(packages.length?' · '+packages.length:''),children:packages.length?<>
    <div className="overview-section-bar"><span>最近编辑</span><Button type="link" onClick={()=>onNavigate('packages')}>查看全部 <ArrowRightOutlined aria-hidden="true"/></Button></div>
    <div className="domain-list overview-list">{packages.slice(0,4).map(pkg=><button key={pkg.id+'@'+pkg.version} onClick={()=>onPackage(pkg)}><span className="overview-item-icon" aria-hidden="true"><AppstoreOutlined aria-hidden="true"/></span><div className="domain-list-copy"><strong>{pkg.name}</strong><small>版本 {pkg.version}</small></div><Tag color={pkg.status==='PUBLISHED'?'green':undefined}>{statusLabel(pkg.status)}</Tag><ArrowRightOutlined aria-hidden="true"/></button>)}</div>
   </>:<div className="overview-empty"><Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无应用管理"><Button onClick={onCreate}>创建应用</Button></Empty></div>},
   {key:'runs',label:'最近任务'+(runs.length?' · '+runs.length:''),children:runs.length?<>
    <div className="overview-section-bar"><span>最近 {Math.min(4,runs.length)} 项</span><Button type="link" onClick={()=>onNavigate('runs')}>查看全部 <ArrowRightOutlined aria-hidden="true"/></Button></div>
    <div className="recent-runs overview-list">{runs.slice(0,4).map(run=><button key={run.id} onClick={()=>onNavigate('runs')} title={runDisplaySubtitle(run,packages)}><div className="overview-run-name"><strong>{runDisplayTitle(run,packages)}</strong><small>{runDisplaySubtitle(run,packages)}</small></div><span className="overview-run-source"><Tag bordered={false}>{runKindLabel(run)}</Tag>{run.sourceMode&&<SourceModeBadge value={run.sourceMode}/>}</span><span className="overview-run-date">{run.createdAt?new Date(run.createdAt).toLocaleString('zh-CN',{hour12:false}):'—'}<small>编号 {String(run.id||'').slice(0,8)}</small></span><Tag color={['FAILED','INVALID'].includes(run.status)?'red':run.status==='PARTIAL'?'orange':'blue'}>{statusLabel(run.status)}</Tag><ArrowRightOutlined aria-hidden="true"/></button>)}</div>
   </>:<div className="overview-empty"><Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无任务记录"><Button onClick={()=>onNavigate('execution')}>调试数字员工</Button></Empty></div>}
  ]}/>
 </section>;
}
