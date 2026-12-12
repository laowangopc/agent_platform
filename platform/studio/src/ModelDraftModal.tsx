import {Alert,Button,Input,Modal,Select,Space,Table,Tabs,Tag} from 'antd';
import {useEffect,useState} from 'react';
import {Asset,DomainPackage} from './domain';
import {FieldLabel} from './EditorParts';
import {api,enc} from './api';
import {errorMessage,uiLabel} from './display';
import {SEVERITY,draftRequest,draftableConnections,findingText,mergeDraft,verificationRows} from './modelDraftModel';

/** Phase 4 slice 4 item 4: draft object types and relationships from a registered data source, then merge the picked parts. */
export default function ModelDraftModal({open,pkg,onClose,onMerge}:{open:boolean;pkg:DomainPackage;onClose:()=>void;onMerge:(patch:Partial<DomainPackage>)=>void}){
 const [connections,setConnections]=useState<Asset[]>([]),[connectionId,setConnectionId]=useState<string>(),[schema,setSchema]=useState(''),[tables,setTables]=useState('');
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[draft,setDraft]=useState<Asset>(),[types,setTypes]=useState<string[]>([]),[relationships,setRelationships]=useState<string[]>([]);
 const [result,setResult]=useState<{added:Asset;conflicts:string[]}>();
 useEffect(()=>{if(!open)return;setError('');api<Asset[]>('/connections').then(list=>setConnections(draftableConnections(list||[]))).catch(e=>setError(errorMessage(e)));},[open]);
 const connection=connections.find(c=>c.id===connectionId);
 async function run(){if(!connection)return;setBusy(true);setError('');setResult(undefined);try{const out=await api<Asset>('/connections/'+enc(connection.id)+'/draft-model',draftRequest(connection.adapter,schema,tables));setDraft(out);setTypes((out.objectTypes||[]).map((t:Asset)=>t.id));setRelationships((out.relationships||[]).map((r:Asset)=>r.id));}catch(e){setError(errorMessage(e));}finally{setBusy(false);}}
 function merge(){if(!draft)return;const out=mergeDraft(pkg,draft,types,relationships);onMerge({objectTypes:out.objectTypes,relationships:out.relationships});setResult({added:out.added,conflicts:out.conflicts});}
 const close=()=>{setDraft(undefined);setResult(undefined);onClose();};
 const findings:Asset[]=draft?.findings||[];
 return <Modal open={open} width={1100} title="从数据源起草对象模型" onCancel={close} footer={<Space><Button onClick={close}>{result?'完成':'取消'}</Button><Button type="primary" disabled={!draft||!!result||(!types.length&&!relationships.length)} onClick={merge}>合并选中的内容到草稿</Button></Space>}>
  <Alert type="info" showIcon message="起草结果只是草稿" description="平台读取数据源的表结构，并统计行数、空值、主键和关联是否对得上，不读取也不显示具体数据。合并后请补全名称和说明，点击“业务资料规则”中的“从对象模型更新定义”，校验通过后提交另一人复核，复核通过才能发布。"/>
  {error&&<Alert style={{marginTop:12}} type="error" showIcon message={error}/>}
  <div className="asset-fields" style={{marginTop:12}}>
   <FieldLabel name="数据连接" help="只列出 PostgreSQL、SQLite 和 CSV 连接。起草使用连接登记的只读账号，账号需要能读取系统目录。"><Select style={{width:'100%'}} value={connectionId} onChange={v=>{setConnectionId(v);setDraft(undefined);setResult(undefined);}} placeholder="选择连接" options={connections.map(c=>({value:c.id,label:(c.name||c.id)+'（'+uiLabel(c.adapter)+'）'}))}/></FieldLabel>
   {connection&&connection.adapter!=='csv'&&<FieldLabel name="数据库模式" help="PostgreSQL 默认 public；SQLite 不需要填写。"><Input value={schema} onChange={e=>setSchema(e.target.value)} placeholder={connection.adapter==='postgresql'?'public':''}/></FieldLabel>}
  </div>
  {connection&&connection.adapter!=='csv'&&<FieldLabel name="要起草的表" help="每行一个表名，或用逗号分隔；留空表示全部可读取的表（最多 50 张）。"><Input.TextArea rows={2} value={tables} onChange={e=>setTables(e.target.value)}/></FieldLabel>}
  <Button type="primary" loading={busy} disabled={!connection} onClick={run}>起草</Button>
  {result&&<Alert style={{marginTop:12}} type={result.conflicts.length?'warning':'success'} showIcon message={`已合并：对象类型 ${result.added.types} 个、字段 ${result.added.fields} 个、关系 ${result.added.relationships} 条。下一步：补全名称和说明 → 从对象模型更新定义 → 校验 → 提交复核。`} description={result.conflicts.length?<ul>{result.conflicts.map(x=><li key={x}>{x}</li>)}</ul>:undefined}/>}
  {draft&&<Tabs style={{marginTop:12}} items={[
   {key:'types',label:`对象类型（${(draft.objectTypes||[]).length}）`,children:<Table rowKey="id" size="small" pagination={false} dataSource={draft.objectTypes||[]} rowSelection={{selectedRowKeys:types,onChange:keys=>setTypes(keys.map(String))}}
    expandable={{expandedRowRender:(t:Asset)=><Table rowKey="name" size="small" pagination={false} dataSource={t.fields||[]} columns={[{title:'字段',dataIndex:'name'},{title:'名称',dataIndex:'label'},{title:'类型',render:(_:unknown,f:Asset)=>uiLabel(f.type)},{title:'必填',render:(_:unknown,f:Asset)=>f.required?'是':'否'},{title:'关联到',dataIndex:'refType'},{title:'来源列',render:(_:unknown,f:Asset)=><span className="mono">{f.draftSource?.column}（{f.draftSource?.sourceType}）</span>}]}/>}}
    columns={[{title:'编号',dataIndex:'id'},{title:'名称',dataIndex:'name'},{title:'来源表',render:(_:unknown,t:Asset)=><span className="mono">{t.draftSource?.table}</span>},{title:'字段数',render:(_:unknown,t:Asset)=>(t.fields||[]).length},{title:'已存在',render:(_:unknown,t:Asset)=>(pkg.objectTypes||[]).some(x=>x.id===t.id)?<Tag color="orange">只追加新字段</Tag>:null}]}/>},
   {key:'relationships',label:`业务关系（${(draft.relationships||[]).length}）`,children:<Table rowKey="id" size="small" pagination={false} dataSource={draft.relationships||[]} rowSelection={{selectedRowKeys:relationships,onChange:keys=>setRelationships(keys.map(String))}}
    columns={[{title:'编号',dataIndex:'id'},{title:'两端',render:(_:unknown,r:Asset)=>`${r.source} · ${r.sourceField} → ${r.target}`},{title:'数量',render:(_:unknown,r:Asset)=>r.cardinality==='one'?'一对一':'多对一'},{title:'来源外键',render:(_:unknown,r:Asset)=><span className="mono">{r.draftSource?.table}.{r.draftSource?.column} → {r.draftSource?.refTable}.{r.draftSource?.refColumn}</span>}]}/>},
   {key:'verification',label:`数据核实（${findings.filter(f=>f.severity==='warning').length} 项需要核实）`,children:<>
    <Table rowKey="table" size="small" pagination={false} dataSource={verificationRows(draft)} columns={[{title:'表',dataIndex:'table'},{title:'行数',dataIndex:'rowCount'},{title:'范围',render:(_:unknown,r:Asset)=>r.tenantScoped?'当前租户':'全表'},{title:'主键',dataIndex:'primaryKey'},{title:'主键唯一',dataIndex:'primaryKeyUnique'},{title:'空值最多的列',dataIndex:'highestNullRate'},{title:'关联对不上',render:(_:unknown,r:Asset)=>r.orphans?<Tag color="orange">{r.orphans} 行</Tag>:'0'}]}/>
    <ul style={{marginTop:12}}>{findings.map((f,i)=><li key={i}><Tag color={SEVERITY[f.severity as keyof typeof SEVERITY]?.color}>{SEVERITY[f.severity as keyof typeof SEVERITY]?.label||f.severity}</Tag>{findingText(f)}</li>)}</ul>
    {draft.governedQuerySuggestion&&<Alert type="info" showIcon message="受控问数登记建议" description={<>管理员可以参考下面的内容，在连接配置中登记受控问数（tenantColumn 为空时需要补填）。平台不会自动写入连接。<pre className="mono">{JSON.stringify(draft.governedQuerySuggestion,null,2)}</pre></>}/>}
   </>},
  ]}/>}
 </Modal>;
}
