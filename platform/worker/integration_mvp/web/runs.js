/* Runtime evidence views. All counts and parent/child edges come from stored records. */
var mvpRunsView = {query:'', status:'', list:[], request:0, timer:null, detailRequest:0, lastRun:null,filters:{},traceFilter:{stage:'',mode:''}};

function mvpRunText(value, limit=120) {
  const text=value===null||value===undefined?'':String(value);
  return text.length>limit?text.slice(0,limit)+'…':text;
}
function mvpRunShort(value) {
  const text=String(value||'');
  return text.length>18?text.slice(0,10)+'…'+text.slice(-5):text||'—';
}
function mvpRunState(value) {
  const labels={CREATED:'待执行',RUNNING:'执行中',STARTED:'已开始',SUCCEEDED:'已完成',PARTIAL:'部分完成',
    CANCELED:'已取消',FAILED:'失败',UNKNOWN:'结果未确认',COMPLETE:'完整',INCOMPLETE:'存在缺口',TIMED_OUT:'超时',
    REJECTED:'已拒绝',SKIPPED:'未执行',GENERATED:'已生成',NOT_GENERATED:'未生成',RECEIVED:'已取得',
    DELIVERED:'已交付',DELIVERY_FAILED:'交付失败',PASS:'通过',REJECT:'不通过',REVIEW:'需复核',UNDETERMINED:'无法判定',
    NOT_TRIGGERED:'未触发',EVIDENCE_PLAYBACK_ONLY:'只查看历史过程',COMPUTED:'已计算',MISSING_FACTS:'缺少业务资料',
    UNSUPPORTED:'暂不支持',DESIGNED:'尚不能执行',provider_return:'服务实际返回',provider_not_provided:'服务未提供',
    provider_visible:'服务提供了可见摘要',not_available:'无法查看',not_provided:'未提供',captured_evidence:'沿用原记录',
    none:'未关联规则',script:'由本地程序处理',rules:'按规则计算'};
  return labels[value]||value||'未提供';
}
function mvpRunPill(value) {
  const tone=['SUCCEEDED','COMPLETE','PASS','RECEIVED','DELIVERED'].includes(value)?'good':
    ['FAILED','REJECTED','TIMED_OUT','DELIVERY_FAILED'].includes(value)?'bad':
    ['CREATED','RUNNING','STARTED','PARTIAL','UNKNOWN','INCOMPLETE','REVIEW'].includes(value)?'wait':'';
  return `<span class="badge ${tone}">${esc(mvpRunState(value))}</span>`;
}
function mvpRunTitle(run) {
  const request=run.request||{};
  if(request.question) return String(request.question);
  const names={connection:'业务地址检查',model:'模型测试',tool:'接口工具测试',skill:'业务技能测试',ontology:'业务规则测试',agent:'智能体执行'};
  return (names[request.debugKind]||'智能体运行')+(request.debugAsset?.id?' · '+request.debugAsset.id:'');
}
function mvpRunMode(run) {
  return {live:'实时执行',debug:'单项能力测试',isolated:'用原数据重放',TEST_ONLY:'虚构数据测试（TEST_ONLY）',test:'虚构数据测试（TEST_ONLY）'}[run.mode]||run.mode||'未提供';
}
function mvpRunCopy(value, label='复制编号') {
  return `<button type="button" class="icon-btn copy-id" data-copy="${esc(value||'')}" aria-label="${esc(label)}" title="${esc(label)}">${icons('copy')}</button>`;
}
function mvpRunIds(label, value) {
  return `<dt>${esc(label)}</dt><dd><span class="id-inline" title="${esc(value||'')}">${esc(value||'—')}</span>${value?mvpRunCopy(value,'复制'+label):''}</dd>`;
}
function mvpRunBindCopy(root=document) {
  root.querySelectorAll('[data-copy]').forEach(button=>button.onclick=async()=>{
    try {
      if(!navigator.clipboard?.writeText) throw Error('clipboard unavailable');
      await navigator.clipboard.writeText(button.dataset.copy);
      button.innerHTML=icons('check');
      button.setAttribute('aria-label','已复制');
      setTimeout(()=>{if(button.isConnected){button.innerHTML=icons('copy');button.setAttribute('aria-label',button.title)}},1400);
    } catch(error) {
      toast('未能复制，请在编号详情中选择完整编号。');
    }
  });
}
function mvpRunJson(value) { return `<pre class="code">${pretty(value===undefined?null:value)}</pre>`; }
function mvpRunDuration(value) {
  if(typeof value!=='number'||!Number.isFinite(value)) return '—';
  return value<1000?Math.round(value).toLocaleString()+' 毫秒':(value/1000).toLocaleString(undefined,{maximumFractionDigits:2})+' 秒';
}

