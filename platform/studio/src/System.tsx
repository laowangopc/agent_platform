import {usePageRefresh} from './PageRefresh';
import {useEffect,useRef,useState} from 'react';
import {Alert,Button,Card,Space,Table,Tabs,Tag} from 'antd';
import Operations from './Operations';
import HistoryRetention from './HistoryRetention';
import PagedTable from './PagedTable';
import PageSections from './PageSections';
import {api,Data,events,fileDownload} from './api';
import {errorMessage,uiLabel} from './display';
import RuntimeValue from './RecordView';

// Health checks have no tenant selection. Keep their raw evidence without
// presenting a context-free modelConfigured flag as this tenant's model state.
function serviceSummary(value:unknown):unknown{
 if(Array.isArray(value))return value.map(serviceSummary);
 if(value&&typeof value==='object')return Object.fromEntries(Object.entries(value).filter(([key])=>key!=='modelConfigured').map(([key,item])=>[key,serviceSummary(item)]));
 return value;
}

export default function System({who,onConfigureModel}:{who:Data;onConfigureModel?:()=>void}){
 const [system,setSystem]=useState<Data>({}),[capabilities,setCapabilities]=useState<Data>({}),[stream,setStream]=useState<Data[]>([]),[subscribe,setSubscribe]=useState(false),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const [model,setModel]=useState<Data>(),[modelError,setModelError]=useState('');
 const [section,setSection]=useState('overview');
 const generation=useRef(0),identity=JSON.stringify([who.tenantId,who.subject]);
 async function load(){
  const ticket=++generation.current;setBusy(true);setError('');setModelError('');
  const results=await Promise.allSettled([api<Data>('/system'),api<Data>('/capabilities'),api<Data>('/workbench/policies/model')]);
  if(ticket!==generation.current)return;
  results.forEach((result,index)=>{if(result.status==='rejected'){if(index===2){setModel(undefined);setModelError(errorMessage(result.reason));}else setError(errorMessage(result.reason));}else if(index===0)setSystem(result.value as Data);else if(index===1)setCapabilities(result.value as Data);else setModel(result.value as Data);});
  setBusy(false);
 }
 useEffect(()=>{setModel(undefined);void load();return()=>{generation.current++;};},[identity]);
 useEffect(()=>{if(!subscribe)return;const controller=new AbortController();void events(undefined,d=>setStream(s=>[d,...s].slice(0,100)),controller.signal).catch(e=>{if(!controller.signal.aborted){setError(errorMessage(e));setSubscribe(false);}});return ()=>controller.abort();},[subscribe,identity]);
 const pageRefreshManaged=usePageRefresh(load,busy,false,!['history','operations'].includes(section));
 return <>
  {error&&<Alert message={error} type="error" closable onClose={()=>setError('')}/>}
  <PageSections label="运行管理分区" activeKey={section} onChange={setSection} items={[
  {key:'overview',label:'服务状态',content:<><Card title="实际运行状态" extra={pageRefreshManaged?null:<Button loading={busy} onClick={load}>刷新检查</Button>}>
   <div className="status-overview-grid">{[{label:'平台服务',value:system.database==='REACHABLE'?'正常':system.database?'暂不可用':'正在检查'},{label:'语义服务',value:system.semantic?.status==='UP'?'正常':system.semantic?.status==='UNREACHABLE'?'暂不可用':system.semantic?.status?'已返回状态':'正在检查'},{label:'执行服务',value:system.worker?.status==='UP'?'正常':system.worker?.status==='UNREACHABLE'?'暂不可用':system.worker?.status?'已返回状态':'正在检查'}].map(item=><article key={item.label}><span>{item.label}</span><strong>{item.value}</strong></article>)}</div>
   <details className="service-detail-toggle"><summary>服务检查明细</summary><RuntimeValue value={serviceSummary(system)}/></details>
   <details className="bottom-card"><summary>原始运行记录</summary><pre className="json-view">{JSON.stringify(system,null,2)}</pre></details>
  </Card>
  <Card className="bottom-card" title="当前租户的共享模型" extra={onConfigureModel&&<Button onClick={onConfigureModel}>查看模型与密钥配置</Button>}>
   {modelError?<Alert type="warning" message="暂时无法读取模型选择" description={modelError}/>:model?<Space wrap><Tag color={model.modelRef?'blue':'default'}>{model.modelRef?'已固定模型版本':'尚未选择模型'}</Tag>{model.modelRef&&<span className="mono">{model.modelRef.id} · v{model.modelRef.version}</span>}</Space>:<span className="muted">正在读取当前选择…</span>}
  </Card></>},
   ...((who.roles||[]).includes('ADMIN')?[{key:'operations',label:'执行与恢复',content:<Operations active={section==='operations'}/>}]:[]),
   {key:'capabilities',label:'能力清单',content:<Card title="能力清单"><RuntimeValue value={capabilities}/><details className="bottom-card"><summary>原始能力协议</summary><pre className="json-view">{JSON.stringify(capabilities,null,2)}</pre></details><Space style={{marginTop:18}}><Button onClick={()=>fileDownload('/openapi','uap-openapi.json').catch(e=>setError(errorMessage(e)))}>下载接口规范（OpenAPI）</Button></Space></Card>},
   {key:'audit',label:'操作审计',content:<PagedTable kind="audit" rowKey={(r,i)=>String(r.id||i)} size="small" columns={[{title:'时间',dataIndex:'created_at'},{title:'用户',dataIndex:'subject_id'},{title:'操作',dataIndex:'action_name',render:value=><span title={String(value)}>{uiLabel(value)}</span>},{title:'资源',dataIndex:'resource_id'}]}/>},
   ...((who.roles||[]).includes('ADMIN')?[{key:'history',label:'历史数据',content:<HistoryRetention active={section==='history'}/>}]:[]),
   {key:'events',label:'实时事件',content:<Card title="实时事件"><Space><Button onClick={()=>setSubscribe(!subscribe)}>{subscribe?'停止订阅':'订阅事件'}</Button><Tag color={subscribe?'green':'default'}>{subscribe?'已订阅':'未订阅'}</Tag></Space><div className="bottom-card"><RuntimeValue value={stream}/></div><details><summary>原始事件数据</summary><pre className="json-view">{JSON.stringify(stream,null,2)}</pre></details></Card>}
  ]}/>
 </>;
}
