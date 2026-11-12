import {useCallback,useEffect,useRef,useState} from 'react';
import {Alert,Button,Drawer,Empty,Input,Space,Spin,Tag,Tooltip} from 'antd';
import {ArrowLeftOutlined,ArrowRightOutlined,CheckCircleOutlined,CommentOutlined,FileTextOutlined,HistoryOutlined,PlusOutlined,ProfileOutlined,RobotOutlined,SendOutlined} from '@ant-design/icons';
import {api,Data,enc,fileDownload} from './api';
import {errorMessage} from './display';
import BusinessForm,{resolveSchemaDefaults,schemaDefaults,validateBusinessInputs} from './BusinessForm';
import {usePageRefresh} from './PageRefresh';
import useDebouncedValue from './useDebouncedValue';
import {appendChatEvents,chatOutcome,chatToolNames,processLabel,ruleCountLabel} from './agentChatModel';
import {reportDocument} from './reportDocument';
import './agent-chat.css';

const base='/business/agent-chat';
type Props={onDirty:(value:boolean)=>void};
export default function AgentChatWorkspace({onDirty}:Props){
 const [agents,setAgents]=useState<Data[]>([]),[query,setQuery]=useState(''),[offset,setOffset]=useState(0),[hasMore,setHasMore]=useState(false),[loading,setLoading]=useState(true),[error,setError]=useState('');
 const [session,setSession]=useState<Data>(),[creating,setCreating]=useState(false),[sending,setSending]=useState(false),[prompt,setPrompt]=useState(''),[inputs,setInputs]=useState<Data>({}),[process,setProcess]=useState<Data>(),[events,setEvents]=useState<Data[]>([]),[runId,setRunId]=useState(''),[processOpen,setProcessOpen]=useState(false),[pollError,setPollError]=useState('');
 const [historyOpen,setHistoryOpen]=useState(false),[history,setHistory]=useState<Data[]>([]),[historyOffset,setHistoryOffset]=useState(0),[historyMore,setHistoryMore]=useState(false),[historyLoading,setHistoryLoading]=useState(false),[report,setReport]=useState<string>(),[reportLoading,setReportLoading]=useState(false);
 const q=useDebouncedValue(query.trim()),catalogTicket=useRef(0),conversationTicket=useRef(0),historyTicket=useRef(0),sendLock=useRef(false),createLock=useRef(false),pollLock=useRef(false),cursor=useRef(0),processRun=useRef(''),drafts=useRef(new Map<string,{prompt:string;inputs:Data}>()),createKeys=useRef(new Map<string,string>()),pending=useRef<{sid:string;body:Data}|undefined>(undefined),selected=useRef<Data|undefined>(undefined),bottom=useRef<HTMLDivElement>(null),messageScroller=useRef<HTMLDivElement>(null),nearBottom=useRef(true);
 selected.current=session;
 const loadAgents=useCallback(async()=>{const ticket=++catalogTicket.current;setLoading(true);try{const r=await api<Data>(base+'/agents?q='+enc(q)+'&offset='+offset);if(ticket===catalogTicket.current){setAgents(r.items);setHasMore(r.hasMore);setError('');}}catch(e){if(ticket===catalogTicket.current)setError(errorMessage(e));}finally{if(ticket===catalogTicket.current)setLoading(false);}},[q,offset]);
 useEffect(()=>{void loadAgents();return()=>{catalogTicket.current++;};},[loadAgents]);
 useEffect(()=>{setOffset(0);},[q]);
 useEffect(()=>{onDirty(!!prompt.trim());return()=>onDirty(false);},[prompt,onDirty]);
 useEffect(()=>()=>{conversationTicket.current++;historyTicket.current++;},[]);
 function saveDraft(){if(selected.current)drafts.current.set(selected.current.id,{prompt,inputs});}
 async function historyLoad(position=historyOffset){const ticket=++historyTicket.current;setHistoryLoading(true);try{const r=await api<Data>(base+'/sessions?offset='+position);if(ticket===historyTicket.current){setHistory(r.items);setHistoryMore(r.hasMore);setHistoryOffset(position);}}catch(e){if(ticket===historyTicket.current)setError(errorMessage(e));}finally{if(ticket===historyTicket.current)setHistoryLoading(false);}}
 async function inspect(sid:string,rid:string,ticket:number){
  if(!rid){if(ticket===conversationTicket.current){setProcess(undefined);setEvents([]);}return;}
  if(processRun.current!==rid){processRun.current=rid;cursor.current=0;setEvents([]);}
  const result=await api<Data>(base+'/sessions/'+enc(sid)+'/process?runId='+enc(rid)+'&after='+cursor.current);
  if(ticket!==conversationTicket.current||processRun.current!==rid)return;
  cursor.current=Number(result.nextCursor||cursor.current);setEvents(old=>appendChatEvents(old,result.events||[]));setProcess(result);
 }
 async function refreshConversation(sid:string,ticket:number,rid=''){
  const current=await api<Data>(base+'/sessions/'+enc(sid));if(ticket!==conversationTicket.current)return;
  setSession(current);selected.current=current;setPollError('');const target=rid||current.lastRunId;setRunId(target||'');await inspect(sid,target,ticket);
 }
 async function openSession(id:string){saveDraft();const ticket=++conversationTicket.current;setSending(false);setError('');setPollError('');setProcess(undefined);setEvents([]);processRun.current='';cursor.current=0;setHistoryOpen(false);
  try{await refreshConversation(id,ticket);if(ticket!==conversationTicket.current)return;const draft=drafts.current.get(id);setPrompt(draft?.prompt||'');setInputs(draft?.inputs||schemaDefaults(selected.current?.inputSchema||{}));nearBottom.current=true;}catch(e){if(ticket===conversationTicket.current)setError(errorMessage(e));}}
 async function launch(agent:Data){
  if(!agent.ready){setError(agent.reason||'此数字员工尚未就绪，请联系管理员。');return;}
  if(createLock.current)return;createLock.current=true;setCreating(true);setError('');saveDraft();
  let key=createKeys.current.get(agent.key);if(!key){key=crypto.randomUUID();createKeys.current.set(agent.key,key);}
  try{const current=await api<Data>(base+'/sessions',{agentKey:agent.key,clientSessionId:key});createKeys.current.delete(agent.key);await openSession(current.id);}catch(e){setError(errorMessage(e));}finally{createLock.current=false;setCreating(false);}
 }
 useEffect(()=>{if(!session?.busy)return;const sid=session.id,ticket=conversationTicket.current;let active=true;
  const tick=async()=>{if(!active||pollLock.current)return;pollLock.current=true;try{await refreshConversation(sid,ticket);}catch(e){if(active&&ticket===conversationTicket.current)setPollError(errorMessage(e));}finally{pollLock.current=false;}};
  const timer=window.setInterval(()=>void tick(),1800);return()=>{active=false;window.clearInterval(timer);};
 },[session?.id,session?.busy]);
 useEffect(()=>{if(nearBottom.current)bottom.current?.scrollIntoView({block:'end',behavior:'auto'});},[session?.messages?.length,session?.busy]);
 async function send(){
  if(!session||!prompt.trim()||sendLock.current||session.busy)return;
  const schema=session.inputSchema||{type:'object',properties:{}},resolved=resolveSchemaDefaults(schema,inputs),issues=validateBusinessInputs(schema,resolved);if(issues.length){setError(issues.join('；'));return;}
  const sid=session.id,ticket=conversationTicket.current;const body={prompt:prompt.trim(),inputs:resolved,expectedRevision:session.revision,clientTurnId:crypto.randomUUID()};
  if(!pending.current||pending.current.sid!==sid||pending.current.body.prompt!==body.prompt)pending.current={sid,body};
  sendLock.current=true;setSending(true);setError('');nearBottom.current=true;
  try{const current=await api<Data>(base+'/sessions/'+enc(sid)+'/turns',pending.current.body);if(ticket!==conversationTicket.current)return;
   pending.current=undefined;setPrompt('');drafts.current.delete(sid);setSession(current);selected.current=current;setRunId(current.lastRunId||'');await inspect(sid,current.lastRunId,ticket);
  }catch(e){if(ticket===conversationTicket.current){setError(errorMessage(e));try{await refreshConversation(sid,ticket);}catch{setPollError('暂时无法确认提交结果，请查询原会话后再继续。');}}}
  finally{sendLock.current=false;if(ticket===conversationTicket.current)setSending(false);}
 }
 async function selectRun(id:string){if(!session)return;const ticket=conversationTicket.current;setRunId(id);try{await inspect(session.id,id,ticket);}catch(e){if(ticket===conversationTicket.current)setPollError(errorMessage(e));}}
 async function openReport(artifactId:string){setReportLoading(true);setReport('');try{setReport(await api<string>('/artifacts/'+enc(artifactId)));}catch(e){setError(errorMessage(e));setReport(undefined);}finally{setReportLoading(false);}}
 usePageRefresh(async()=>{if(session)await refreshConversation(session.id,conversationTicket.current,runId);else await loadAgents();},loading||sending||creating);
 const run=process?.run,decision=run?.decision,modelCalls=process?.models||[],schema=session?.inputSchema||{};
 const analysis=modelCalls.length?`本轮已完成 ${modelCalls.length} 次模型处理。${decision?.state==='NEED_INPUT'?'需要补充本次需求，尚未完成业务核验。':decision?.state==='NEED_DATA'?'现有依据不足，已保留未确认项。':decision?.state==='RECOMMENDED'?'已根据工具返回的核验结果与固定策略整理推荐。':'模型结果与执行依据已分别记录。'}`:'';
 const stepRows=process?.steps||[];
 const processPanel=<section className="agent-process" aria-label="工作过程"><div className="agent-process-heading"><ProfileOutlined aria-hidden="true"/><h2>工作过程</h2>{run&&<Tag color={chatOutcome(run).tone}>{chatOutcome(run).label}</Tag>}</div>
  {!run&&!events.length?<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={session?.busy?'正在等待原运行事件':'发送问题后，在这里查看实际处理过程'}/>:<>
   {analysis&&<div className="agent-analysis"><h3>分析摘要</h3><p>{analysis}</p></div>}
   {pollError&&<Alert type="warning" showIcon message="进度暂未更新" description={pollError} action={<Button size="small" onClick={()=>session&&void refreshConversation(session.id,conversationTicket.current,runId)}>续查</Button>}/>}
   <div className="agent-process-chain"><h3>执行链</h3>{stepRows.length?stepRows.map((step:Data,i:number)=><div className="agent-process-step" key={step.capabilityId+'-'+i}><span className="agent-step-mark"><CheckCircleOutlined aria-hidden="true"/></span><div><strong>{chatToolNames[step.capabilityId]||'执行已授权工具'}</strong><Tag color={step.status==='COMPLETED'?'success':'default'}>{step.status==='COMPLETED'?'已执行':'已记录'}</Tag>{step.checkedFocusCount!==undefined&&<p>{step.checkedFocusCount>0?`实际检查 ${step.checkedFocusCount} 个目标`:'本轮没有适用的检查目标'}</p>}<details><summary>调用记录</summary><dl><dt>工具</dt><dd>{step.capabilityId}</dd><dt>输入摘要</dt><dd>{step.argumentsDigest||'未提供'}</dd></dl></details></div></div>):events.map((event:Data)=><div className="agent-process-step" key={event.seq}><span className="agent-step-mark"/><div><strong>{processLabel(event)}</strong><p>{event.createdAt?new Date(event.createdAt).toLocaleTimeString('zh-CN',{hour12:false}):''}</p>{event.data?.code&&<Tag color="error">{event.data.code}</Tag>}</div></div>)}</div>
   {Object.keys(process?.ruleCounts||{}).length>0&&<div className="agent-rule-results"><h3>规则判断</h3>{Object.entries(process!.ruleCounts).map(([key,value])=><p key={key}><span>{({A31:'本次财务支付适配',D12:'财务支付条件',D17:'理财推荐资格',D27:'贷款推荐资格'} as Data)[key]||key}</span><small>{ruleCountLabel(value as Data)}</small></p>)}</div>}
   {decision&&<div className="agent-conclusion"><h3>核验范围</h3><p>候选 {decision.candidateCount} 项 · 推荐 {decision.confirmedCount} 项 · 未知 {decision.unknownCount} 项</p>{decision.candidateScopeComplete===false&&<p>来源范围尚不完整，结果仅覆盖本次可核验候选。</p>}<p className="agent-scenario-note">本次场景核验不代表银行审批或购买结果。</p></div>}
   {run?.artifactId&&<div className="agent-deliveries"><h3>交付文件</h3><Button icon={<FileTextOutlined aria-hidden="true"/>} onClick={()=>void openReport(run.artifactId)}>查看报告</Button><Button onClick={()=>void fileDownload('/artifacts/'+enc(run.artifactId)+'/evidence',run.id+'-evidence.json').catch(e=>setError(errorMessage(e)))}>下载原证据</Button></div>}
   {run&&<details className="agent-run-identity"><summary>运行与来源</summary><dl><dt>原运行编号</dt><dd>{run.id}</dd><dt>固定版本</dt><dd>{run.version}</dd>{modelCalls.map((m:Data,i:number)=><div key={i}><dt>模型服务响应</dt><dd>{m.providerResponseModel||m.provider} · {m.providerResponseId}</dd></div>)}</dl></details>}
  </>}
 </section>;
 return <div className={'agent-workspace '+(session?'is-conversation':'is-catalog')}>
  {error&&<Alert className="agent-chat-alert" type="error" showIcon message="操作未完成" description={error} closable onClose={()=>setError('')}/>}
  {!session?<><div className="agent-catalog-toolbar"><Input.Search aria-label="查找数字员工" placeholder="查找数字员工" value={query} allowClear onChange={e=>setQuery(e.target.value)}/><Button icon={<HistoryOutlined aria-hidden="true"/>} onClick={()=>{setHistoryOpen(true);void historyLoad(0);}}>对话记录</Button></div>
   <div className="agent-card-grid" aria-busy={loading}>{loading&&!agents.length?<Spin/>:!agents.length?<Empty description={error?'暂时无法读取数字员工':'当前没有可使用的数字员工，请联系管理员发布并授权。'}/>:agents.map(agent=><article className="agent-launch-card" key={agent.key}><div className="agent-card-heading"><span className="agent-avatar"><RobotOutlined aria-hidden="true"/></span><div><span className="agent-category">{agent.category}</span><h2>{agent.name}</h2></div><Tag color={agent.ready?'success':'warning'}>{agent.ready?'可使用':'需配置'}</Tag></div><p className="agent-card-description">{agent.description||'处理已授权的业务任务，保留本次结果与执行依据。'}</p><div className="agent-skill-tags">{agent.skills.map((s:string)=><Tag key={s}>{s}</Tag>)}</div><div className="agent-card-footer"><span>版本 {agent.version}</span><Button type="primary" icon={<CommentOutlined aria-hidden="true"/>} loading={creating} onClick={()=>void launch(agent)}>{agent.ready?'开始对话':'查看条件'}</Button></div></article>)}</div>
   {(offset>0||hasMore)&&<div className="agent-page-controls"><Button disabled={!offset||loading} onClick={()=>setOffset(v=>Math.max(0,v-12))}>上一页</Button><span>第 {offset/12+1} 页</span><Button disabled={!hasMore||loading} onClick={()=>setOffset(v=>v+12)}>下一页</Button></div>}
  </>:<><div className="agent-conversation-toolbar"><Button type="text" aria-label="返回数字员工" icon={<ArrowLeftOutlined aria-hidden="true"/>} onClick={()=>{saveDraft();conversationTicket.current++;setSession(undefined);onDirty(false);}}>数字员工</Button><div className="agent-current"><span className="agent-avatar"><RobotOutlined aria-hidden="true"/></span><div><h2>{session.name}</h2><small>版本 {session.version}</small></div></div><Space><Tooltip title="查看对话记录"><Button aria-label="对话记录" icon={<HistoryOutlined aria-hidden="true"/>} onClick={()=>{setHistoryOpen(true);void historyLoad(0);}}/></Tooltip><Button icon={<PlusOutlined aria-hidden="true"/>} loading={creating} onClick={()=>void launch({...session,key:session.agentKey,ready:true})}>新对话</Button><Button className="agent-mobile-process-button" icon={<ProfileOutlined aria-hidden="true"/>} onClick={()=>setProcessOpen(true)}>工作过程</Button></Space></div>
   <div className="agent-conversation-layout"><section className="agent-chat-pane" aria-label="数字员工对话"><div className="agent-message-scroll" ref={messageScroller} onScroll={()=>{const el=messageScroller.current;if(el)nearBottom.current=el.scrollHeight-el.scrollTop-el.clientHeight<100;}}><div role="log" aria-label="对话消息" aria-live="polite">{session.olderMessagesAvailable&&<p className="muted">当前展示最近100轮对话，原任务与证据继续保留。</p>}{session.messages.length===0?<div className="agent-chat-welcome"><span className="agent-welcome-icon"><CommentOutlined aria-hidden="true"/></span><h3>有什么需要我协助？</h3><p>描述本次要处理的事项。</p></div>:session.messages.map((message:Data)=><article key={message.id} className={'agent-message '+message.role}><div className="agent-message-meta"><strong>{message.role==='user'?'我':session.name}</strong>{message.role==='assistant'&&<Tag color={chatOutcome(message).tone}>{chatOutcome(message).label}</Tag>}</div>{message.decision?.recommendations?.length>0&&<ol className="agent-recommendation-list">{message.decision.recommendations.map((item:Data)=><li key={item.product_id}><div><strong>{item.name}</strong><small>{item.product_share_id||item.product_id}</small></div><span>评分 {item.score}</span></li>)}</ol>}{message.content?message.decision?.recommendations?.length>0?<details className="agent-original-answer"><summary>查看回答与适用说明</summary><div className="agent-message-content">{message.content}</div></details>:<div className="agent-message-content">{message.content}</div>:message.errorCode?<Alert type="error" message="本轮未完成" description="请查看工作过程中的失败记录，勿重复提交。"/>:<p className="agent-message-wait"><Spin size="small"/>正在处理本轮请求…</p>}{message.decision?.missingQuestions?.length>0&&<details className="agent-message-questions"><summary>需要补充的依据</summary><ul>{message.decision.missingQuestions.map((s:string)=><li key={s}>{s}</li>)}</ul></details>}{message.runId&&message.role==='assistant'&&<Button type="link" size="small" onClick={()=>void selectRun(message.runId)}>查看本轮过程<ArrowRightOutlined aria-hidden="true"/></Button>}</article>)}</div><div ref={bottom}/></div>
    {session.submissionUnknown&&<Alert type="warning" showIcon message="提交结果待确认" description="保留当前会话并续查原运行，暂不重复发送。" action={<Button onClick={()=>void refreshConversation(session.id,conversationTicket.current)}>查询原会话</Button>}/>}
    <div className="agent-composer">{Object.keys(schema.properties||{}).length>0&&<details className="agent-business-fields"><summary>本次业务资料</summary><BusinessForm schema={schema} value={inputs} onChange={setInputs} disabled={sending||session.busy}/></details>}<Input.TextArea aria-label="发送给数字员工的问题" placeholder="输入本次问题" value={prompt} maxLength={16000} autoSize={{minRows:2,maxRows:6}} disabled={sending||session.busy} onChange={e=>{setPrompt(e.target.value);pending.current=undefined;}} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();void send();}}}/><div className="agent-composer-actions"><span>Enter 发送 · Shift + Enter 换行</span><Button type="primary" icon={<SendOutlined aria-hidden="true"/>} disabled={!prompt.trim()||session.busy} loading={sending} onClick={()=>void send()}>{session.busy?'处理中':'发送'}</Button></div></div>
   </section><aside className="agent-process-sidebar">{processPanel}</aside></div>
  </>}
  <Drawer className="agent-history-drawer" title="对话记录" width={420} open={historyOpen} onClose={()=>setHistoryOpen(false)}><Spin spinning={historyLoading}><div className="agent-history-list">{history.length?history.map(row=><button key={row.id} className={session?.id===row.id?'is-current':''} onClick={()=>void openSession(row.id)}><strong>{row.title}</strong><span>{row.name}</span><small>{new Date(row.updatedAt).toLocaleString('zh-CN',{hour12:false})}</small></button>):<Empty description="暂无对话记录"/>}</div><div className="agent-page-controls"><Button disabled={!historyOffset||historyLoading} onClick={()=>void historyLoad(Math.max(0,historyOffset-12))}>上一页</Button><span>第 {historyOffset/12+1} 页</span><Button disabled={!historyMore||historyLoading} onClick={()=>void historyLoad(historyOffset+12)}>下一页</Button></div></Spin></Drawer>
  <Drawer title="工作过程" width={440} open={processOpen} onClose={()=>setProcessOpen(false)}>{processPanel}</Drawer>
  <Drawer title="本轮报告" width="min(1040px,100vw)" open={report!==undefined} onClose={()=>setReport(undefined)}><Spin spinning={reportLoading}>{report&&<iframe title="数字员工报告" sandbox="" className="agent-report-frame" srcDoc={reportDocument(report)}/>}</Spin></Drawer>
 </div>;
}