function runRows(runs) {
  return (runs||[]).map(run=>{
    const title=mvpRunTitle(run);
    const displayTitle=standaloneWorkbench?experienceTaskLabel(run):title;
    const reference=run.clientRequestId||run.externalCorrelation?.clientRequestId||run.request?.clientRequestId;
    const mode=mvpRunMode(run);
    return `<tr>
      <td class="run-request"><button type="button" class="linkbtn run-title" data-run="${esc(run.runId)}" title="${esc(title)}">${esc(mvpRunText(displayTitle,96))}</button>
        <div class="muted">${esc(reference?'业务请求 '+reference:mode)}${reference?' · '+esc(mode):''}</div></td>
      <td><div class="id-row"><button type="button" class="linkbtn id-inline" data-run="${esc(run.runId)}" title="${esc(run.runId)}">${esc(mvpRunShort(run.runId))}</button>${mvpRunCopy(run.runId,'复制运行编号')}</div>
        <div class="muted" title="${esc(run.taskId||'')}">任务 ${esc(mvpRunShort(run.taskId))}</div></td>
      <td>${mvpRunPill(run.status)}</td>
      <td><span class="muted">${esc(mvpRunState(run.traceCompleteness))}</span></td>
      <td class="num"><time datetime="${esc(run.createdAt||run.startedAt||'')}" title="${esc(run.createdAt||run.startedAt||'')}">${esc(timeLabel(run.createdAt||run.startedAt))}</time></td>
    </tr>`;
  }).join('');
}

function bindRunButtons() {
  document.querySelectorAll('[data-run]').forEach(button=>button.onclick=()=>{
    clearTimeout(poll);
    clearTimeout(mvpRunsView.timer);
    current='runs'; selectedRun=button.dataset.run; selectedTab='events'; eventSelected=0;
    mvpRunsView.detailRequest++;
    reload();
  });
  mvpRunBindCopy();
}

function renderRuns() {
  clearTimeout(poll);
  clearTimeout(mvpRunsView.timer);
  mvpRunsView.detailRequest++;
  mvpRunsView.list=Array.isArray(overview.runs)?overview.runs:[];
  const statuses=[['','全部状态'],['RUNNING','执行中'],['CREATED','待执行'],['SUCCEEDED','已完成'],['PARTIAL','部分完成'],['FAILED','失败'],['UNKNOWN','结果未确认'],['CANCELED','已取消']];
  $('#content').innerHTML=`<section class="panel runs-panel" aria-label="运行记录">
    <div class="section-head"><div><h2>运行记录</h2><p id="run-count" class="muted" role="status"></p></div>
      <button type="button" id="runs-refresh">${icons('refresh')}刷新</button></div>
    <div class="filter-row">
      <label class="search-control"><span class="sr-only">查找运行</span>${icons('search')}<input id="search" type="search" value="${esc(mvpRunsView.query)}" placeholder="要做的事、业务请求号或执行编号" autocomplete="off"></label>
      <label class="filter-control"><span class="sr-only">执行状态</span><select id="run-status" aria-label="执行状态">${statuses.map(([value,label])=>`<option value="${value}" ${mvpRunsView.status===value?'selected':''}>${label}</option>`).join('')}</select></label>
      <button type="button" id="runs-clear" ${mvpRunsView.query||mvpRunsView.status?'':'hidden'}>清除筛选</button>
    </div>
    <div class="run-options">${mvpRunAdvancedFilters()}<details class="advanced-details"><summary>保留与导出</summary><button type="button" id="retention-settings">修改设置</button></details></div>
    <div id="runs-error" class="muted" role="status" hidden></div>
    <div class="table-wrap"><table class="data-table runs-table"><thead><tr><th scope="col">本次要做的事</th><th scope="col">执行编号</th><th scope="col">处理结果</th><th scope="col">过程记录</th><th scope="col" class="num">创建时间</th></tr></thead><tbody id="rows"></tbody></table></div>
    <div id="runs-empty" class="empty" hidden></div>
  </section>`;
  const search=$('#search'),status=$('#run-status'),rows=$('#rows'),counter=$('#run-count'),empty=$('#runs-empty');
  const paint=(values,serverFiltered=false)=>{
    if(current!=='runs'||selectedRun||!rows.isConnected) return;
    const query=mvpRunsView.query.trim().toLocaleLowerCase();
    const filtered=values.filter(run=>(!mvpRunsView.attentionOnly||['FAILED','PARTIAL','UNKNOWN'].includes(run.status))&&(!mvpRunsView.status||run.status===mvpRunsView.status)&&
      (!query||serverFiltered||JSON.stringify(run).toLocaleLowerCase().includes(query)));
    rows.innerHTML=runRows(filtered);
    counter.textContent=`${filtered.length.toLocaleString()} 次运行${mvpRunsView.attentionOnly?' · 需要查看':query||mvpRunsView.status?' · 当前筛选':''}`;
    empty.hidden=filtered.length>0;
    empty.textContent=(query||mvpRunsView.status)?'没有符合条件的运行。试试其他关键词或清除筛选。':'尚无执行记录。先配置智能体，再从“新建运行”开始。';
    $('#runs-clear').hidden=!(query||mvpRunsView.status||mvpRunsView.attentionOnly);
    bindRunButtons();
  };
  const update=async()=>{
    const request=++mvpRunsView.request;
    const query=new URLSearchParams();
    if(mvpRunsView.query.trim()) query.set('q',mvpRunsView.query.trim());
    if(mvpRunsView.status) query.set('status',mvpRunsView.status);
    Object.entries(mvpRunsView.filters).forEach(([key,value])=>{if(value)query.set(key,String(value));});
    try {
      const values=await api('/api/admin/runs'+(query.size?'?'+query.toString():''));
      if(request!==mvpRunsView.request||!rows.isConnected||current!=='runs'||selectedRun) return;
      mvpRunsView.list=Array.isArray(values)?values:[];
      $('#runs-error').hidden=true;
      paint(mvpRunsView.list,true);
    } catch(error) {
      if(request!==mvpRunsView.request||!rows.isConnected) return;
      $('#runs-error').hidden=false;
      $('#runs-error').textContent='刷新未完成，已保留当前记录。请稍后重试。';
    }
  };
  search.oninput=()=>{
    mvpRunsView.query=search.value;
    paint(mvpRunsView.list);
    clearTimeout(mvpRunsView.timer);
    mvpRunsView.timer=setTimeout(update,250);
  };
  status.onchange=()=>{mvpRunsView.attentionOnly=false;mvpRunsView.status=status.value;paint(mvpRunsView.list);update()};
  $('#runs-clear').onclick=()=>{mvpRunsView.query='';mvpRunsView.status='';mvpRunsView.attentionOnly=false;mvpRunsView.filters={};document.querySelectorAll('[data-run-filter]').forEach(input=>{input.type==='checkbox'?input.checked=false:input.value='';});search.value='';status.value='';update()};
  $('#runs-refresh').onclick=update;
  $('#retention-settings').onclick=mvpRetentionDialog;
  document.querySelectorAll('[data-run-filter]').forEach(input=>input.onchange=()=>{mvpRunsView.filters[input.dataset.runFilter]=input.type==='checkbox'?input.checked:input.value.trim();update();});
  paint(mvpRunsView.list);
  if(mvpRunsView.query||mvpRunsView.status||Object.values(mvpRunsView.filters).some(Boolean)) update();
}

