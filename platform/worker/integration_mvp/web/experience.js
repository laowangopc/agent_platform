/* Standalone management experience; embedded Studio keeps its existing navigation. */
const standalonePageInfo={
 overview:['工作总览','查看运行动态，管理能力，让每一步执行清晰可见。'],
 runs:['运行与证据','从请求到交付，沿同一次运行追溯模型、工具与原件。'],
 assets:['数字员工与能力','统一管理模型、工作技能、业务规则和工具，以固定版本协同工作。'],
 debug:['调试实验室','从单项能力开始验证，再将可用配置连接到业务。'],
 credentials:['服务凭据','按用途与服务管理凭据，使用固定版本引用。'],
 callers:['业务接入','为业务系统配置指定数字员工与报告下载权限。']
};
const navIcon={overview:'overview',runs:'runs',assets:'assets',debug:'play',credentials:'key',callers:'link'};
function renderStandaloneNav(){
 const groups=[['工作空间',['overview','runs']],['能力管理',['assets','debug']],['系统接入',['credentials','callers']]];
 $('#nav').innerHTML=groups.map(([label,items])=>{
  const available=items.filter(key=>workbenchAdmin||!['credentials','callers'].includes(key));if(!available.length)return '';
  return '<section class="rail-group"><h3>'+label+'</h3>'+available.map(key=>{
   const count=key==='runs'?(overview.runs||[]).length:key==='assets'?latestAssets('agent').length:undefined;
   return '<button type="button" data-wb-action="go" data-page="'+key+'" class="'+(current===key?'active':'')+'" aria-current="'+(current===key?'page':'false')+'">'+icons(navIcon[key])+'<span>'+standalonePageInfo[key][0]+'</span>'+(count===undefined?'':'<small>'+count+'</small>')+'</button>';
  }).join('')+'</section>';
 }).join('');
}
function experienceTaskLabel(run){
 const id=run.request?.agent||run.binding?.agent?.id;
 const labels={'product-research-agent':'需求对话','product-requirements-agent':'需求整理','product-demo-agent':'Web Demo 生成','product-materials-agent':'产研材料生成','siliconflow-image':'图片生成','siliconflow-audio':'录音转写'};
 if(labels[id])return labels[id];
 const agent=latestAssets('agent').find(item=>item.id===id);
 return agent?assetName(agent):mvpRunTitle(run);
}
function renderStandaloneOverview(){
 const runs=overview.runs||[],active=runs.filter(r=>['CREATED','RUNNING'].includes(r.status));
 const completed=runs.filter(r=>r.status==='SUCCEEDED'),attention=runs.filter(r=>['FAILED','PARTIAL','UNKNOWN'].includes(r.status));
 const agents=latestAssets('agent'),available=agents.filter(a=>a.status==='AVAILABLE');
 const metrics=[['已保存运行',runs.length,'当前工作区累计记录','runs'],['执行完成',completed.length,'按实际运行终态统计','completed'],['需要查看',attention.length,'失败、部分完成或待确认','attention'],['可用数字员工',available.length,'已启用配置 · 需分别验证','agents']];
 const summary=attention.length?'有 '+attention.length+' 次运行需要查看，失败与部分完成的记录已保留。':active.length?'有 '+active.length+' 次运行正在执行，可进入记录查看实际进展。':'配置、运行与产物都在这里，随时开始下一次验证。';
 const kinds=[['agent','数字员工','play'],['model','模型服务','code'],['skill','工作技能 工作技能','file'],['ontology','业务规则与规则','assets'],['tool','接口工具','link'],['connection','业务连接','key'],['network','网络策略','link']];
 $('#content').innerHTML='<section class="overview-metrics" aria-label="工作区统计">'+metrics.map(([label,count,note,target])=>'<button type="button" class="overview-metric '+(target==='attention'&&count?'metric-attention':'')+'" data-experience-target="'+target+'"><span>'+label+icons('chevron')+'</span><strong>'+count.toLocaleString()+'</strong><small>'+note+'</small></button>').join('')+'</section>'+
 '<div class="overview-insight"><span class="insight-symbol">'+icons(attention.length?'search':'check')+'</span><p>'+esc(summary)+'</p><button type="button" class="text-button" data-experience-target="'+(attention.length?'attention':'runs')+'">'+(attention.length?'查看待处理记录':'查看运行记录')+icons('arrow')+'</button></div>'+
 '<div class="dashboard-columns"><section class="panel recent-panel"><div class="section-head"><div><h3>最近运行</h3><p class="muted">实际执行与交付，随时回溯</p></div><button class="text-button" type="button" data-wb-action="go" data-page="runs">查看全部'+icons('arrow')+'</button></div>'+
 (runs.length?'<div class="table-wrap"><table class="recent-table"><thead><tr><th>任务与运行编号</th><th>执行状态</th><th>创建时间</th></tr></thead><tbody>'+runs.slice(0,5).map(run=>'<tr><td><button type="button" class="linkbtn" data-run="'+esc(run.runId)+'">'+esc(mvpRunText(experienceTaskLabel(run),42))+'</button><small class="recent-run-id">'+esc(mvpRunShort(run.runId))+'</small></td><td>'+mvpRunPill(run.status)+'</td><td><time datetime="'+esc(run.createdAt||'')+'">'+esc(experienceShortTime(run.createdAt))+'</time></td></tr>').join('')+'</tbody></table></div>':'<div class="empty"><span class="empty-visual">'+icons('runs')+'</span><h3>让第一次执行留下记录</h3><p>配置好数字员工后，即可在这里查看每次运行。</p><button type="button" class="primary" data-experience-target="new-run">新建运行</button></div>')+'</section>'+
 '<section class="launch-panel"><div class="launch-icon">'+icons('play')+'</div><h3>开始一次验证</h3><p>选择已关联的数字员工，<br>从一个明确的任务开始。</p><button type="button" class="primary" data-experience-target="new-run" '+(!workbenchMaintain?'disabled':'')+'>新建运行'+icons('arrow')+'</button><button type="button" class="text-button" data-wb-action="go" data-page="debug">或调试单项能力'+icons('chevron')+'</button><div class="launch-note"><span class="launch-note-dot"></span>'+active.length+' 次正在执行</div></section></div>'+
 '<section class="capability-section"><div class="section-head"><div><h3>能力资源</h3><p class="muted">按类型管理，运行时保留当时的版本</p></div><button type="button" class="text-button" data-wb-action="go" data-page="assets">管理全部配置'+icons('arrow')+'</button></div><div class="capability-band">'+kinds.map(([kind,label,icon])=>'<button type="button" data-wb-action="open-assets" data-kind="'+kind+'"><span class="capability-icon">'+icons(icon)+'</span><span>'+label+'</span><strong>'+latestAssets(kind).length+'<small>项</small></strong></button>').join('')+'</div></section>'+
 '<section class="journey-panel"><div class="journey-heading"><h3>从能力到业务</h3><button type="button" class="text-button" data-wb-action="show-guide">使用指引'+icons('arrow')+'</button></div><div class="journey-steps">'+[
 ['01','配置能力','组合模型、工作技能 与工具','assets'],['02','调试验证','从真实记录核对执行结果','debug'],['03','业务接入','授权指定数字员工与报告','callers']
 ].filter(row=>workbenchAdmin||row[3]!=='callers').map(([n,title,desc,page])=>'<button type="button" data-wb-action="go" data-page="'+page+'"><span class="journey-number">'+n+'</span><span><strong>'+title+'</strong><small>'+desc+'</small></span>'+icons('chevron')+'</button>').join('')+'</div></section>';
 document.querySelectorAll('[data-experience-target]').forEach(button=>button.onclick=()=>experienceNavigate(button.dataset.experienceTarget));
 bindRunButtons();
}
function experienceShortTime(value){if(!value)return '—';try{return new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}).format(new Date(value));}catch{return '—';}}
function experienceNavigate(target){
 if(target==='new-run'){runDialog();return;}
 if(target==='agents'){assetQuery='';assetStatusFilter='AVAILABLE';openAssets('agent');return;}
 mvpRunsView.query='';mvpRunsView.status='';mvpRunsView.filters={};mvpRunsView.attentionOnly=target==='attention';
 if(target==='completed')mvpRunsView.status='SUCCEEDED';
 go('runs');
}
function decorateWorkbenchView(changed){
 if(changed){$('#content').classList.remove('view-enter');void $('#content').offsetWidth;$('#content').classList.add('view-enter');}
 if(current==='assets')installAssetSearch();
 if(current==='callers')decorateCallerList();
 if(current==='credentials')document.querySelectorAll('#content tbody tr td:last-child').forEach(cell=>{if(cell.querySelector('.credential-actions'))return;const actions=document.createElement('div');actions.className='credential-actions';for(const child of [...cell.childNodes])actions.append(child);cell.append(actions);});
 const tabs=document.querySelectorAll('.tabs[role=tablist] [role=tab]');
 tabs.forEach((tab,index)=>{
  tab.tabIndex=tab.getAttribute('aria-selected')==='true'?0:-1;
  tab.onkeydown=event=>{if(!['ArrowRight','ArrowLeft','Home','End'].includes(event.key))return;event.preventDefault();const next=event.key==='Home'?0:event.key==='End'?tabs.length-1:(index+(event.key==='ArrowRight'?1:-1)+tabs.length)%tabs.length;tabs[next].click();setTimeout(()=>document.querySelectorAll('.tabs[role=tablist] [role=tab]')[next]?.focus(),0);};
 });
}
let callerHistoryVisible=false;
function decorateCallerList(){
 const table=$('#content table');if(!table||$('#caller-history'))return;
 table.classList.add('caller-table');
 const latest=new Map();for(const record of formsCallerRecords){if(!latest.has(record.id)||Number(record.version)>Number(latest.get(record.id).version))latest.set(record.id,record);}
 const toolbar=document.createElement('div');toolbar.className='caller-version-toolbar';toolbar.innerHTML='<span id="caller-version-count"></span><label class="inline"><input type="checkbox" id="caller-history" '+(callerHistoryVisible?'checked':'')+'>显示历史版本</label>';
 table.closest('.table-wrap').before(toolbar);
 const paint=()=>{callerHistoryVisible=$('#caller-history').checked;let shown=0;for(const button of document.querySelectorAll('[data-caller-index]')){const record=formsCallerRecords[Number(button.dataset.callerIndex)],row=button.closest('tr'),isLatest=latest.get(record.id)===record;row.hidden=!callerHistoryVisible&&!isLatest;if(!row.hidden)shown++;if(!isLatest&&!row.querySelector('.history-label'))row.cells[0].insertAdjacentHTML('beforeend','<small class="history-label">历史版本</small>');}$('#caller-version-count').textContent=latest.size+' 个调用方 · '+shown+' 个'+(callerHistoryVisible?'已保存':'当前')+'版本';};
 for(const button of document.querySelectorAll('[data-caller-index]')){
  const record=formsCallerRecords[Number(button.dataset.callerIndex)],row=button.closest('tr'),cell=button.parentElement,actions=document.createElement('div');actions.className='caller-actions';for(const child of [...cell.childNodes])actions.append(child);cell.append(actions);
  const media=(record.config?.mediaCapabilities||[]).map(value=>({'images:generate':'图片生成','audio:transcribe':'录音转写'})[value]||value);
  if(media.length){const note=document.createElement('div');note.className='media-scope';note.textContent=media.join(' · ');row.cells[2].append(note);}
 }
 $('#caller-history').onchange=paint;paint();
}
function installAssetSearch(){
 if($('#asset-query'))return;
 const toolbar=$('#content .toolbar');if(!toolbar)return;
 const box=document.createElement('label');box.className='asset-search-control';box.innerHTML=icons('search')+'<span class="sr-only">搜索当前配置</span><input type="search" id="asset-query" aria-label="搜索当前配置" placeholder="搜索名称、编号或关联配置" autocomplete="off"><span id="asset-query-count"></span>';toolbar.prepend(box);
 const input=$('#asset-query');input.value=assetQuery;
 const status=document.createElement('select');status.id='asset-status-filter';status.setAttribute('aria-label','配置状态');status.innerHTML=[['','全部状态'],['AVAILABLE','可用'],['DRAFT','草稿'],['DISABLED','已停用']].map(([value,label])=>'<option value="'+value+'" '+(assetStatusFilter===value?'selected':'')+'>'+label+'</option>').join('');box.after(status);
 const filter=()=>{assetQuery=input.value;assetStatusFilter=status.value;const needle=assetQuery.trim().toLocaleLowerCase();let visible=0;const rows=document.querySelectorAll('.asset-table tbody tr');for(const row of rows){row.hidden=(!!needle&&!row.textContent.toLocaleLowerCase().includes(needle))||!!assetStatusFilter&&row.dataset.assetState!==assetStatusFilter;if(!row.hidden)visible++;}$('#asset-query-count').textContent=visible+'/'+rows.length;const empty=$('#asset-search-empty')||document.createElement('div');empty.id='asset-search-empty';empty.className='empty';empty.textContent='没有匹配的配置。试试其他关键词或状态。';empty.hidden=visible>0;if(!empty.isConnected)toolbar.parentElement.append(empty);};
 input.oninput=filter;status.onchange=filter;filter();
}
let commandItems=[],commandIndex=0,commandReturnFocus=null;
function openWorkbenchSearch(){
 if(destroyed||!standaloneWorkbench||$('#dialog').open)return;
 closeFieldHelp();toggleMenu(false);commandReturnFocus=browserDocument.activeElement;
 $('#command-search-icon').innerHTML=icons('search');$('#command-input').value='';paintWorkbenchSearch('');
 $('#command-dialog').showModal();$('#command-input').focus();
}
function paintWorkbenchSearch(query){
 const needle=query.trim().toLocaleLowerCase();
 const items=Object.entries(standalonePageInfo).filter(([key])=>workbenchAdmin||!['credentials','callers'].includes(key)).map(([key,[title,description]])=>({title,description,icon:navIcon[key],action:()=>go(key)}));
 for(const kind of Object.keys(kindNames))for(const asset of latestAssets(kind))items.push({title:assetName(asset),description:kindNames[kind]+' · '+asset.id+' · v'+asset.version,icon:'assets',action:()=>{assetQuery=asset.id;assetStatusFilter='';openAssets(kind);}});
 for(const run of (overview.runs||[]).slice(0,60))items.push({title:mvpRunText(experienceTaskLabel(run),65),description:run.runId+' · '+(states[run.status]||run.status),icon:'runs',action:()=>{current='runs';selectedRun=run.runId;reload();}});
 commandItems=items.filter(item=>!needle||(item.title+' '+item.description).toLocaleLowerCase().includes(needle)).slice(0,needle?12:6);commandIndex=0;paintCommandOptions();
}
function paintCommandOptions(){
 $('#command-results').innerHTML=commandItems.length?commandItems.map((item,index)=>'<button type="button" role="option" id="command-option-'+index+'" aria-selected="'+(index===commandIndex)+'" data-command-index="'+index+'"><span class="command-icon">'+icons(item.icon)+'</span><span><strong>'+esc(item.title)+'</strong><small>'+esc(item.description)+'</small></span><span class="command-enter" aria-hidden="true">↵</span></button>').join(''):'<div class="command-empty"><h3>没有找到匹配内容</h3><p>试试功能名称、配置编号或运行编号。</p></div>';
 if(commandItems.length)$('#command-input').setAttribute('aria-activedescendant','command-option-'+commandIndex);else $('#command-input').removeAttribute('aria-activedescendant');
 document.querySelectorAll('[data-command-index]').forEach(button=>button.onclick=()=>selectCommand(Number(button.dataset.commandIndex)));
}
function selectCommand(index){const item=commandItems[index];if(!item)return;$('#command-dialog').close();item.action();}
function showWorkbenchGuide(){
 if(destroyed||!standaloneWorkbench||formsDialogBusy)return;toggleMenu(false);
 dialog('<header class="dialog-head"><h2>从配置到业务接入</h2><p>先跑通一个小任务，再扩展到业务场景。</p></header><div class="guide-steps">'+[
 ['01','配置能力','先保存服务凭据，再为模型、业务连接和数字员工选择明确版本。','assets','前往能力配置'],
 ['02','调试验证','先测试单项能力，再发起完整运行。执行中、部分完成、失败和未知结果分别保留。','debug','打开调试实验室'],
 ['03','查看执行证据','在运行详情核对模型响应、工具节点和报告文件。查询同一次运行，不会重新生成。','runs','查看运行记录'],
 ['04','连接业务系统','为调用方选择允许使用的数字员工与报告权限，业务 Token 与模型密钥分别管理。','callers','管理业务接入']
 ].filter(row=>workbenchAdmin||row[3]!=='callers').map(([n,title,text,page,label])=>'<section><span class="guide-step-number">'+n+'</span><div><h3>'+title+'</h3><p>'+text+'</p><button type="button" class="text-button" data-guide-page="'+page+'">'+label+icons('arrow')+'</button></div></section>').join('')+'</div><div class="guide-boundary"><strong>如何理解结果</strong><p>合成联调仅验证技术链路；配置可用不等于真实模型或业务验收通过。以每次运行的实际记录、文件及完成条件为准。</p></div><div class="dialog-actions"><button type="button" data-wb-action="close-dialog">知道了</button></div>');
 document.querySelectorAll('[data-guide-page]').forEach(button=>button.onclick=()=>{closeDialog();go(button.dataset.guidePage);});
}
if(standaloneWorkbench){
 listen($('#command-input'),'input',event=>paintWorkbenchSearch(event.target.value));
 listen($('#command-input'),'keydown',event=>{
  if(['ArrowDown','ArrowUp'].includes(event.key)){event.preventDefault();if(!commandItems.length)return;commandIndex=(commandIndex+(event.key==='ArrowDown'?1:-1)+commandItems.length)%commandItems.length;paintCommandOptions();$('#command-option-'+commandIndex)?.scrollIntoView({block:'nearest'});}
  if(event.key==='Enter'){event.preventDefault();selectCommand(commandIndex);}
 });
 listen($('#command-dialog'),'close',()=>{commandItems=[];$('#command-input').value='';commandReturnFocus?.focus?.({preventScroll:true});});
 listen(browserWindow,'keydown',event=>{
  if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='k'){event.preventDefault();if($('#command-dialog').open)$('#command-dialog').close();else openWorkbenchSearch();}
  if(event.key==='Escape')toggleMenu(false);
 });
}
