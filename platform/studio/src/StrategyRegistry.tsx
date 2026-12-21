import {useEffect,useState} from 'react';
import {Alert,Button,Card,Descriptions,Empty,Input,Radio,Select,Space,Table,Tag} from 'antd';
import {PlusOutlined,ReloadOutlined,RollbackOutlined} from '@ant-design/icons';
import {api,Data,enc} from './api';
import {FieldLabel,JsonEditor,EditorModal} from './EditorParts';
import {errorMessage} from './display';
import {usePageRefresh} from './PageRefresh';
import PackageSelect from './PackageSelect';
import {activationOperationNames,canActivate,personName,canRegister,registerBody,requiredText,reviewBody,rollbackTarget,signatureLabel,strategyActions,strategyStatusNames,type RegisterDraft} from './strategyRegistryModel';

const statusColor:Record<string,string>={DRAFT:'default',REVIEW:'blue',APPROVED:'green',REJECTED:'red',RETIRED:'default'};
function Status({value}:{value:string}){return <Tag color={statusColor[value]||'default'}>{strategyStatusNames[value]||value}</Tag>;}
function time(value:unknown){if(!value)return '—';const parsed=new Date(String(value));return Number.isNaN(parsed.getTime())?String(value):parsed.toLocaleString('zh-CN',{hour12:false});}
type Pending={kind:'review'|'activate'|'retire'|'rollback';version?:Data;decision?:string;text?:string};