function mvpRunNodes(events) {
  const byId=new Map(),ordered=[...(events||[])].sort((left,right)=>(left.seq||0)-(right.seq||0));
  const terminals=new Set(['SUCCEEDED','FAILED','PARTIAL','TIMED_OUT','REJECTED','INCOMPLETE','SKIPPED']);
  ordered.forEach(event=>{
    if(!event.spanId) return;
    if(!byId.has(event.spanId)) byId.set(event.spanId,{id:event.spanId,parentId:event.parentSpanId||event.data?.parentSpanId||null,
      stage:event.stage||'未提供',seq:event.seq||0,events:[],children:[],start:null,end:null});
    const node=byId.get(event.spanId);
    node.events.push(event);
    if(event.eventType==='STARTED'&&event.data?.input!==undefined) {
      node.start=event;node.parentId=event.parentSpanId||event.data?.parentSpanId||null;node.stage=event.stage||node.stage;
    }
    if(terminals.has(event.eventType)&&event.data?.spanId===event.spanId) node.end=event;
  });
  ordered.forEach(event=>{if(!event.spanId&&event.parentSpanId&&byId.has(event.parentSpanId))byId.get(event.parentSpanId).events.push(event)});
  const nodes=[...byId.values()].sort((left,right)=>left.seq-right.seq);
  nodes.forEach(node=>{
    node.input=node.start?.data?.input;
    node.output=node.end?.data?.output;
    node.error=node.end?.data?.error;
    node.status=node.end?.data?.status||node.end?.eventType||node.start?.data?.status||'未提供';
    node.duration=node.end?.data?.durationMs;
    node.events.sort((left,right)=>(left.seq||0)-(right.seq||0));
    if(node.parentId&&byId.has(node.parentId)&&node.parentId!==node.id) byId.get(node.parentId).children.push(node);
  });
  const roots=nodes.filter(node=>!node.parentId||!byId.has(node.parentId)||node.parentId===node.id);
  const visited=new Set();
  const visit=(node,ancestors=new Set())=>{
    if(ancestors.has(node.id)) return;
    visited.add(node.id);
    const next=new Set(ancestors);next.add(node.id);
    node.children.forEach(child=>visit(child,next));
  };
  roots.forEach(node=>visit(node));
  nodes.forEach(node=>{if(!visited.has(node.id)){node.relationGap=true;roots.push(node);visit(node)}});
  return {nodes,roots,byId};
}
function mvpRunNodeLabel(node) {
  const input=node.input||{};
  const names={run:'整项任务执行',debug:'单项能力测试',model:'模型处理',tool:'使用工具',skill:'执行业务技能',http:'读取业务数据',ontology:'检查业务规则',
    'connection-check':'检查服务地址','ontology-rule':'检查单条规则','script':'运行程序','report-validation':'检查报告文件','field-mapping':'整理业务字段',
    'input-verification':'核对输入资料','rule-evaluation':'业务规则判断','report-rendering':'生成报告','request-binding':'核对请求编号'};
  if(node.stage==='model'&&input.round!==undefined) return '模型处理 · 第 '+input.round+' 轮';
  if(node.stage==='tool'&&input.name) return '工具 · '+mvpRunText(input.name,40);
  if(node.stage==='ontology-rule'&&input.ruleId) return '规则 · '+mvpRunText(input.ruleId,40);
  if(node.stage==='skill'&&input.asset?.id) return '业务技能 · '+mvpRunText(input.asset.id,40);
  if(node.stage==='script'&&input.entry) return '运行程序 · '+String(input.entry).split(/[\\/]/).pop();
  if(node.stage==='http'&&input.url) {
    let path=String(input.url);try{path=new URL(input.url).pathname}catch(error){}
    return '读取数据 · '+(input.method||'HTTP')+' '+mvpRunText(path,58);
  }
  return names[node.stage]||'其他执行步骤';
}
function mvpRunValue(value, limit=180) {
  if(value===null||value===undefined) return '<span class="muted">—</span>';
  if(typeof value==='boolean') return value?'是':'否';
  if(Array.isArray(value)) return `${value.length.toLocaleString()} 项`;
  if(typeof value==='object') return `${Object.keys(value).length.toLocaleString()} 个字段`;
  return esc(mvpRunText(typeof value==='string'?mvpRunState(value):value,limit));
}
function mvpRunValueRows(value) {
  if(value===null||value===undefined) return '<p class="muted">未提供。</p>';
  if(typeof value!=='object') return `<p class="evidence-text">${mvpRunValue(value,360)}</p>`;
  if(!Object.keys(value).length) return '<p class="muted">尚未记录实际内容。</p>';
  const labels={status:'处理状态',round:'模型处理轮次',model:'使用的模型',modelIdentitySource:'模型名称的记录来源',content:'返回内容',answer:'回答',
    entry:'执行的程序',exitCode:'程序结束标记',stdout:'程序输出说明',stderr:'程序错误说明',httpStatus:'业务服务响应状态',method:'请求方式',url:'服务地址',
    ruleId:'规则编号',truth:'是否满足条件',disposition:'建议如何处理',complete:'检查是否完成',reasoningStatus:'服务提供的解释或摘要',usageStatus:'本次用量是否已返回',
    scope:'本次检查范围',executionMode:'执行方式',onlineOntologyRuntimeExecuted:'是否实际使用在线规则服务',newHttpCall:'是否重新请求业务服务',newModelCall:'是否重新请求模型',
    rawArguments:'模型提出的工具参数',arguments:'本步骤使用的参数',asset:'本步骤使用的能力',callId:'工具请求编号',callerType:'由谁发起',
    name:'工具名称',technicalResult:'执行过程的结果',businessConclusion:'业务判断',traceCompleteness:'过程记录是否齐全',message:'模型实际返回',
    finishReason:'本轮结束情况',actualModel:'服务实际返回的模型名称',providerResponseId:'模型服务回执编号',usage:'本轮使用量',
    visibleReasoning:'可查看的解释或摘要',internalReasoning:'模型内部推理的可见情况',credentialRef:'使用的通行密钥版本',
    implementationDigest:'执行版本的校验值',facts:'本次业务事实',input:'收到的资料',output:'产生的结果',artifacts:'生成的文件',
    identityValidation:'业务归属核验',responseDigest:'业务数据的校验值',inputSnapshotStatus:'输入资料的留存情况',
    parameters:'本次调用设置',limits:'执行限制',mode:'执行方式',request:'本次请求',config:'本次配置',connections:'服务连接',
    ontologyMode:'是否使用业务规则',ontologyBinding:'关联的规则版本',rules:'各条规则的结果',support:'规则支持情况',spanId:'步骤编号',
    newExecution:'是否本次重新执行',capturedResult:'沿用的历史结果',executionQualification:'本次执行范围',replayOf:'原执行编号',
    debugAsset:'测试配置',debugKind:'能力类型',inputs:'本次输入',question:'本次请求',externalHttpExecuted:'是否访问外部服务',
    limitedDiagnostic:'是否有限诊断',ontologyEvidence:'规则依据',ontologyExecution:'规则执行方式',replayScope:'重放范围',
    completion:'完成要求',executedCapabilities:'实际执行的能力',finalModelTextRecomputed:'是否重新生成模型回答',
    modelOutputSource:'模型输出来源',reportFiles:'报告清单',rounds:'模型轮数',toolCalls:'工具调用次数',
    dependencies:'声明的依赖',distributions:'解释器中已安装的包',resourceUsage:'本次用量',functionId:'函数编号'};
  const ignored=new Set(['package','binding','actualRequest','replayAssembledRequest','files','sourceType']);
  const entries=Object.entries(value).filter(([key])=>!ignored.has(key));
  if(!entries.length) return '<p class="muted">完整内容保留在下方证据详情。</p>';
  return `<dl class="key-values">${entries.slice(0,8).map(([key,item])=>`<dt>${esc(labels[key]||key)}</dt><dd>${mvpRunValue(item)}</dd>`).join('')}</dl>`;
}
function mvpRunNodeDetail(node,run) {
  const error=node.error;
  const message=error?.message||error?.reason||(typeof error==='string'?error:'');
  const input=node.input;
  const output=node.output;
  const visibleOutput=output?.message?.content;
  const outputPreview=typeof visibleOutput==='string'&&visibleOutput?`<p class="evidence-text">${esc(mvpRunText(visibleOutput,360))}</p>`:'';
  const modelRequest=input?.actualRequest||input?.replayAssembledRequest;
  const messages=modelRequest?.messages;
  const roles={system:'平台指令',developer:'平台指令',user:'用户请求',assistant:'模型回答',tool:'工具返回的结果'};
  const messagePreview=Array.isArray(messages)?`<div class="message-preview">${messages.slice(0,3).map(message=>`<div><span class="muted">${esc(roles[message.role]||'其他消息')}</span><p>${esc(mvpRunText(typeof message.content==='string'?message.content:JSON.stringify(message.content),180))}</p></div>`).join('')}${messages.length>3?`<p class="muted">另有 ${(messages.length-3).toLocaleString()} 条消息，完整顺序见下方原始资料。</p>`:''}</div>`:mvpRunValueRows(input);
  return `<div class="section-head"><div><h3>${esc(mvpRunNodeLabel(node))}</h3><p class="muted">${esc(mvpRunNodeLabel({stage:node.stage,input:{}}))} · 用时 ${esc(mvpRunDuration(node.duration))}</p></div>${mvpRunPill(node.status)}</div>
    ${!node.start?'<p class="muted">未取得该节点的开始记录。</p>':''}
    ${!node.end&&['CREATED','RUNNING'].includes(run.status)?'<p class="muted">本节点尚未记录结束。</p>':''}
    ${!node.end&&!['CREATED','RUNNING'].includes(run.status)?'<p class="muted">该节点缺少结束记录，请结合原始事件检查。</p>':''}
    ${message?`<section class="failure-summary"><h4>这一步遇到的问题</h4><p>${esc(mvpRunText(message,360))}</p></section>`:''}
    <section class="evidence-section"><h4>${input?.replayAssembledRequest?'再次执行所用的资料':'收到的资料（输入）'}</h4>${messagePreview}</section>
    <section class="evidence-section"><h4>产生的结果（输出）</h4>${outputPreview}${mvpRunValueRows(output)}</section>
    <details class="advanced-details"><summary>查看完整资料与原始过程记录（${node.events.length.toLocaleString()} 条）</summary>
      <dl class="key-values">${mvpRunIds('步骤编号',node.id)}${mvpRunIds('上一级步骤',node.parentId)}</dl>
      <h4>收到的资料</h4>${mvpRunJson(input)}<h4>产生的结果</h4>${mvpRunJson(output)}
      ${error?'<h4>错误原文</h4>'+mvpRunJson(error):''}<h4>按发生顺序保存的记录</h4>${mvpRunJson(node.events)}
    </details>`;
}
function mvpRunBusiness(run) {
  const conclusion=run.businessConclusion;
  const result=run.result?.businessConclusion;
  if(conclusion?.confirmed===false) return {label:'未确认',note:conclusion.sourceType==='model_statement'?'模型给出了回答，但还没有确认业务是否通过。':conclusion.note||'尚无业务确认记录。'};
  const value=typeof result==='string'?result:typeof conclusion==='string'?conclusion:conclusion?.outcome||conclusion?.conclusion||conclusion?.status;
  return {label:mvpRunState(value)||'未提供',note:value?'按本次实际规则或业务记录显示。':'尚无可显示的业务结论。'};
}
function mvpRunBindingRows(binding) {
  const rows=[];
  if(binding?.agent) rows.push(['智能体',binding.agent]);
  if(binding?.model) rows.push(['模型',binding.model]);
  for(const [group,label] of [['skills','业务技能（Skill）'],['tools','接口工具（API）'],['ontologies','业务规则（本体）'],['connections','业务服务连接']]) {
    Object.values(binding?.[group]||{}).forEach(asset=>rows.push([label,asset]));
  }
  return rows.map(([kind,asset])=>`<tr><td>${kind}</td><td>${esc(asset.config?.displayName||asset.config?.name||asset.id||'—')}<div class="muted">${esc(asset.id||'')}</div></td><td class="num">${esc(asset.version??'—')}</td><td>${esc(asset.config?.package?.internalVersion||'—')}</td></tr>`).join('');
}

