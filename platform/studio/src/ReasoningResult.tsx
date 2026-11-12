import {Alert,Button,Collapse,Descriptions,Empty,Space,Table,Tag,Tree} from 'antd';
import {Data,fileDownload} from './api';
import {errorMessage,statusLabel} from './display';
import ControlGateResult from './ControlGateResult';
import ABoxEvidence from './ABoxEvidence';

const states:Record<string,string>={RUNNING:'执行中',COMPLETED:'已完成',PARTIAL:'部分完成',FAILED:'失败',AVAILABLE:'已生成依据',NOT_REQUESTED:'未请求解释',NOT_APPLICABLE:'无需生成依据',NOT_ENTAILED:'没有可证明结论',TIMEOUT:'超时',ERROR:'解释未完成',RESOURCE_LIMIT:'达到计算上限',UNSUPPORTED:'超出支持范围',INCONSISTENT:'发现逻辑矛盾',COMPLETE:'计算完成'};
const truths:Record<string,string>={TRUE:'可证明成立',FALSE:'可证明不成立',UNKNOWN:'现有依据不足'};
const sourceKinds:Record<string,string>={ONTOLOGY_FILE:'本体文件',PACKAGE_ONTOLOGY:'应用规则',BUSINESS_FACTS:'业务事实',ABOX_FILE:'实例文件',ABOX_PROJECTED_FACTS:'筛选后的实例事实',PINNED_SNAPSHOT:'固定数据版本'};
export default function ReasoningResult({record,onError}:{record:Data;onError:(value:string)=>void}){
 const result=record.result||{},explanation=result.explanation||{},groups:Data[]=explanation.justifications||[],artifact=record.artifact||{},running=record.status==='RUNNING';
 const sources=Array.from(new Map(groups.flatMap(group=>(group.axioms||[]).flatMap((axiom:Data)=>axiom.sources||[])).map((source:Data)=>[source.sourceId,source])).values()) as Data[];
 const tree=groups.map((group,index)=>({key:group.id,title:'依据组 '+(index+1),children:(group.axioms||[]).map((axiom:Data)=>({key:group.id+axiom.id,title:axiom.description,children:(axiom.sources||[]).map((source:Data)=>({key:group.id+axiom.id+source.sourceId,title:(sourceKinds[source.kind]||'来源')+' · '+source.path}))}))}));
 return <section aria-label="推理结果" className="bottom-card">
  <Space wrap style={{marginBottom:16}}><Tag color={running?'processing':record.status==='FAILED'?'error':record.status==='PARTIAL'?'warning':'success'}>{states[record.status]||statusLabel(record.status)}</Tag>{result.computeStatus&&<Tag>{states[result.computeStatus]||result.computeStatus}</Tag>}</Space>
  <h3 style={{marginTop:0}}>{running?'正在查询固定数据版本':result.summary||truths[result.truth]||'查询结果'}</h3>
  {result.diagnosticOnly===true&&<Alert type="warning" message="仅供诊断" description={result.inputQuality==='LEGACY_NOT_REASSESSED'?'该历史数据版本未按当前质量机制复核；本次逻辑结果不能直接作为业务放行依据。':'当前输入质量未通过。本次结果用于定位问题，不能直接用于业务办理或批准。'}/>}
  {result.explanationMessage&&<p>{result.explanationMessage}</p>}
  {explanation.status&&<p>依据状态：{states[explanation.status]||explanation.status}</p>}
  {record.status==='PARTIAL'&&<Alert type="warning" message="本次结果不完整" description="已得到的结论与解释状态分别保留。请核对证据，不将缺少解释视为检查通过。"/>}
  {explanation.sourceCoverage==='SNAPSHOT_ONLY_OR_PARTIAL'&&<Alert type="info" message="部分依据只能追溯到固定数据版本" description="该历史版本没有完整的文件级对应关系，结果不会补造来源。"/>}
  {result.error&&<Alert type="error" message={errorMessage(result.error)}/>}
  {!running&&<Collapse style={{marginTop:16}} defaultActiveKey={groups.length?['basis']:[]} items={[
   {key:'basis',label:'结论依据',children:groups.length?<Tree style={{maxWidth:"100%",overflowX:"auto"}} blockNode defaultExpandAll treeData={[{key:'conclusion',title:'结论：'+(result.summary||truths[result.truth]||'发现逻辑矛盾'),children:tree}]}/>:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={result.truth==='UNKNOWN'?'现有依据无法证明该结论，也无法证明其否定。':'本次没有可展示的依据集合。'}/>},
   {key:'sources',label:'来源与版本',children:<Table size="small" rowKey="sourceId" dataSource={sources} pagination={{pageSize:5,hideOnSinglePage:true}} scroll={{x:600}} columns={[{title:'来源',dataIndex:'path'},{title:'类别',dataIndex:'kind',render:value=>sourceKinds[value]||'来源'},{title:'版本',render:(_:unknown,row:Data)=>row.version||(row.objects||[]).map((item:Data)=>item.objectId+' · '+item.objectRevision).join('、')||'固定数据版本'},{title:'文件摘要',dataIndex:'sha256',render:value=><span className="mono">{value?.slice(0,16)}</span>}]}/>},
   ...(result.classes?[{key:'classes',label:'概念层级',children:<Table size="small" rowKey="classIri" dataSource={result.classes} pagination={{pageSize:10}} scroll={{x:600}} columns={[{title:'概念',dataIndex:'classIri'},{title:'上级概念',dataIndex:'superClassIris',render:(values:string[])=>values.join('、')},{title:'能否成立',dataIndex:'satisfiable',render:(value:boolean)=>value?'可能成立':'无法成立'}]}/>}]:[]),
   {key:'technical',label:'运行与技术详情',children:<><Descriptions size="small" column={1} items={[{key:'run',label:'运行编号',children:record.runId},{key:'snapshot',label:'数据版本',children:record.snapshotId},{key:'sha',label:'证据摘要',children:<span className="mono">{artifact.sha256||'尚未封存'}</span>},{key:'bytes',label:'证据大小',children:artifact.bytes===undefined?'尚未封存':artifact.bytes+' 字节'}]}/><p>依据集合经过充分性复核；当前图表示来源、依据与结论的对应关系，不是逐步证明树。搜索受数量与时间预算约束，不保证枚举全部解释。</p><pre className="json-view">{JSON.stringify(record,null,2)}</pre></>}
  ]}/>}
  <ABoxEvidence manifest={record.binding?.aboxManifest}/>{artifact.downloadPath&&<Button style={{marginTop:20}} onClick={()=>void fileDownload(artifact.downloadPath,'本体查询证据-'+record.runId+'.json').catch(error=>onError(errorMessage(error)))}>下载证据</Button>}
  {result.controlGate&&<ControlGateResult gate={result.controlGate}/>}
 </section>;
}
