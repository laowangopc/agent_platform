import {usePageRefresh} from './PageRefresh';
import {useEffect,useState} from 'react';
import {Alert,App,Button,Card,InputNumber,Space,Switch,Table,Tag} from 'antd';
import {api,type Data} from './api';
import {errorMessage} from './display';
import {FieldLabel} from './EditorParts';

export default function HistoryRetention({active=true}:{active?:boolean}){
 const {message}=App.useApp(),[policy,setPolicy]=useState<Data>(),[preview,setPreview]=useState<Data>(),[batches,setBatches]=useState<Data[]>([]),[busy,setBusy]=useState(false),[error,setError]=useState(''),[dirty,setDirty]=useState(false);
 async function work(fn:()=>Promise<void>){setBusy(true);setError('');try{await fn();}catch(e){setError(errorMessage(e));}finally{setBusy(false);}}
 async function load(){const [p,b]=await Promise.all([api<Data>('/operations/history/policy'),api<Data[]>('/operations/history/batches')]);setPolicy(p);setBatches(b);setPreview(undefined);setDirty(false);}
 useEffect(()=>{void work(load);},[]);
 function change(key:string,value:unknown){setPolicy(p=>({...p,[key]:value}));setDirty(true);setPreview(undefined);}
 const pageRefreshManaged=usePageRefresh(()=>work(load),busy,dirty,active);
 return <Card title="历史数据管理" className="history-retention" extra={pageRefreshManaged?null:<Button disabled={busy||dirty} onClick={()=>void work(load)}>刷新</Button>}>
 {error&&<Alert type="error" message={error} closable onClose={()=>setError('')}/>}
 {policy&&<><div className="json-form-grid"><FieldLabel name="定期整理"><Switch checked={policy.enabled} onChange={value=>change('enabled',value)}/> <span>{policy.enabled?'每小时检查一次':'暂未启用'}</span></FieldLabel><FieldLabel name="任务记录保留天数" help="更早且已结束的任务移入历史查询；原编号、报告和证据保留。失败、待核对、运行中和项目引用任务不整理。"><InputNumber min={7} max={3650} value={policy.runHistoryDays} onChange={value=>change('runHistoryDays',value)} addonAfter="天"/></FieldLabel><FieldLabel name="至少保留最近任务"><InputNumber min={20} max={10000} value={policy.keepLatestRuns} onChange={value=>change('keepLatestRuns',value)} addonAfter="条"/></FieldLabel><FieldLabel name="已完成同步记录保留天数" help="只压缩已确认完成的同步回执；校验副本后才移除热表重复记录。可通过归档接口取回。"><InputNumber min={7} max={3650} value={policy.projectionReceiptDays} onChange={value=>change('projectionReceiptDays',value)} addonAfter="天"/></FieldLabel></div>
 <details className="form-advanced"><summary>更多设置</summary><FieldLabel name="每批处理上限"><InputNumber min={1} max={200} value={policy.batchSize} onChange={value=>change('batchSize',value)}/></FieldLabel><p className="muted">已发布资源、草稿、审计记录、报告文件和业务原始数据保留。</p></details>
 <Space wrap><Button type="primary" loading={busy} disabled={!dirty} onClick={()=>void work(async()=>{const {enabled,runHistoryDays,projectionReceiptDays,keepLatestRuns,batchSize}=policy;setPolicy(await api('/operations/history/policy',{enabled,runHistoryDays,projectionReceiptDays,keepLatestRuns,batchSize,expectedRevision:policy.revision},'PUT'));setDirty(false);message.success('保留规则已保存');})}>保存规则</Button><Button disabled={busy||dirty} onClick={()=>void work(async()=>setPreview(await api('/operations/history/preview')))}>查看本批影响</Button>{preview&&<Button disabled={busy||dirty||!policy.enabled||preview.policyRevision!==policy.revision} onClick={()=>void work(async()=>{const receipt=await api<Data>('/operations/history/execute',{expectedRevision:policy.revision});await load();message.success('已整理 '+receipt.runHistoryArchived+' 条历史任务、'+receipt.projectionReceiptsCompacted+' 条同步回执');})}>按规则整理</Button>}</Space>
 {preview&&<div className="bottom-card" role="status"><Tag>本批任务 {preview.runCandidates.length} 条</Tag><Tag>本批同步回执 {preview.projectionCandidates.length} 条</Tag><span>这是当前快照，执行时重新检查。</span></div>}
 <Table className="bottom-card" rowKey="id" size="small" dataSource={batches} pagination={false} locale={{emptyText:'尚无整理记录'}} columns={[{title:'执行时间',dataIndex:'createdAt'},{title:'结果',dataIndex:'status',render:v=><Tag color={v==='COMPLETED'?'green':'red'}>{v==='COMPLETED'?'已完成':'失败，原件保留'}</Tag>},{title:'历史任务',dataIndex:'runHistoryArchived'},{title:'已压缩同步回执',dataIndex:'projectionReceiptsCompacted'}]}/></>}
 </Card>;
}
