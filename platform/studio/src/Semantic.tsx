import {usePageRefresh} from './PageRefresh';
import JsonLdExchange from './JsonLdExchange';
import ReasoningPanel from './ReasoningPanel';
import ControlGateResult from './ControlGateResult';
import {useEffect,useState} from 'react';
import {Alert,Button,Card,Descriptions,Input,Select,Space,Table,Tabs,Tag} from 'antd';
import {api,Data,enc} from './api';
import {FieldLabel} from './EditorParts';
import {errorMessage,fieldLabel,statusLabel,valueLabel} from './display';

const truthNames:Record<string,string>={TRUE:'可证明成立',FALSE:'已证明不成立',UNKNOWN:'未知（现有事实不足以证明或否定）'};
const explanations:Record<string,string>={
 'Assertion is entailed by the immutable snapshot':'固定数据版本中的事实与公理可以推出此断言。',
 'Logical negation of the assertion is entailed':'固定数据版本可以推出此断言的否定。',
 'Neither assertion nor its negation is entailed under open-world semantics':'在开放世界语义下，现有事实既不能证明此断言，也不能证明其否定。',
 'Ontology is outside the OWL 2 DL profile':'业务规则超出当前 OWL 2 DL 推理范围。',
 'No inference is returned for an inconsistent snapshot':'数据版本存在逻辑不一致，本次不返回推理结论。',
 'Reasoner budget expired; no logical truth is returned':'推理超过资源预算，本次不返回逻辑结论。',
 'Snapshot does not exist':'指定数据版本不存在。',
};
function SemanticResult({result}:{result:Data}){
 const rows:Data[]=result.rows||result.results?.bindings||[],columns:string[]=result.columns||result.head?.vars||Array.from(new Set(rows.flatMap(row=>Object.keys(row)))),truth=result.truth;
 const items=[...(result.computeStatus?[{key:'computeStatus',label:'计算状态',children:statusLabel(result.computeStatus)}]:[]),...(result.status?[{key:'status',label:'状态',children:statusLabel(result.status)}]:[]),...(truth!==undefined?[{key:'truth',label:'逻辑结论',children:truth===null?'未返回逻辑结论':truthNames[truth]||valueLabel(truth)}]:[]),...(result.boolean!==undefined?[{key:'boolean',label:'是否存在匹配结果',children:result.boolean?'是':'否'}]:[]),...(result.snapshotId?[{key:'snapshotId',label:'数据版本',children:result.snapshotId}]:[])];
 return <div className="bottom-card">{items.length>0&&<Descriptions size="small" title="查询结果" items={items}/>} {result.explanation&&<p>{explanations[result.explanation]||errorMessage(result.explanation)}</p>}{(columns.length>0||Array.isArray(result.rows)||result.results?.bindings)&&<Table size="small" rowKey={(_,index)=>String(index)} dataSource={rows} locale={{emptyText:'未查询到符合条件的结果'}} columns={columns.map(column=>({title:fieldLabel(column),key:column,render:(_:unknown,row:Data)=>valueLabel(row[column]?.value??row[column],column)}))}/>}<details><summary>原始查询结果与技术详情</summary><pre className="json-view">{JSON.stringify(result,null,2)}</pre></details></div>;
}
export default function Semantic({pkg}:{pkg:Data}){
 const [snapshots,setSnapshots]=useState<Data[]>([]),[snapshotId,setSnapshotId]=useState(''),[query,setQuery]=useState('SELECT ?s ?p ?o WHERE { ?s ?p ?o } LIMIT 50'),[mode,setMode]=useState('materialized'),[result,setResult]=useState<Data>(),[busy,setBusy]=useState(false),[error,setError]=useState('');
 async function work(fn:()=>Promise<unknown>){setBusy(true);setError('');try{await fn();}catch(e){setError(errorMessage(e));}finally{setBusy(false);}}
 const load=async()=>{const r=(await api<Data[]>('/snapshots?packageId='+enc(pkg.id))).filter(s=>s.version===pkg.version);setSnapshots(r);if(!r.some(s=>s.id===snapshotId))setSnapshotId(r.find(s=>s.status==='READY')?.id||r.find(s=>s.status==='INVALID')?.id||'');};
 useEffect(()=>{void work(load);},[pkg.id,pkg.version]);
 const snapshot=snapshots.find(s=>s.id===snapshotId);
 const sparql=<><FieldLabel name="查询图"><Select value={mode} onChange={setMode} options={[{value:'asserted',label:'显式事实图'},{value:'materialized',label:'已物化推导图'}]}/></FieldLabel><Input.TextArea className="mono" aria-label="数据查询语句" rows={9} value={query} onChange={e=>setQuery(e.target.value)}/><Space style={{marginTop:18}}><Button type="primary" loading={busy} disabled={!snapshotId} onClick={()=>work(async()=>setResult(await api('/semantic/query',{snapshotId,query,mode})))}>执行只读查询</Button><Tag>结果查询 / 存在性查询</Tag></Space><p className="muted">物化图只包含引擎明确枚举的推导三元组。完整 OWL 蕴含请使用蕴含查询。</p></>;

 const pageRefreshManaged=usePageRefresh(()=>work(load),busy);
 return <><Card title="数据版本" extra={<Space>{!pageRefreshManaged&&<Button onClick={()=>work(load)}>刷新</Button>}<Button type="primary" disabled={pkg.status!=='PUBLISHED'} loading={busy} onClick={()=>work(async()=>{const s=await api<Data>('/snapshots',{packageId:pkg.id,version:pkg.version});await load();if(s.status==='READY')setSnapshotId(s.id);else throw new Error('数据版本未就绪：'+statusLabel(s.status)+'。请在数据版本历史中查看详情或重试。');})}>创建并验证数据版本</Button></Space>}><Select aria-label="语义查询数据版本" style={{width:'100%'}} value={snapshotId||undefined} onChange={setSnapshotId} options={snapshots.map(s=>({value:s.id,label:s.createdAt+' · '+s.objectCount+' 业务对象 · '+statusLabel(s.status),disabled:!['READY','INVALID'].includes(s.status)}))}/>{snapshot&&<Descriptions style={{marginTop:20}} size="small" items={[{key:'status',label:'状态',children:<Tag>{statusLabel(snapshot.status)}</Tag>},{key:'digest',label:'内容摘要',children:<span className="mono">{snapshot.digest?.slice(0,24)}</span>},{key:'count',label:'业务对象',children:snapshot.objectCount},...(snapshot.aboxManifest?.length?[{key:'file-facts',label:'文件实例事实',children:snapshot.aboxManifest.reduce((total:number,item:Data)=>total+(item.projection?.factCount||0),0)+' 条'}]:[])]}/>}</Card>{snapshot?.semantic?.validation?.controlGate&&<ControlGateResult gate={snapshot.semantic.validation.controlGate} quality={snapshot.semantic.validation.shapeValidation} queries={snapshot.semantic.validation.queries}/>} {error&&<Alert type="error" className="error-alert" message={error} closable onClose={()=>setError('')}/>}<Card title="语义查询" className="bottom-card"><Tabs items={[{key:'reasoning',label:'推理与依据',children:<ReasoningPanel pkg={pkg} snapshotId={snapshotId}/>},{key:'sparql',label:'事实查询（SPARQL）',children:sparql},{key:'jsonld',label:'语义交换（数据交换）',children:<JsonLdExchange pkg={pkg} snapshotId={snapshotId} onImported={load}/>},{key:'history',label:'数据版本历史',children:<Table rowKey="id" size="small" dataSource={snapshots} columns={[{title:'编号',dataIndex:'id'},{title:'状态',dataIndex:'status',render:value=>statusLabel(value)},{title:'对象数',dataIndex:'objectCount'},{title:'生成时间',dataIndex:'createdAt'},{title:'恢复',render:(_:unknown,s:Data)=>['PENDING','FAILED'].includes(s.status)?<Button loading={busy} onClick={()=>work(async()=>{setResult(await api('/snapshots/'+enc(s.id)+'/retry',{}));await load();})}>重试数据版本构建</Button>:null}]}/>} ]}/>{result&&<SemanticResult result={result}/>}</Card></>;
}