/** Recommendation strategy registry: register, independent review and signing, activation and rollback. */
export default function StrategyRegistry({who}:{who:Data}){
 const [items,setItems]=useState<Data[]>([]),[detail,setDetail]=useState<Data>(),[busy,setBusy]=useState(false),[error,setError]=useState(''),[registering,setRegistering]=useState<RegisterDraft>(),[pending,setPending]=useState<Pending>();
 async function work(fn:()=>Promise<unknown>){setBusy(true);setError('');try{await fn();}catch(e){setError(errorMessage(e));}finally{setBusy(false);}}
 async function load(){setItems(await api<Data[]>('/strategies'));}
 async function open(id:string){setDetail(await api<Data>('/strategies/'+enc(id)));}
 async function refresh(){await load();if(detail)await open(detail.strategyId);}
 useEffect(()=>{void work(load);},[]);
 const pageRefreshManaged=usePageRefresh(()=>void work(refresh),busy);
 const versions:Data[]=detail?.versions||[],activations:Data[]=[...(detail?.activations||[])].reverse(),target=rollbackTarget(detail);
 const person=(subject:unknown)=>{const name=personName(detail,subject);return name!==String(subject??'')&&subject?<span title={'平台用户编号 '+String(subject)}>{name}</span>:name;};
 const base=(version:Data)=>'/strategies/'+enc(version.strategyId)+'/versions/'+enc(version.version);
 async function register(){if(!registering)return;const created=await api<Data>('/strategies',registerBody(registering));setRegistering(undefined);await load();await open(created.strategyId);}
 async function submit(version:Data){await api<Data>(base(version)+'/submit',{expectedRevision:version.revision});await refresh();}
 async function confirm(){
  if(!pending||!detail)return;const version=pending.version;
  if(pending.kind==='review'&&version)await api<Data>(base(version)+'/review',reviewBody(pending.decision||'',pending.text||'',version.revision));
  else if(pending.kind==='retire'&&version)await api<Data>(base(version)+'/retire',{expectedRevision:version.revision,note:requiredText(pending.text,'退役说明')});
  else if(pending.kind==='activate'&&version)await api<Data>('/strategies/'+enc(detail.strategyId)+'/activate',{version:version.version,reason:requiredText(pending.text,'启用原因')});
  else if(pending.kind==='rollback')await api<Data>('/strategies/'+enc(detail.strategyId)+'/rollback',{reason:requiredText(pending.text,'回滚原因')});
  setPending(undefined);await refresh();
 }
 const titles:Record<Pending['kind'],string>={review:'独立复核策略版本',activate:'启用策略版本',retire:'退役策略版本',rollback:'回滚推荐策略'};
 const okText:Record<Pending['kind'],string>={review:pending?.decision==='reject'?'退回':'批准并签名',activate:'启用',retire:'退役',rollback:'回滚'};
 return <>
  {error&&<Alert type="error" className="error-alert" closable onClose={()=>setError('')} message="推荐策略操作未完成" description={error}/>}
  <div className="toolbar"><p className="muted">排序策略版本须经另一人复核签名、在生效期内启用后，推荐排序才会使用；包内策略只作登记来源。</p><Space>{!pageRefreshManaged&&<Button icon={<ReloadOutlined aria-hidden="true"/>} loading={busy} onClick={()=>void work(refresh)}>刷新</Button>}<Button type="primary" disabled={!canRegister(who)} icon={<PlusOutlined aria-hidden="true"/>} onClick={()=>setRegistering({source:'package'})}>登记策略版本</Button></Space></div>
  <Table rowKey="strategyId" dataSource={items} loading={busy} pagination={false} locale={{emptyText:<Empty description="尚未登记推荐策略"/>}} columns={[{title:'策略编号',dataIndex:'strategyId',render:(value:string)=><span className="mono">{value}</span>},{title:'已登记版本数',dataIndex:'versions'},{title:'当前启用版本',dataIndex:'activeVersion',render:(value:string)=>value?<Tag color="green">{value}</Tag>:<Tag>未启用</Tag>},{title:'操作',render:(_:unknown,row:Data)=><Button onClick={()=>void work(()=>open(row.strategyId))}>查看版本</Button>}]}/>
  {detail&&<Card className="bottom-card" title={<span className="mono">{detail.strategyId}</span>} extra={<Space>{detail.activeVersion?<Tag color="green">当前启用 {detail.activeVersion}</Tag>:<Tag>未启用</Tag>}<Button icon={<RollbackOutlined aria-hidden="true"/>} disabled={!canActivate(who)||!detail.activeVersion} onClick={()=>setPending({kind:'rollback',text:''})}>回滚</Button></Space>}>
   <Alert type="info" showIcon className="bottom-card" message="复核与启用分开" description="登记人或所有者提交后，须由另一位复核人员批准，批准时服务端签名；之后由业务人员（OPERATOR）或管理员启用。回滚只回到当前启用版本登记的“回滚到”版本，原记录全部保留。"/>
   <Table rowKey="version" dataSource={versions} pagination={false} size="small" columns={[
    {title:'版本',dataIndex:'version'},
    {title:'状态',dataIndex:'status',render:(value:string)=><Status value={value}/>},
    {title:'所有者',dataIndex:'owner',render:person},
    {title:'生效期',render:(_:unknown,row:Data)=><small>{time(row.effectiveFrom)} 至 {row.effectiveTo?time(row.effectiveTo):'不限'}</small>},
    {title:'回滚到',dataIndex:'rollbackTo',render:(value:string)=>value||'—'},
    {title:'签名',key:'signature',render:(_:unknown,row:Data)=>{const label=signatureLabel(row);return <Tag color={label.tone==='default'?undefined:label.tone}>{label.text}</Tag>;}},
    {title:'配置摘要',dataIndex:'configDigest',render:(value:string)=><span className="mono" title={value}>{value?.slice(0,16)}</span>},
    {title:'操作',render:(_:unknown,row:Data)=>{const actions=strategyActions(row,who,detail.activeVersion);return <Space wrap>
     {actions.includes('submit')&&<Button size="small" loading={busy} onClick={()=>void work(()=>submit(row))}>提交复核</Button>}
     {actions.includes('review')&&<Button size="small" type="primary" onClick={()=>setPending({kind:'review',version:row,decision:'approve',text:''})}>复核</Button>}
     {actions.includes('activate')&&<Button size="small" type="primary" onClick={()=>setPending({kind:'activate',version:row,text:''})}>启用此版本</Button>}
     {actions.includes('retire')&&<Button size="small" danger onClick={()=>setPending({kind:'retire',version:row,text:''})}>退役</Button>}
    </Space>;}}]}
    expandable={{expandedRowRender:(row:Data)=><Descriptions size="small" column={2} items={[
     {key:'createdBy',label:'登记人',children:person(row.createdBy)},
     {key:'source',label:'来源',children:row.source?.packageId?row.source.packageId+' · '+row.source.version:'直接填写的配置'},
     {key:'submitted',label:'提交人',children:person(row.review?.submittedBy)},
     {key:'approved',label:'批准人',children:row.review?.approvedBy?<>{person(row.review.approvedBy)} · {time(row.review.approvedAt)}</>:'—'},
     {key:'rejected',label:'退回',children:row.review?.rejectedBy?<>{person(row.review.rejectedBy)}：{row.review.reason}</>:'—'},
     {key:'retired',label:'退役',children:row.review?.retiredBy?<>{person(row.review.retiredBy)}：{row.review.retirementNote}</>:'—'},
     {key:'note',label:'复核说明',children:row.review?.note||'—'},
     {key:'digest',label:'完整配置摘要',children:<span className="mono">{row.configDigest}</span>}
    ]}/>}}/>
   <h3 className="bottom-card">启用记录</h3>
   <Table rowKey="id" dataSource={activations} pagination={false} size="small" locale={{emptyText:'尚无启用记录'}} columns={[{title:'序号',dataIndex:'seq'},{title:'操作',dataIndex:'operation',render:(value:string)=>activationOperationNames[value]||value},{title:'启用版本',dataIndex:'version'},{title:'上一版本',dataIndex:'previousVersion',render:(value:string)=>value||'—'},{title:'操作人',dataIndex:'actor',render:person},{title:'原因',dataIndex:'reason'},{title:'时间',dataIndex:'createdAt',render:time}]}/>
  </Card>}
  <EditorModal title="登记策略版本" feedback={error} open={!!registering} width={850} confirmLoading={busy} okText="登记为草稿" onCancel={()=>setRegistering(undefined)} onOk={()=>work(register)}>
   <FieldLabel name="策略来源" help="从已发布应用导入时，使用应用中固定的推荐策略及其摘要；直接填写时由服务端校验配置。"><Radio.Group value={registering?.source} onChange={event=>setRegistering({...registering!,source:event.target.value})} options={[{value:'package',label:'从已发布应用导入'},{value:'config',label:'直接填写策略配置'}]}/></FieldLabel>
   {registering?.source==='package'?<FieldLabel name="已发布应用" required help="只接受已发布且带推荐策略的应用版本。"><PackageSelect value={registering.packageRef||''} onChange={packageRef=>setRegistering({...registering,packageRef})}/></FieldLabel>
    :<JsonEditor sourceOnly value={registering?.config??{}} rows={14} label="策略配置" onChange={config=>setRegistering({...registering!,config})}/>}
   <div className="two-columns">
    <FieldLabel name="生效开始" required help="按本机时区选择，保存为国际标准时间。早于开始时间不能启用。"><Input type="datetime-local" value={registering?.effectiveFrom||''} onChange={event=>setRegistering({...registering!,effectiveFrom:event.target.value})}/></FieldLabel>
    <FieldLabel name="生效结束（可选）" help="留空表示不设结束时间；到期后不能再启用该版本。"><Input type="datetime-local" value={registering?.effectiveTo||''} onChange={event=>setRegistering({...registering!,effectiveTo:event.target.value})}/></FieldLabel>
   </div>
   <div className="two-columns">
    <FieldLabel name="回滚到（可选）" help="须是同一策略已登记的其他版本；启用本版本后，回滚会回到这里登记的版本。打开某个策略后再登记新版本时可选择。"><Select allowClear value={registering?.rollbackTo||undefined} onChange={rollbackTo=>setRegistering({...registering!,rollbackTo:rollbackTo||''})} options={versions.map(row=>({value:row.version,label:row.version+' · '+(strategyStatusNames[row.status]||row.status)}))}/></FieldLabel>
    <FieldLabel name="所有者（可选）" help="留空时为当前登录账号。所有者和登记人不能复核此版本。"><Input value={registering?.owner||''} onChange={event=>setRegistering({...registering!,owner:event.target.value})}/></FieldLabel>
   </div>
   <p className="muted">登记只创建草稿，不会启用；策略编号和版本取自配置本身，已登记的版本不能覆盖。</p>
  </EditorModal>
  <EditorModal title={pending?titles[pending.kind]:''} feedback={error} open={!!pending} confirmLoading={busy} okText={pending?okText[pending.kind]:''} okButtonProps={{danger:pending?.kind==='retire'||pending?.kind==='rollback'||pending?.decision==='reject'}} onCancel={()=>setPending(undefined)} onOk={()=>work(confirm)}>
   {pending?.version&&<p>版本 <strong>{pending.version.version}</strong> · <Status value={pending.version.status}/> · 摘要 <span className="mono">{pending.version.configDigest?.slice(0,16)}</span></p>}
   {pending?.kind==='review'&&<FieldLabel name="复核结论"><Select value={pending.decision} onChange={decision=>setPending({...pending,decision})} options={[{value:'approve',label:'批准并签名'},{value:'reject',label:'退回'}]}/></FieldLabel>}
   {pending?.kind==='rollback'&&(target?<Alert type="warning" showIcon message={'将从 '+detail?.activeVersion+' 回滚到 '+target.version} description="目标版本须已批准签名且在生效期内，否则服务端会拒绝。"/>:<Alert type="error" showIcon message="当前启用版本没有登记“回滚到”版本" description="回滚会被服务端拒绝；可直接启用另一已批准版本。"/>)}
   {pending?.kind==='activate'&&<Alert type="info" showIcon message="启用后，新的推荐排序使用此版本" description="只有已批准签名且在生效期内的版本能启用；启用记录只追加，不会改写历史。"/>}
   <FieldLabel name={pending?.kind==='review'?(pending.decision==='reject'?'退回原因':'复核说明（可选）'):pending?.kind==='retire'?'退役说明':pending?.kind==='activate'?'启用原因':'回滚原因'} required={pending?.kind!=='review'||pending.decision==='reject'}><Input.TextArea rows={4} value={pending?.text||''} onChange={event=>setPending({...pending!,text:event.target.value})}/></FieldLabel>
  </EditorModal>
 </>;
}