async function showRun(id) {
  if(!viewSession||current!=='runs') return;
  const authentication=viewSession,authenticationView=viewRequest;
  clearTimeout(poll);
  clearTimeout(mvpRunsView.timer);
  selectedRun=id;
  const request=++mvpRunsView.detailRequest;
  const priorSame=mvpRunsView.lastRun===id;
  const scroll=priorSame?window.scrollY:0;
  const treeScroll=priorSame?($('#tree')?.scrollTop||0):0;
  const activeNode=document.activeElement?.dataset?.node;
  const openDetails=priorSame?[...document.querySelectorAll('#content details[open]')].map(element=>element.dataset.disclosure).filter(Boolean):[];
  const run=await api('/api/admin/runs/'+encodeURIComponent(id));
  if(!viewSession||viewSession!==authentication||viewRequest!==authenticationView||request!==mvpRunsView.detailRequest||current!=='runs'||selectedRun!==id) return;
  mvpRunsView.lastRun=id;
  const events=Array.isArray(run.events)?run.events:[],artifacts=Array.isArray(run.artifacts)?run.artifacts:[];
  const tree=mvpRunNodes(events);
  if(!priorSame)mvpRunsView.traceFilter={stage:'',mode:''};
  const traceFilter=mvpTraceFilter(tree,mvpRunsView.traceFilter);
  const business=mvpRunBusiness(run);
  const addressCheck=run.request?.debugKind==='connection';
  const delivery=run.deliveryStatus||run.artifactDelivery;
  const errorNodes=tree.nodes.filter(node=>['FAILED','TIMED_OUT','REJECTED','INCOMPLETE'].includes(node.status)&&node.error);
  const failedNode=errorNodes.find(node=>!node.children.some(child=>errorNodes.includes(child)))||errorNodes[0];
  const failureMessage=failedNode?.error?.message||run.error?.message;
  if(!['events','request','result','diagnosis','raw'].includes(selectedTab)) selectedTab='events';
  $('#content').innerHTML=`<div class="detail-tools"><button type="button" id="runs-back">${icons('arrow')}返回运行记录</button>
    <div class="inline">${['CREATED','RUNNING'].includes(run.status)?'<button type="button" id="run-cancel">取消本次运行</button>':''}<button type="button" id="run-replay">${addressCheck?'再次检查地址':'用原输入再执行'}</button>${fieldHelp('run-repeat-help','再次执行说明',addressCheck?'再次向本次固定连接地址发送不带凭据的 HEAD 请求，只检查服务是否响应。':'隔离重放使用原资料和已保存的服务响应；实时重跑会重新请求模型和业务服务。两者另存新记录，不覆盖当前结果。')}<button type="button" id="run-export">${icons('file')}导出排查记录</button></div></div>
    <section class="panel run-overview"><div class="section-head"><div><h2 class="run-title">${esc(mvpRunText(mvpRunTitle(run),140))}</h2>
      <p class="muted">${esc(mvpRunMode(run))} · ${esc(timeLabel(run.createdAt||run.startedAt))}${run.durationMs!==null&&run.durationMs!==undefined?' · '+esc(mvpRunDuration(run.durationMs)):''}</p></div>
      <div class="id-row"><span class="id-inline" title="${esc(id)}">${esc(mvpRunShort(id))}</span>${mvpRunCopy(id,'复制运行编号')}</div></div>
      <div class="status-grid" aria-label="本次运行的四项状态">
        <div><span class="muted">处理过程</span><strong>${mvpRunPill(run.technicalResult||run.status)}</strong></div>
        <div><span class="muted">业务判断 ${fieldHelp('run-business-help','业务判断说明',business.note+'处理步骤完成，不等于业务通过。')}</span><strong>${esc(business.label)}</strong></div>
        <div><span class="muted">文件状态</span><strong>${esc(mvpRunState(delivery))}</strong><span class="muted">${artifacts.length.toLocaleString()} 个已登记文件</span></div>
        <div><span class="muted">过程完整性 ${fieldHelp('run-trace-help','过程完整性说明','表示排查所需的步骤记录是否齐全；记录完整不代表业务结论一定正确。')}</span><strong>${esc(mvpRunState(run.traceCompleteness))}</strong><span class="muted">${events.length.toLocaleString()} 条记录</span></div>
      </div>
      ${run.completion&&!run.completion.complete?`<details class="advanced-details"><summary>查看尚未完成的要求</summary>${mvpRunJson(run.completion)}</details>`:''}
      ${run.resourceUsage?`<details class="advanced-details"><summary>查看本次用量</summary>${mvpRunJson(run.resourceUsage)}</details>`:''}
      ${failureMessage?`<div class="failure-summary"><div><strong>${failedNode?'问题出现在：'+esc(mvpRunNodeLabel(failedNode)):'本次执行未完成'}</strong><p>${esc(mvpRunText(failureMessage,240))}</p></div>${failedNode?'<button type="button" id="run-failure-node">查看出问题的步骤</button>':''}</div>`:''}
      ${run.mode==='isolated'?'<p class="muted">本次用原资料和已保存的服务返回结果重新执行，没有再次访问外部服务；重新运行的程序、规则及生成的文件见下方步骤记录。</p>':''}
      <details class="advanced-details" data-disclosure="identifiers"><summary>执行与来源编号</summary><dl class="key-values">${mvpRunIds('本次执行编号',run.runId)}${mvpRunIds('所属任务编号',run.taskId)}${run.replayOf?mvpRunIds('原执行编号',run.replayOf):''}${mvpRunIds('业务请求编号',run.clientRequestId||run.externalCorrelation?.clientRequestId)}</dl></details>
    </section>
    <nav class="tabs" aria-label="运行详情">${[['events','执行步骤'],['request','输入与使用的能力'],['result','结果与文件'],['diagnosis','问题排查'],['raw','原始记录（高级）']].map(([key,label])=>`<button type="button" data-run-tab="${key}" class="${key===selectedTab?'active':''}" aria-current="${key===selectedTab?'page':'false'}">${label}</button>`).join('')}</nav>
    <section id="runpanel" class="panel"></section>`;
  $('#runs-back').onclick=()=>{clearTimeout(poll);selectedRun=null;mvpRunsView.detailRequest++;reload()};
  $('#run-replay').onclick=()=>addressCheck?assetConnectionCheck({kind:'connection',...run.request.debugAsset},$('#run-replay')):replayDialog(id);
  if($('#run-cancel'))$('#run-cancel').onclick=()=>withBusy($('#run-cancel'),'正在取消…',async()=>{await api('/api/admin/runs/'+encodeURIComponent(id)+'/cancel','POST',{});if(viewSession===authentication&&selectedRun===id)await showRun(id);}).catch(()=>toast('取消结果尚未确认，请刷新运行记录。'));
  $('#run-export').onclick=()=>download('/api/admin/runs/'+encodeURIComponent(id)+'/export','evidence-'+id+'.zip');
  document.querySelectorAll('[data-run-tab]').forEach(button=>button.onclick=()=>{selectedTab=button.dataset.runTab;showRun(id).catch(error=>toast(error.message))});
  if($('#run-failure-node')) $('#run-failure-node').onclick=()=>{selectedTab='events';eventSelected=failedNode.id;showRun(id).catch(error=>toast(error.message))};
  const panel=$('#runpanel');
  if(selectedTab==='events') {
    panel.innerHTML=`<div class="section-head"><h3>实际执行的步骤</h3><span class="muted">${tree.nodes.length.toLocaleString()} 个步骤</span></div>
      <div class="filter-row"><label class="filter-control"><span class="sr-only">步骤阶段</span><select id="trace-stage"><option value="">所有阶段</option>${[...new Set(tree.nodes.map(node=>node.stage))].map(stage=>`<option value="${esc(stage)}" ${mvpRunsView.traceFilter.stage===stage?'selected':''}>${esc(stage)}</option>`).join('')}</select></label><label class="filter-control"><span class="sr-only">步骤结果</span><select id="trace-mode">${[['','所有步骤'],['errors','只看异常'],['retries','只看重试'],['incomplete','只看未完成']].map(([value,label])=>`<option value="${value}" ${mvpRunsView.traceFilter.mode===value?'selected':''}>${label}</option>`).join('')}</select></label><span class="muted">匹配 ${traceFilter.count} 个，保留上游关系</span></div>
      <div class="split trace-layout"><div id="tree" class="trace-tree" role="tree" aria-label="执行步骤"></div><div id="eventdetail" class="trace-detail"></div></div>
      <details class="advanced-details" data-disclosure="timeline"><summary>开发人员查看：按发生顺序保存的原始记录（${events.length.toLocaleString()} 条）</summary>${mvpRunJson(events)}</details>`;
    const treeElement=$('#tree'),drawn=new Set();
    const draw=(node,depth)=>{
      if(drawn.has(node.id)||!traceFilter.visible.has(node.id)) return '';
      drawn.add(node.id);
      const children=node.children.filter(child=>!drawn.has(child.id)&&traceFilter.visible.has(child.id));
      return `<li role="none"><button type="button" class="trace-node" role="treeitem" aria-level="${depth+1}" aria-selected="false" ${children.length?'aria-expanded="true"':''} data-node="${esc(node.id)}">
        <span class="node-label">${esc(mvpRunNodeLabel(node))}</span><span class="node-meta">${mvpRunPill(node.status)}<span class="muted num">${esc(mvpRunDuration(node.duration))}</span></span></button>
        ${node.relationGap?'<p class="muted">无法完整确认这一步由谁发起，已按原记录单独列出。</p>':''}
        ${children.length?'<ul class="trace-children" role="group">'+children.map(child=>draw(child,depth+1)).join('')+'</ul>':''}</li>`;
    };
    treeElement.innerHTML=traceFilter.visible.size?'<ul class="trace-roots" role="group">'+tree.roots.map(node=>draw(node,0)).join('')+'</ul>':'<div class="empty">'+(tree.nodes.length?'没有符合筛选的步骤，请调整阶段或结果。':'尚未记录到执行步骤。已保存的原始记录仍可在下方查看。')+'</div>';
    const buttons=[...treeElement.querySelectorAll('[data-node]')];
    $('#trace-stage').onchange=event=>{mvpRunsView.traceFilter.stage=event.target.value;showRun(id).catch(()=>toast('刷新未完成，请重试。'));};
    $('#trace-mode').onchange=event=>{mvpRunsView.traceFilter.mode=event.target.value;showRun(id).catch(()=>toast('刷新未完成，请重试。'));};
    const choose=key=>{
      const node=tree.byId.get(key);
      if(!node) return;
      eventSelected=key;
      buttons.forEach(button=>{const active=button.dataset.node===key;button.classList.toggle('selected',active);button.setAttribute('aria-selected',String(active));button.tabIndex=active?0:-1});
      $('#eventdetail').innerHTML=mvpRunNodeDetail(node,run);
      mvpRunBindCopy($('#eventdetail'));
    };
    buttons.forEach(button=>button.onclick=()=>choose(button.dataset.node));
    treeElement.onkeydown=event=>{
      const index=buttons.indexOf(document.activeElement);
      if(index<0) return;
      let next=index;
      if(event.key==='ArrowDown') next=Math.min(index+1,buttons.length-1);
      else if(event.key==='ArrowUp') next=Math.max(index-1,0);
      else if(event.key==='Home') next=0;
      else if(event.key==='End') next=buttons.length-1;
      else return;
      event.preventDefault();buttons[next].focus();choose(buttons[next].dataset.node);
    };
    const selected=buttons.some(button=>button.dataset.node===String(eventSelected))?String(eventSelected):buttons[0]?.dataset.node;
    if(selected) choose(selected);else $('#eventdetail').innerHTML='<div class="empty">'+(tree.nodes.length?'调整筛选后，选择一步查看输入、结果和异常。':'执行开始后，可在这里查看每一步收到的资料、产生的结果和遇到的问题。')+'</div>';
    treeElement.scrollTop=treeScroll;
    if(activeNode) buttons.find(button=>button.dataset.node===activeNode)?.focus({preventScroll:true});
  }
  if(selectedTab==='request') {
    panel.innerHTML=`<h3>本次要做的事</h3><p class="evidence-text">${esc(run.request?.question||'本次只测试一项能力，实际使用的参数保留如下。')}</p>${run.request?.inputs?mvpRunValueRows(run.request.inputs):''}
      <div class="section-head evidence-section"><h3>本次使用的能力与版本</h3></div>
      <div class="table-wrap"><table class="data-table"><thead><tr><th scope="col">类型</th><th scope="col">能力或服务</th><th scope="col" class="num">平台保存版本</th><th scope="col">导入包自带版本</th></tr></thead><tbody>${mvpRunBindingRows(run.binding)}</tbody></table></div>
      <details class="advanced-details" data-disclosure="binding"><summary>开发人员查看：完整请求与固定绑定</summary><h4>实际请求</h4>${mvpRunJson(run.request)}<h4>本次实际选定的能力、服务及版本</h4>${mvpRunJson(run.binding)}</details>`;
  }
  if(selectedTab==='result') {
    const result=run.result||{};
    const answer=typeof result.answer==='string'?result.answer:typeof result.content==='string'?result.content:'';
    panel.innerHTML=`<h3>执行结果</h3>${answer?`<p class="evidence-text">${esc(mvpRunText(answer,700))}</p>${answer.length>700?'<details class="advanced-details"><summary>完整回答</summary><p class="evidence-text">'+esc(answer)+'</p></details>':''}`:mvpRunValueRows(result)}
      ${result.finalModelTextRecomputed===false?'<p class="muted">本段模型文字沿用原记录，未根据本次重放结果重新生成。</p>':''}
      <div class="section-head evidence-section"><h3>本次保存的报告与附件</h3><span class="muted">${artifacts.length.toLocaleString()} 个文件</span></div>
      ${artifacts.length?`<div class="table-wrap"><table class="data-table"><thead><tr><th scope="col">文件</th><th scope="col">文件用途</th><th scope="col" class="num">大小</th><th scope="col">操作</th></tr></thead><tbody>${artifacts.map(artifact=>{
        const name=artifact.name||artifact.logicalPath?.split('/').pop()||artifact.artifactId;
        const role={PRIMARY:'主要报告',ATTACHMENT:'附件',MANIFEST:'文件清单',SECONDARY:'补充文件',DOCUMENT:'文档'}[artifact.role]||(artifact.role?'其他文件':'—');
        return `<tr><td>${esc(name)}<details class="artifact-digest"><summary>文件校验码（SHA256）</summary><span class="id-inline">${esc(artifact.sha256||'未提供')}</span>${artifact.sha256?mvpRunCopy(artifact.sha256,'复制文件校验码'):''}</details></td><td><span class="muted">${esc(role)}</span></td><td class="num">${esc(typeof formatBytes==='function'?formatBytes(artifact.bytes):artifact.bytes===undefined?'—':artifact.bytes.toLocaleString()+' B')}</td><td><button type="button" data-artifact="${esc(artifact.artifactId)}" data-filename="${esc(name)}">下载原件</button></td></tr>`;
      }).join('')}</tbody></table></div>`:'<div class="empty">本次尚未登记可核验的文件。</div>'}
      <details class="advanced-details" data-disclosure="result"><summary>开发人员查看：完整结果与文件对应关系</summary>${mvpRunJson({technicalResult:run.technicalResult,businessConclusion:run.businessConclusion,result:run.result,artifacts})}</details>${mvpArchiveControls(run)}`;
    mvpBindArchives(run);
    panel.querySelectorAll('[data-artifact]').forEach(button=>button.onclick=()=>download('/api/admin/artifacts/'+encodeURIComponent(button.dataset.artifact),button.dataset.filename||button.dataset.artifact));
  }
  if(selectedTab==='diagnosis') await mvpRenderRunDiagnostics(run,panel,()=>viewSession===authentication&&viewRequest===authenticationView&&request===mvpRunsView.detailRequest&&current==='runs'&&selectedRun===id&&selectedTab==='diagnosis'&&panel===$('#runpanel'));
  if(!viewSession||viewSession!==authentication||viewRequest!==authenticationView||request!==mvpRunsView.detailRequest||current!=='runs'||selectedRun!==id)return;
  if(selectedTab==='raw') panel.innerHTML=`<h3>开发人员使用的原始记录</h3><details class="advanced-details" data-disclosure="raw"><summary>展开完整原始记录</summary>${mvpRunJson(run)}</details>`;
  openDetails.forEach(key=>{const element=[...document.querySelectorAll('#content details[data-disclosure]')].find(detail=>detail.dataset.disclosure===key);if(element)element.open=true});
  mvpRunBindCopy($('#content'));
  if(priorSame) window.scrollTo({top:scroll,behavior:'instant'});
  if(['CREATED','RUNNING'].includes(run.status)&&selectedTab!=='diagnosis') poll=setTimeout(()=>{
    if(current==='runs'&&selectedRun===id) showRun(id).catch(error=>toast(error.message));
  },1500);
}
