import {useEffect,useRef,useState} from 'react';
import {Alert,Button,Collapse,Input,InputNumber,Select,Space,Switch,Table} from 'antd';
import {api,Data,enc} from './api';
import {FieldLabel} from './EditorParts';
import {errorMessage} from './display';
import ReasoningResult from './ReasoningResult';

const questions=[{value:'type',label:'对象是否属于某类'},{value:'objectProperty',label:'对象之间是否存在关系'},{value:'dataProperty',label:'对象属性是否符合事实'},{value:'subClassOf',label:'概念之间是否存在包含关系'},{value:'equivalentClasses',label:'两个概念是否等价'},{value:'satisfiable',label:'一组条件能否同时成立'},{value:'consistency',label:'当前事实是否存在矛盾'},{value:'classify',label:'查看概念层级'}];
export default function ReasoningPanel({pkg,snapshotId}:{pkg:Data;snapshotId:string}){
 const [vocabulary,setVocabulary]=useState<Data>({}),[question,setQuestion]=useState('type'),[subject,setSubject]=useState(''),[predicate,setPredicate]=useState(''),[object,setObject]=useState(''),[complex,setComplex]=useState(false),[expression,setExpression]=useState(''),[literal,setLiteral]=useState(''),[datatype,setDatatype]=useState('integer'),[explain,setExplain]=useState(true),[maximum,setMaximum]=useState(1),[record,setRecord]=useState<Data>(),[pending,setPending]=useState(''),[busy,setBusy]=useState(false),[loading,setLoading]=useState(false),[error,setError]=useState(''),[history,setHistory]=useState<Data[]>([]);
 const generation=useRef(0),submitting=useRef(false);
 useEffect(()=>{const current=++generation.current;setRecord(undefined);setPending('');setError('');setSubject('');setPredicate('');setObject('');setVocabulary({});setHistory([]);setBusy(false);setLoading(false);if(!snapshotId)return;setLoading(true);void Promise.all([api('/semantic/reasoning/vocabulary?snapshotId='+enc(snapshotId)),api('/semantic/reasoning/runs?snapshotId='+enc(snapshotId))]).then(([values,records])=>{if(current===generation.current){setVocabulary(values);setHistory(records);}}).catch(e=>{if(current===generation.current)setError(errorMessage(e));}).finally(()=>{if(current===generation.current)setLoading(false);});return()=>{generation.current++;};},[snapshotId,pkg.id,pkg.version]);
 const list=(name:string)=>(vocabulary[name]||[]).map((item:Data)=>({value:item.iri,label:item.label,search:item.label+' '+item.iri}));
 const select=(name:string,value:string,change:(value:string)=>void,label:string)=><Select aria-label={label} showSearch optionFilterProp="search" value={value||undefined} onChange={change} options={list(name)} loading={loading} style={{width:'100%'}}/>;
 const needsSubject=['type','objectProperty','dataProperty','subClassOf','equivalentClasses'].includes(question),concepts=['type','subClassOf','equivalentClasses','satisfiable'].includes(question);
 async function lookup(id:string){const current=generation.current;setBusy(true);setError('');try{const value=await api('/semantic/reasoning/runs/'+enc(id));if(current===generation.current){setRecord(value);setPending(value.status==='RUNNING'?id:'');}}catch(e){if(current===generation.current)setError(errorMessage(e));}finally{if(current===generation.current)setBusy(false);}}
 async function execute(){
  if(submitting.current||busy)return;
  const current=generation.current;
  setError('');if(!snapshotId)return;
  if(needsSubject&&!subject){setError('请选择要检查的对象或概念。');return;}
  if(['objectProperty','dataProperty'].includes(question)&&!predicate){setError('请选择要检查的关系或属性。');return;}
  if(question==='objectProperty'&&!object){setError('请选择目标对象。');return;}
  if(concepts&&!(complex?expression.trim():object)){setError(complex?'请填写条件表达式。':'请选择要检查的概念。');return;}
  if(question==='dataProperty'&&!literal.trim()){setError('请填写要检查的属性值。');return;}
  submitting.current=true;setBusy(true);setRecord(undefined);
  const clientRequestId=crypto.randomUUID();setPending(clientRequestId);
  const request:Data={clientRequestId,snapshotId,questionType:['satisfiable','classify','consistency'].includes(question)?question:'entails',includeExplanation:explain,maxExplanations:maximum};
  if(request.questionType==='entails')request.kind=question;
  if(needsSubject)request.subject=subject;
  if(['objectProperty','dataProperty'].includes(question))request.predicate=predicate;
  if(question==='objectProperty')request.object=object;
  if(question==='dataProperty')request.literal={value:literal,datatype:'http://www.w3.org/2001/XMLSchema#'+datatype};
  if(concepts){if(complex)request.expressionText=expression.trim();else request[question==='satisfiable'?'classIri':'object']=object;}
  try{const value=await api('/semantic/reasoning',request);if(current===generation.current){setRecord(value);setPending(value.status==='RUNNING'?clientRequestId:'');setHistory(values=>[{runId:value.runId,status:value.status,createdAt:value.createdAt,summary:value.result?.summary},...values.filter(r=>r.runId!==value.runId)]);}}
  catch(e){if(current===generation.current)setError(errorMessage(e)+'。请查询原运行确认结果。');}
  finally{submitting.current=false;if(current===generation.current)setBusy(false);}
 }
 return <section aria-label="本体推理与依据">
  {error&&<Alert type="error" message={error} closable onClose={()=>setError('')} style={{marginBottom:16}}/>}
  {!snapshotId?<Alert type="info" message="先选择一个数据版本，再检查事实和规则。"/>:<div hidden={!!record}>
   <FieldLabel name="检查什么"><Select aria-label="本体检查内容" value={question} onChange={value=>{setQuestion(value);setSubject('');setPredicate('');setObject('');}} options={questions}/></FieldLabel>
   {needsSubject&&<FieldLabel name={['subClassOf','equivalentClasses'].includes(question)?'起始概念':'业务对象'} required>{select(['subClassOf','equivalentClasses'].includes(question)?'classes':'individuals',subject,setSubject,'查询起始对象')}</FieldLabel>}
   {['objectProperty','dataProperty'].includes(question)&&<FieldLabel name={question==='objectProperty'?'业务关系':'业务属性'} required>{select(question==='objectProperty'?'objectProperties':'dataProperties',predicate,setPredicate,'查询业务关系')}</FieldLabel>}
   {question==='objectProperty'&&<FieldLabel name="目标对象" required>{select('individuals',object,setObject,'查询目标对象')}</FieldLabel>}
   {question==='dataProperty'&&<><FieldLabel name="属性值" required><Input aria-label="查询属性值" value={literal} onChange={e=>setLiteral(e.target.value)}/></FieldLabel><FieldLabel name="值的类型"><Select value={datatype} onChange={setDatatype} options={[{value:'string',label:'文字'},{value:'integer',label:'整数'},{value:'decimal',label:'小数'},{value:'boolean',label:'是或否'}]}/></FieldLabel></>}
   {concepts&&(complex?<FieldLabel name="条件表达式" required help="使用当前数据版本中的完整概念与关系编号，支持同时满足、任一满足、否定、存在、全部及数量条件。仅解析本地表达式，不加载外部来源。" example="<urn:业务:客户> and (<urn:业务:持有> some <urn:业务:合同>)"><Input.TextArea aria-label="本体条件表达式" rows={5} value={expression} onChange={e=>setExpression(e.target.value)}/></FieldLabel>:<FieldLabel name="目标概念" required>{select('classes',object,setObject,'查询目标概念')}</FieldLabel>)}
   <Collapse style={{marginTop:20}} items={[{key:'advanced',label:'高级设置',children:<>
    {concepts&&<FieldLabel name="组合条件" help="启用后使用条件表达式，原概念选择会保留。"><Switch checked={complex} onChange={setComplex} aria-label="使用组合条件"/></FieldLabel>}
    <FieldLabel name="生成结论依据" help="解释查询使用固定预算；关闭只计算结论。未知结论不会补造证明。"><Switch checked={explain} onChange={setExplain} aria-label="生成结论依据"/></FieldLabel>
    <FieldLabel name="最多依据组数" help="每组包含足以支持结论的最小公理集合。不能据此判断是否找到了全部解释。"><InputNumber min={1} max={3} precision={0} value={maximum} onChange={value=>setMaximum(value??1)}/></FieldLabel>
    {Array.isArray(vocabulary.truncatedGroups)&&vocabulary.truncatedGroups.length>0&&<Alert type="info" message="概念或对象目录已达到展示上限；可通过接口按名称检索。"/>}
   </>} ]}/>
   <Space wrap style={{marginTop:20}}><Button type="primary" loading={busy} disabled={loading||!!pending} onClick={()=>void execute()}>开始检查</Button>{pending&&<Button loading={busy} onClick={()=>void lookup(pending)}>查询原运行</Button>}</Space>
   {pending&&!record&&<Alert style={{marginTop:16}} type="info" message="运行编号已保留" description={'可继续查询同一次检查：'+pending}/>}
  </div>}
  {record&&<><Button onClick={()=>setRecord(undefined)}>修改检查条件</Button>{record.status==='RUNNING'&&<Button loading={busy} onClick={()=>void lookup(record.runId)}>查询原运行</Button>}<ReasoningResult record={record} onError={setError}/></>}
  {history.length>0&&<Collapse style={{marginTop:24}} items={[{key:'history',label:'本数据版本的检查记录',children:<Table size="small" rowKey="runId" dataSource={history} pagination={{pageSize:5,hideOnSinglePage:true}} columns={[{title:'检查结果',dataIndex:'summary'},{title:'时间',dataIndex:'createdAt'},{title:'查看',render:(_:unknown,row:Data)=><Button type="link" loading={busy} onClick={()=>void lookup(row.runId)}>查看原运行</Button>}]}/>} ]}/>}
 </section>;
}
