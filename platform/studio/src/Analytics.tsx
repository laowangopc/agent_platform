import {EditorModal,FieldLabel} from './EditorParts';
import {usePageRefresh} from './PageRefresh';
import PageSections from './PageSections';
import {useEffect,useRef,useState} from 'react';
import {Alert,App,Button,Card,Checkbox,ConfigProvider,Descriptions,Empty,Input,Modal,Select,Space,Spin,Table,Tabs,Tag} from 'antd';
import {DeleteOutlined,PlayCircleOutlined,PlusOutlined,ReloadOutlined,SaveOutlined} from '@ant-design/icons';
import {QueryBuilder,type Field,type RuleGroupType,type ValueEditorProps} from 'react-querybuilder';
import {AntDValueEditor,QueryBuilderAntD} from '@react-querybuilder/antd';
import 'react-querybuilder/dist/query-builder.css';
import {api,type Data,enc} from './api';
import {errorMessage,fieldLabel,statusLabel} from './display';
import {nextPatch} from './domain';
import {shouldShowCollectionEmpty,uniqueErrorMessages,type CollectionLoadState} from './accessModel';
import {availableQueryFields,buildAnalyticsQuery,displayAnalyticsValue,filterGroup,filterOperators,hydrateAnalyticsQuery,newAnalyticsQuery,queryParameters,serializeFilters,type FilterGroup} from './analyticsModel';

const operations=[{value:'count',label:'计数'},{value:'sum',label:'求和'},{value:'avg',label:'平均值'},{value:'min',label:'最小值'},{value:'max',label:'最大值'}];
const parameterTypes=[{value:'string',label:'文字'},{value:'number',label:'数值'},{value:'integer',label:'整数'},{value:'boolean',label:'是或否'},{value:'date',label:'日期'}];
const humanDate=(value:unknown)=>value?new Date(String(value)).toLocaleString('zh-CN',{hour12:false}):'—';
const def=(value:Data):Data=>value.definition||value;
const metricKey=(m:Data)=>m.id+'@'+m.version;
const metricDefinition=(value:Data)=>Object.fromEntries(['id','version','name','description','packageId','packageVersion','objectType','aggregation','field','allowedDimensions','source'].filter(key=>def(value)[key]!==undefined).map(key=>[key,def(value)[key]]));
const translations={fields:{title:'筛选字段'},operators:{title:'比较方式'},value:{title:'筛选值'},addRule:{label:'添加条件',title:'添加条件'},addGroup:{label:'添加条件组',title:'添加条件组'},removeRule:{label:'删除',title:'删除条件'},combinators:{title:'条件关系'},removeGroup:{label:'删除',title:'删除条件组'}};

function ParameterValueEditor(props:ValueEditorProps){
 if(['isNull','isNotNull'].includes(props.operator))return null;
 const parameter=typeof props.value==='string'&&props.value.startsWith('{{')&&props.value.endsWith('}}');
 return <Space wrap>{parameter?<Input aria-label={'参数名 '+props.field} value={props.value.slice(2,-2)} placeholder="例如 startDate" disabled={props.disabled} onChange={e=>props.handleOnChange('{{'+e.target.value+'}}')}/>:<AntDValueEditor {...props}/>} {props.operator!=='in'&&<Checkbox disabled={props.disabled} checked={parameter} onChange={e=>props.handleOnChange(e.target.checked?'{{p_'+props.field.replace(/[^A-Za-z0-9_]/g,'_').slice(0,50)+'}}':props.fieldData.valueEditorType==='select'?'false':'')}>使用参数</Checkbox>}</Space>;
}

export default function Analytics({who,initialTab='query',onDirty}:{who:Data;initialTab?:string;onDirty?:(value:boolean)=>void}){
 const {message}=App.useApp();
 const canBuild=(who.roles||[]).some((r:string)=>['ADMIN','BUILDER'].includes(r));
 // Saving a query card needs OPERATOR/BUILDER in Core; accounts without it (BUSINESS_USER only) run queries and shared cards and see no save controls.
 const canSave=(who.roles||[]).some((r:string)=>['ADMIN','BUILDER','OPERATOR'].includes(r));
 const [querySection,setQuerySection]=useState('configure');
 const [tab,setTab]=useState(initialTab),[snapshots,setSnapshots]=useState<Data[]>([]),[catalog,setCatalog]=useState<Data>(),[query,setQuery]=useState<Data>(newAnalyticsQuery('',''));
 const [filters,setFilters]=useState<FilterGroup>(filterGroup([])),[result,setResult]=useState<Data>(),[cards,setCards]=useState<Data[]>([]),[card,setCard]=useState<Data>();
 const [parameters,setParameters]=useState<Data[]>([]),[saveDialog,setSaveDialog]=useState(false),[cardForm,setCardForm]=useState<Data>({name:'',description:'',visibility:'PRIVATE'});
 const [busy,setBusy]=useState(false),[loading,setLoading]=useState(false),[error,setError]=useState(''),[dirty,setDirty]=useState(false),[metricDirty,setMetricDirty]=useState(false);
 const [snapshotLoadState,setSnapshotLoadState]=useState<CollectionLoadState>('idle'),[cardLoadState,setCardLoadState]=useState<CollectionLoadState>('idle');
 const generation=useRef(0),catalogGeneration=useRef(0);
 const types=catalog?.objectTypes||[],fields=availableQueryFields(types,query.objectType||'');
 const fieldOptions=fields.map(f=>({value:f.name,label:f.label}));
 const publishedMetrics=(catalog?.metrics||[]).filter((m:Data)=>def(m).objectType===query.objectType);
 const builderFields:Field[]=fields.map(f=>({name:f.name,label:f.label,inputType:f.type==='date'?'date':'text',...(f.type==='boolean'?{valueEditorType:'select' as const,values:[{name:'true',label:'是'},{name:'false',label:'否'}]}:{})}));
 const changed=()=>{setDirty(true);setResult(undefined);generation.current++;};
 useEffect(()=>{onDirty?.(dirty||metricDirty);},[dirty,metricDirty,onDirty]);
 useEffect(()=>{const warn=(e:BeforeUnloadEvent)=>{if(dirty||metricDirty){e.preventDefault();e.returnValue='';}};window.addEventListener('beforeunload',warn);return()=>{window.removeEventListener('beforeunload',warn);onDirty?.(false);generation.current++;catalogGeneration.current++;};},[dirty,metricDirty]);
 async function work(fn:()=>Promise<unknown>){setBusy(true);setError('');try{await fn();}catch(e){setError(errorMessage(e));}finally{setBusy(false);}}
 async function refresh(){
  setSnapshotLoadState('loading');setCardLoadState('loading');
  const outcomes=await Promise.allSettled([api<Data[]>('/analytics/snapshots'),api<Data[]>('/analytics/cards')]);
  const failures:string[]=[];
  outcomes.forEach((outcome,index)=>{if(index===0)setSnapshotLoadState(outcome.status==='fulfilled'?'loaded':'error');else setCardLoadState(outcome.status==='fulfilled'?'loaded':'error');if(outcome.status==='fulfilled'){if(index===0)setSnapshots(outcome.value.filter(s=>s.status==='READY'));else setCards(outcome.value);}else failures.push(outcome.reason?.status===403?'当前账号暂无查询权限，请联系管理员。':errorMessage(outcome.reason));});
  if(failures.length)throw new Error(uniqueErrorMessages(failures));
 }
 useEffect(()=>{void work(refresh);},[]);
 async function loadCatalog(snapshotId:string){
  const request=++catalogGeneration.current;setLoading(true);setCatalog(undefined);setResult(undefined);generation.current++;
  try{const value=await api<Data>('/analytics/catalog?snapshotId='+enc(snapshotId));if(request!==catalogGeneration.current)return;setCatalog(value);}
  finally{if(request===catalogGeneration.current)setLoading(false);}
 }
 function confirmLeave(fn:()=>void){if(!dirty){fn();return;}Modal.confirm({title:'离开未保存的查询？',content:'当前条件尚未保存为查询卡片。',okText:'放弃修改并离开',cancelText:'继续编辑',onOk:()=>{setDirty(false);fn();}});}
 function chooseSnapshot(snapshotId:string){confirmLeave(()=>{setCard(undefined);setFilters(filterGroup([]));setParameters([]);setQuery(newAnalyticsQuery(snapshotId,''));setDirty(false);void work(()=>loadCatalog(snapshotId));});}
 function chooseType(objectType:string){confirmLeave(()=>{setCard(undefined);setFilters(filterGroup([]));setParameters([]);setQuery(newAnalyticsQuery(query.snapshotId,objectType));setDirty(false);setResult(undefined);generation.current++;});}
 function update(value:Data){const next:Data={...query,...value,offset:0};const grouped=next.groupBy?.length||next.aggregates?.length||next.metricRefs?.length;const outputs=new Set([...(grouped?next.groupBy||[]:next.fields||[]),...(next.aggregates||[]).map((a:Data)=>a.alias),...(next.metricRefs||[]).map((m:Data)=>'metric:'+metricKey(m))]);next.orderBy=(next.orderBy||[]).filter((order:Data)=>outputs.has(order.field));setQuery(next);changed();}
 async function execute(offset=0){
  const body=buildAnalyticsQuery({...query,offset},filters,fields);const request=++generation.current;setResult(undefined);
  const value=card&&!dirty?await api<Data>('/analytics/cards/'+enc(card.id)+'/execute',{parameters:body.parameters,offset,limit:body.limit}):await api<Data>('/analytics/query',body);
  if(request===generation.current){setResult(value);setQuerySection("results");setQuery(current=>({...current,offset}));}
 }
 async function openCard(row:Data){
  const loaded=await api<Data>('/analytics/cards/'+enc(row.id)),definition=def(loaded);
  await loadCatalog(definition.query.snapshotId);
  setQuery({...hydrateAnalyticsQuery(definition.query),parameters:Object.fromEntries((definition.parameterDefinitions||[]).filter((p:Data)=>p.defaultValue!==undefined).map((p:Data)=>[p.name,p.defaultValue]))});
  setFilters(filterGroup(definition.query.filters||[]));setParameters(definition.parameterDefinitions||[]);setCard(loaded);setDirty(false);setTab('query');
 }
 function startSave(asNew=false){
  try{const body=buildAnalyticsQuery(query,filters,fields);setParameters(queryParameters(body.filters,fields,parameters));setCardForm({name:asNew?'':def(card||{}).name||'',description:def(card||{}).description||'',visibility:canBuild?def(card||{}).visibility||'PRIVATE':'PRIVATE',asNew:asNew||card?.canEdit===false});setSaveDialog(true);}
  catch(e){setError(errorMessage(e));}
 }
 async function saveCard(){
  if(!cardForm.name.trim())throw new Error('请填写查询名称。');
  const body=buildAnalyticsQuery(query,filters,fields);delete body.parameters;
  const definition={name:cardForm.name.trim(),description:cardForm.description||'',visibility:cardForm.visibility,query:body,parameterDefinitions:parameters};
  const updated=card&&!cardForm.asNew?await api<Data>('/analytics/cards/'+enc(card.id),{expectedRevision:card.revision,definition},'PUT'):await api<Data>('/analytics/cards',definition);
  setCard(updated);setDirty(false);setSaveDialog(false);await refresh();message.success('查询已保存。');
 }
 function parameterValue(parameter:Data,value:unknown){setQuery(current=>({...current,parameters:{...current.parameters,[parameter.name]:value}}));setResult(undefined);generation.current++;}
 const activeParameters=(()=>{try{return queryParameters(buildAnalyticsQuery(query,filters,fields).filters,fields,parameters);}catch{return parameters;}})();
 const metricChange=(values:string[])=>update({fields:values.length?query.groupBy||[]:query.fields?.length?query.fields:['$id'],metricRefs:values.map(value=>{const m=publishedMetrics.find((item:Data)=>metricKey(item)===value);return {id:m.id,version:m.version};})});
 const patchAggregate=(index:number,value:Data)=>update({fields:query.groupBy||[],aggregates:(query.aggregates||[]).map((a:Data,i:number)=>i===index?{...a,...value}:a)});
 const queryPanel=<PageSections label="查询操作分区" activeKey={querySection} onChange={setQuerySection} items={[{key:"configure",label:"设置条件",content:<Card title={card?def(card).name:'创建查询'} extra={<Space wrap>{canSave&&<><Button onClick={()=>startSave(true)} disabled={!query.objectType||busy}>另存为</Button><Button icon={<SaveOutlined aria-hidden="true"/>} onClick={()=>startSave()} disabled={!query.objectType||busy}>保存查询</Button></>}<Button type="primary" icon={<PlayCircleOutlined aria-hidden="true"/>} loading={busy} disabled={!catalog||!query.objectType||loading} onClick={()=>void work(()=>execute())}>运行查询</Button></Space>}>
   <div className="analytics-form-grid"><label>数据版本<Select aria-label="查询数据版本" showSearch optionFilterProp="label" value={query.snapshotId||undefined} placeholder="选择可用数据版本" onChange={chooseSnapshot} options={snapshots.map(s=>({value:s.id,label:(s.packageName||s.packageId)+' · '+(s.version||s.packageVersion||'')+' · '+humanDate(s.createdAt)}))}/></label>
   <label>业务对象<Select aria-label="查询业务对象" value={query.objectType||undefined} disabled={!catalog||loading} placeholder="选择业务对象" onChange={chooseType} options={types.map((t:Data)=>({value:t.id,label:fieldLabel(t.id,t.name)}))}/></label></div>
    {shouldShowCollectionEmpty(snapshots.length,snapshotLoadState)&&<Empty description="暂无可查询的数据版本。请联系建设人员准备业务数据。"/>}
   {loading&&<Spin/>}
   {query.objectType&&<><div className="analytics-section"><label>结果字段<Select aria-label="查询结果字段" mode="multiple" optionFilterProp="label" value={query.fields||[]} onChange={fields=>update({fields})} options={(query.groupBy?.length||query.aggregates?.length||query.metricRefs?.length)?fieldOptions.filter(f=>(query.groupBy||[]).includes(f.value)):fieldOptions} placeholder="选择要查看的字段"/></label></div>
   <div className="analytics-section"><strong>筛选条件</strong><p className="muted">所有条件同时满足时返回结果。列表值用英文逗号分隔。需要复用条件时，勾选“使用参数”，再填写参数名，如 startDate。</p>
    <QueryBuilderAntD><QueryBuilder fields={builderFields} query={filters as RuleGroupType} onQueryChange={(value:RuleGroupType)=>{setFilters(value as FilterGroup);try{if(JSON.stringify(serializeFilters(value as FilterGroup,fields))!==JSON.stringify(serializeFilters(filters,fields)))changed();}catch{changed();}}} operators={filterOperators} getOperators={name=>filterOperators.filter(operator=>{const type=fields.find(field=>field.name===name)?.type;return !(['contains','startsWith'].includes(operator.name)&&type!=='string')&&!(['gt','gte','lt','lte'].includes(operator.name)&&type==='boolean');})} getValueEditorSeparator={()=>'至'} controlElements={{addGroupAction:()=>null,combinatorSelector:()=>null,valueEditor:ParameterValueEditor}} translations={translations} autoSelectField autoSelectOperator addRuleToNewGroups={false}/></QueryBuilderAntD>
   </div>
   <details className="form-advanced"><summary>汇总与排序</summary><div className="analytics-form-grid analytics-section"><label>分组维度<Select aria-label="查询分组维度" mode="multiple" optionFilterProp="label" value={query.groupBy||[]} options={fieldOptions} onChange={groupBy=>update({groupBy,fields:groupBy.length?groupBy:(query.aggregates?.length||query.metricRefs?.length)?[]:['$id']})} placeholder="不分组时计算总体结果"/></label>
   <label>统一指标<Select aria-label="查询统一指标" mode="multiple" optionFilterProp="label" value={(query.metricRefs||[]).map(metricKey)} options={publishedMetrics.map((m:Data)=>({value:metricKey(m),label:def(m).name+' · '+m.version}))} onChange={metricChange} placeholder="选择已发布的指标口径"/></label></div>
   <div className="analytics-section"><div className="toolbar"><strong>临时汇总</strong><Button icon={<PlusOutlined aria-hidden="true"/>} onClick={()=>update({fields:query.groupBy||[],aggregates:[...(query.aggregates||[]),{alias:'total_'+crypto.randomUUID().replaceAll('-','').slice(0,10),label:'汇总'+((query.aggregates||[]).length+1),operation:'count'}]})}>添加汇总</Button></div>
   {(query.aggregates||[]).map((aggregate:Data,index:number)=><div className="analytics-aggregate" key={index}><Input aria-label={'汇总名称'+(index+1)} value={aggregate.label||aggregate.alias} onChange={e=>patchAggregate(index,{label:e.target.value})} placeholder="结果名称"/><Select aria-label={'汇总方式'+(index+1)} value={aggregate.operation} options={operations} onChange={operation=>patchAggregate(index,{operation})}/><Select aria-label={'汇总字段'+(index+1)} allowClear showSearch optionFilterProp="label" value={aggregate.field} options={fieldOptions.filter(f=>aggregate.operation==='count'||fields.find(x=>x.name===f.value)?.type==='number'||fields.find(x=>x.name===f.value)?.type==='integer')} placeholder={aggregate.operation==='count'?'全部记录':'选择数值字段'} onChange={field=>patchAggregate(index,{field})}/><Button type="text" danger icon={<DeleteOutlined aria-hidden="true"/>} aria-label={'删除汇总'+(index+1)} onClick={()=>update({aggregates:query.aggregates.filter((_:Data,i:number)=>i!==index)})}/></div>)}</div>
   <div className="analytics-form-grid"><label>排序字段<Select aria-label="查询排序字段" allowClear value={query.orderBy?.[0]?.field} options={[...fieldOptions.filter(f=>((query.groupBy?.length||query.aggregates?.length||query.metricRefs?.length)?query.groupBy:query.fields||[]).includes(f.value)),...(query.aggregates||[]).map((a:Data)=>({value:a.alias,label:a.label||a.alias})),...(query.metricRefs||[]).map((m:Data)=>({value:'metric:'+metricKey(m),label:def(publishedMetrics.find((p:Data)=>metricKey(p)===metricKey(m))||{}).name||m.id}))]} onChange={field=>update({orderBy:field?[{field,direction:query.orderBy?.[0]?.direction||'asc'}]:[]})} placeholder="按默认顺序"/></label><label>排序方式<Select aria-label="查询排序方式" disabled={!query.orderBy?.length} value={query.orderBy?.[0]?.direction||'asc'} options={[{value:'asc',label:'从小到大'},{value:'desc',label:'从大到小'}]} onChange={direction=>update({orderBy:query.orderBy?.length?[{...query.orderBy[0],direction}]:[]})}/></label></div>
   </details>
   {!!activeParameters.length&&<div className="analytics-section"><strong>本次查询参数</strong><div className="analytics-form-grid">{activeParameters.map((p:Data)=><label key={p.name}>{p.name}{p.type==='boolean'?<Select aria-label={'查询参数 '+p.name} allowClear value={query.parameters?.[p.name]} options={[{value:true,label:'是'},{value:false,label:'否'}]} onChange={value=>parameterValue(p,value)}/>:<Input aria-label={'查询参数 '+p.name} type={p.type==='date'?'date':'text'} value={query.parameters?.[p.name]??''} onChange={e=>parameterValue(p,e.target.value)}/>}</label>)}</div></div>}
   </>}
  </Card>},{key:"results",label:"查看结果",content:<>{result?<Card title="查询结果" extra={<Space><span className="muted">共 {result.totalRows} 条</span><Select aria-label="查询每页条数" value={query.limit} options={[25,50,100,200].map(value=>({value,label:value+' 条 / 页'}))} onChange={limit=>{setQuery({...query,limit,offset:0});changed();}}/></Space>}>
   <Table rowKey={(_,index)=>String((query.offset||0)+(index||0))} size="small" scroll={{x:600}} dataSource={result.rows||[]} columns={(result.columns||[]).map((column:Data)=>({key:column.key,dataIndex:column.key,title:column.label||column.key,render:displayAnalyticsValue}))} pagination={false}/>
   <div className="toolbar analytics-pagination"><span>第 {Math.floor((query.offset||0)/(query.limit||50))+1} 页</span><Space><Button disabled={busy||!(query.offset>0)} onClick={()=>void work(()=>execute(Math.max(0,query.offset-query.limit)))}>上一页</Button><Button disabled={busy||query.offset+query.limit>=result.totalRows} onClick={()=>void work(()=>execute(query.offset+query.limit))}>下一页</Button></Space></div>
   <details className="analytics-section"><summary>查看数据版本与计算依据</summary><Descriptions size="small" column={1} items={[{key:'package',label:'领域版本',children:(result.bindings?.packageId||'')+' · '+(result.bindings?.packageVersion||'')},{key:'snapshot',label:'数据版本',children:result.bindings?.snapshotId},{key:'metrics',label:'指标版本',children:(result.bindings?.metrics||[]).map((m:Data)=>metricKey(m)).join('、')||'本次未引用统一指标'}]}/>{(query.aggregates||[]).some((a:Data)=>a.operation==='avg')&&<p className="muted">平均值按 34 位有效数字计算。</p>}{canBuild&&<details><summary>高级查询计划（供建设人员）</summary><pre className="json-view">{JSON.stringify(result.plan,null,2)}</pre></details>}</details>
  </Card>:<Empty description="设置查询条件并运行后，在这里查看结果。"/>}</>}]}/>;
 const pageRefreshManaged=usePageRefresh(()=>work(refresh),busy||loading,false,tab!=='metrics');
 const cardsPanel=<Card title="已保存的查询" extra={pageRefreshManaged?null:<Button icon={<ReloadOutlined aria-hidden="true"/>} loading={busy} onClick={()=>void work(refresh)}>刷新列表</Button>}><Table rowKey="id" loading={busy} dataSource={cards} scroll={{x:600}} columns={[{title:'查询名称',render:(_:unknown,row:Data)=><strong>{def(row).name}</strong>},{title:'说明',render:(_:unknown,row:Data)=>def(row).description||'—'},{title:'可见范围',render:(_:unknown,row:Data)=><Tag>{def(row).visibility==='TENANT'?'团队':'仅自己'}</Tag>},{title:'更新时间',dataIndex:'updatedAt',render:humanDate},{title:'操作',render:(_:unknown,row:Data)=><Button onClick={()=>confirmLeave(()=>void work(()=>openCard(row)))}>打开查询</Button>}]} locale={{emptyText:shouldShowCollectionEmpty(cards.length,cardLoadState)?'保存查询后，可以在这里复用条件和指标。':null}}/></Card>;
 return <div className="analytics-workspace">{error&&<Alert type="error" showIcon message="操作未完成" description={error} closable onClose={()=>setError('')}/>}<Tabs activeKey={tab} onChange={key=>{setTab(key);}} items={[{key:'query',label:'自助查询',children:queryPanel},{key:'cards',label:'查询卡片',children:cardsPanel},{key:'metrics',label:'指标口径',children:<MetricRegistry active={tab==='metrics'} onDirty={setMetricDirty} who={who} snapshots={snapshots} catalog={catalog} onError={setError} onPublished={()=>query.snapshotId?loadCatalog(query.snapshotId):Promise.resolve()}/>}]} tabBarExtraContent={dirty?<Tag color="orange">查询尚未保存</Tag>:undefined}/>
  <EditorModal title="保存查询" open={saveDialog} onCancel={()=>setSaveDialog(false)} confirmLoading={busy} okText="保存" cancelText="取消" onOk={()=>void work(saveCard)} width={760}>
   <div className="analytics-form-grid"><FieldLabel name="查询名称" required><Input aria-label="查询卡片名称" value={cardForm.name} maxLength={120} onChange={e=>setCardForm({...cardForm,name:e.target.value})}/></FieldLabel><label>可见范围<Select aria-label="查询卡片可见范围" value={cardForm.visibility} options={[{value:'PRIVATE',label:'仅自己'},{value:'TENANT',label:'团队成员按各自权限使用',disabled:!canBuild}]} onChange={visibility=>setCardForm({...cardForm,visibility})}/></label></div>
   <label className="analytics-section">说明<Input.TextArea aria-label="查询卡片说明" value={cardForm.description} maxLength={2000} onChange={e=>setCardForm({...cardForm,description:e.target.value})}/></label>
   <p className="muted">卡片保存查询条件与数据、指标版本。团队成员执行时按各自的访问权限重新读取数据。</p>
   {!!parameters.length&&<Table size="small" pagination={false} rowKey="name" dataSource={parameters} columns={[{title:'参数',dataIndex:'name'},{title:'类型',render:(_:unknown,p:Data,index:number)=><Select value={p.type} options={parameterTypes} onChange={type=>setParameters(parameters.map((v,i)=>i===index?{...v,type}:v))}/>},{title:'必填',render:(_:unknown,p:Data,index:number)=><Checkbox checked={p.required} onChange={e=>setParameters(parameters.map((v,i)=>i===index?{...v,required:e.target.checked}:v))}/>}]}/>}
  </EditorModal>
 </div>;
}

function MetricRegistry({who,snapshots,catalog,onError,onPublished,onDirty,active}:{active:boolean;who:Data;snapshots:Data[];catalog?:Data;onError:(value:string)=>void;onPublished:()=>Promise<unknown>;onDirty:(value:boolean)=>void}){
 const {message}=App.useApp();const canBuild=(who.roles||[]).some((r:string)=>['ADMIN','BUILDER'].includes(r));
 const [metrics,setMetrics]=useState<Data[]>([]),[current,setCurrent]=useState<Data>(),[form,setForm]=useState<Data>(),[busy,setBusy]=useState(false),[localCatalog,setLocalCatalog]=useState<Data|undefined>(catalog);
 const [snapshotId,setSnapshotId]=useState(''),[dirty,setDirty]=useState(false);const request=useRef(0);
 const [formError,setFormError]=useState('');
 const [loadState,setLoadState]=useState<CollectionLoadState>('idle');
 useEffect(()=>{onDirty(dirty);return()=>onDirty(false);},[dirty,onDirty]);
 function changeForm(value:Data){setForm(value);setDirty(true);}
 function close(){request.current++;if(dirty)Modal.confirm({title:'放弃未保存的指标修改？',content:'保存草稿后才能保留当前修改。',okText:'放弃修改',cancelText:'继续编辑',onOk:()=>{setForm(undefined);setCurrent(undefined);setDirty(false);}});else{setForm(undefined);setCurrent(undefined);}}
 const fields=availableQueryFields(localCatalog?.objectTypes||[],form?.objectType||'');
 const options=fields.map(f=>({value:f.name,label:f.label}));
 async function work(fn:()=>Promise<unknown>){setBusy(true);onError('');setFormError('');try{await fn();}catch(e){const message=errorMessage(e);onError(message);setFormError(message);}finally{setBusy(false);}}
 async function load(){setLoadState('loading');try{setMetrics(await api<Data[]>('/analytics/metrics'));setLoadState('loaded');}catch(error){setLoadState('error');throw error;}}
 useEffect(()=>{void work(load);},[]);
 useEffect(()=>{if(catalog&&!form){setLocalCatalog(catalog);setSnapshotId(catalog.snapshot?.id||'');}},[catalog,!!form]);
 useEffect(()=>()=>{request.current++;},[]);
 async function selectSnapshot(id:string){const generation=++request.current;setSnapshotId(id);setDirty(true);setLocalCatalog(undefined);const value=await api<Data>('/analytics/catalog?snapshotId='+enc(id));if(generation===request.current){setLocalCatalog(value);setForm(f=>f?{...f,packageId:value.snapshot.packageId,packageVersion:value.snapshot.version||value.snapshot.packageVersion,objectType:'',field:undefined,allowedDimensions:[]}:f);}}
 function create(){request.current++;setFormError('');setDirty(false);setCurrent(undefined);const s=localCatalog?.snapshot||{};setSnapshotId(s.id||'');setForm({id:'',version:'1.0.0',name:'',description:'',packageId:s.packageId||'',packageVersion:s.version||s.packageVersion||'',objectType:'',aggregation:'count',allowedDimensions:[],source:''});}
 async function edit(row:Data,fork=false){const generation=++request.current;setDirty(false);const value=await api<Data>('/analytics/metrics/'+enc(row.id)+'/versions/'+enc(row.version));if(generation!==request.current)return;setCurrent(fork?undefined:value);const definition=metricDefinition(value);setForm({...definition,...(fork?{version:nextPatch(definition.version)}:{})});const candidate=snapshots.find(s=>s.packageId===definition.packageId&&(s.version||s.packageVersion)===definition.packageVersion);if(candidate){setSnapshotId(candidate.id);const detail=await api<Data>('/analytics/catalog?snapshotId='+enc(candidate.id));if(generation===request.current)setLocalCatalog(detail);}else setLocalCatalog(undefined);}
 async function save(){
  if(!form?.id?.trim()||!form.name?.trim()||!form.objectType||!form.packageId||!form.packageVersion)throw new Error('请填写指标编号、名称，并选择数据版本和业务对象。');
  const definition:Data={...form,id:form.id.trim(),name:form.name.trim()};if(definition.aggregation==='count'&&!definition.field)delete definition.field;
  const value=current?await api<Data>('/analytics/metrics/'+enc(current.id)+'/versions/'+enc(current.version),{expectedRevision:current.revision,definition},'PUT'):await api<Data>('/analytics/metrics',definition);
  setCurrent(value);setForm(metricDefinition(value));setDirty(false);await load();message.success('指标草稿已保存。');
 }
 async function publish(row:Data){await api('/analytics/metrics/'+enc(row.id)+'/versions/'+enc(row.version)+'/publish',{expectedRevision:row.revision});await load();await onPublished();message.success('指标口径已发布。');}
 const pageRefreshManaged=usePageRefresh(()=>work(load),busy,false,active);
 return <><Card title="统一指标口径" extra={<Space>{!pageRefreshManaged&&<Button icon={<ReloadOutlined aria-hidden="true"/>} onClick={()=>void work(load)} loading={busy}>刷新</Button>}{canBuild&&<Button type="primary" icon={<PlusOutlined aria-hidden="true"/>} onClick={create}>新建指标</Button>}</Space>}>
  <p className="muted">查询按指定版本引用指标。发布后保留原口径，调整计算方式时创建新版本。</p>
  <Table rowKey={metricKey} loading={busy} dataSource={metrics} scroll={{x:800}} columns={[{title:'指标名称',render:(_:unknown,row:Data)=><strong>{def(row).name}</strong>},{title:'版本',dataIndex:'version'},{title:'状态',dataIndex:'status',render:value=><Tag color={value==='PUBLISHED'?'green':'blue'}>{statusLabel(value)}</Tag>},{title:'计算方式',render:(_:unknown,row:Data)=>(operations.find(o=>o.value===def(row).aggregation)?.label||'')+(def(row).field?' · '+def(row).field:'')},{title:'口径来源',render:(_:unknown,row:Data)=>def(row).source||'—'},{title:'操作',render:(_:unknown,row:Data)=><Space><Button onClick={()=>void work(()=>edit(row))}>{canBuild&&row.status==='DRAFT'?'编辑':'查看'}</Button>{canBuild&&row.status==='PUBLISHED'&&<Button onClick={()=>void work(()=>edit(row,true))}>创建新版本</Button>}{canBuild&&row.status==='DRAFT'&&<Button onClick={()=>Modal.confirm({title:'发布此指标口径？',content:'发布后可供授权用户引用，此版本的计算定义将固定保存。',okText:'发布',cancelText:'取消',onOk:()=>work(()=>publish(row))})}>发布</Button>}</Space>}]} locale={{emptyText:shouldShowCollectionEmpty(metrics.length,loadState)?'暂无指标口径。建设人员发布后，即可在查询中统一使用。':null}}/>
 </Card>
 <EditorModal flow={canBuild&&current?.status!=='PUBLISHED'?'metric':undefined} feedback={formError} onOk={()=>work(save)} confirmLoading={busy} okText="保存草稿" title={current?.status==='PUBLISHED'?'查看指标口径':'指标口径'} open={!!form} onCancel={close} width={800} footer={!canBuild||current?.status==='PUBLISHED'?<Button onClick={close}>关闭</Button>:undefined}>
 {form&&<ConfigProvider componentDisabled={!canBuild||current?.status==='PUBLISHED'}><fieldset className="analytics-fieldset"><div className="analytics-form-grid">
  <FieldLabel name="指标编号" required><Input aria-label="指标编号" disabled={!!current} value={form.id} placeholder="例如 order_amount" onChange={e=>changeForm({...form,id:e.target.value})}/></FieldLabel><FieldLabel name="版本" required><Input aria-label="指标版本" disabled={!!current} value={form.version} onChange={e=>changeForm({...form,version:e.target.value})}/></FieldLabel>
  <FieldLabel name="指标名称" required><Input aria-label="指标名称" value={form.name} onChange={e=>changeForm({...form,name:e.target.value})}/></FieldLabel><FieldLabel name="数据版本" required><Select aria-label="指标数据版本" value={snapshotId||undefined} disabled={!!current} onChange={id=>void work(()=>selectSnapshot(id))} options={snapshots.map(s=>({value:s.id,label:(s.packageName||s.packageId)+' · '+(s.version||s.packageVersion)}))}/></FieldLabel>
  <FieldLabel name="业务对象" required><Select aria-label="指标业务对象" value={form.objectType||undefined} options={(localCatalog?.objectTypes||[]).map((t:Data)=>({value:t.id,label:fieldLabel(t.id,t.name)}))} onChange={objectType=>changeForm({...form,objectType,field:undefined,allowedDimensions:[]})}/></FieldLabel><FieldLabel name="计算方式" required><Select aria-label="指标计算方式" value={form.aggregation} options={operations} onChange={aggregation=>changeForm({...form,aggregation,field:undefined})}/></FieldLabel>
  <FieldLabel name="计算字段" required={form.aggregation!=='count'}><Select aria-label="指标计算字段" allowClear showSearch optionFilterProp="label" value={form.field} options={options.filter(f=>form.aggregation==='count'||['number','integer'].includes(fields.find(x=>x.name===f.value)?.type||''))} onChange={field=>changeForm({...form,field})} placeholder={form.aggregation==='count'?'全部记录':'选择数值字段'}/></FieldLabel><FieldLabel name="允许的分组维度"><Select aria-label="指标允许维度" mode="multiple" showSearch optionFilterProp="label" value={form.allowedDimensions||[]} options={options} onChange={allowedDimensions=>changeForm({...form,allowedDimensions})}/></FieldLabel>
 </div><FieldLabel name="业务说明"><Input.TextArea aria-label="指标说明" value={form.description} onChange={e=>changeForm({...form,description:e.target.value})}/></FieldLabel><FieldLabel name="口径来源"><Input.TextArea aria-label="指标口径来源" placeholder="说明采用此计算方式的业务依据" value={form.source} onChange={e=>changeForm({...form,source:e.target.value})}/></FieldLabel></fieldset></ConfigProvider>}
 </EditorModal></>;
}
