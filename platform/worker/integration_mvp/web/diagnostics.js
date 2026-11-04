/* Developer diagnostics. Evidence stays immutable; manual conclusions are separate annotations. */
function mvpRunAdvancedFilters() {
  const values=mvpRunsView.filters||{};
  return `<details class="advanced-details"><summary>更多筛选</summary><div class="form-grid">${[['businessNo','业务编号'],['requestId','业务请求编号'],['taskId','所属任务编号'],['stage','处理阶段'],['errorCode','错误代码'],['assetId','能力编号'],['assetVersion','能力版本']].map(([key,label])=>`<label class="field"><span>${label}</span><input data-run-filter="${key}" value="${esc(values[key]||'')}" autocomplete="off"></label>`).join('')}</div><div class="inline">${[['onlyErrors','有错误记录'],['onlyRetries','有重试记录'],['onlyIncomplete','有未完成步骤']].map(([key,label])=>`<label class="selection-row"><input type="checkbox" data-run-filter="${key}" ${values[key]?'checked':''}><span>${label}</span></label>`).join('')}</div></details>`;
}

function mvpTraceFilter(tree, filter) {
  if(!filter?.stage&&!filter?.mode)return {visible:new Set(tree.nodes.map(node=>node.id)),count:tree.nodes.length};
  const matched=tree.nodes.filter(node=>(!filter.stage||node.stage===filter.stage)&&(!filter.mode||
    filter.mode==='errors'&&['FAILED','REJECTED','TIMED_OUT','INCOMPLETE'].includes(node.status)||
    filter.mode==='retries'&&node.events.some(event=>Number(event.attemptNo||1)>1||String(event.eventType).includes('RETR'))||
    filter.mode==='incomplete'&&['STARTED','RUNNING','INCOMPLETE','UNKNOWN'].includes(node.status)));
  const visible=new Set();
  matched.forEach(node=>{let current=node;const visited=new Set();while(current&&!visited.has(current.id)){visited.add(current.id);visible.add(current.id);current=tree.byId.get(current.parentId);}});
  return {visible,count:matched.length};
}

async function mvpRenderRunDiagnostics(run,panel,isCurrent) {
  panel.innerHTML='<p class="muted" role="status">正在整理本次已保存的依据…</p>';
  try {
    const analysis=await api('/api/admin/runs/'+encodeURIComponent(run.runId)+'/diagnosis');
    if(!isCurrent())return;
    const confirmed=analysis.latestHumanConfirmation;
    panel.innerHTML=`<div class="section-head"><h3>问题排查</h3><button type="button" id="diagnosis-refresh">刷新依据</button></div>
      <p>${esc(analysis.nextMinimumValidation)}</p>
      ${confirmed?`<section class="form-section"><h4>已保存的人工判断</h4><p>${esc(confirmed.domain)}：${esc(confirmed.conclusion)}</p><p class="muted">下一步：${esc(confirmed.nextAction)}</p></section>`:''}
      <h4>原记录中的异常</h4>${analysis.evidenceNodes.length?`<div class="table-wrap"><table class="data-table"><thead><tr><th>依据编号</th><th>阶段</th><th>记录结果</th><th>直接异常</th></tr></thead><tbody>${analysis.evidenceNodes.map(item=>`<tr><td>${item.seq}</td><td>${esc(item.stage)}</td><td>${esc(mvpRunState(item.status))}</td><td>${esc(item.error?.message||item.error?.code||'此步骤未完成')}</td></tr>`).join('')}</tbody></table></div>`:'<p class="empty">没有发现已记录的异常。</p>'}
      ${analysis.candidateDomains.length?`<details class="advanced-details"><summary>候选范围与待核对条件</summary><ul>${analysis.candidateDomains.map(item=>`<li>${esc(item.domain)} <span class="muted">依据 ${item.evidenceSeqs.join('、')}</span></li>`).join('')}</ul><ul>${analysis.unconfirmedConditions.map(value=>`<li>${esc(value)}</li>`).join('')}</ul></details>`:''}
      ${analysis.evidenceNodes.length?`<details class="advanced-details"><summary>记录人工确认结果</summary><form id="diagnosis-form"><div class="form-grid"><label class="field"><span>确认的问题范围</span><select id="diagnosis-domain">${analysis.candidateDomains.map(item=>`<option>${esc(item.domain)}</option>`).join('')}<option>其他</option></select></label><label class="field"><span>依据编号</span><input id="diagnosis-evidence" required placeholder="例如 12, 15"></label></div><label class="field"><span>确认结论与依据</span><textarea id="diagnosis-conclusion" required maxlength="4000" rows="3"></textarea></label><label class="field"><span>仍待确认的条件（每行一项）</span><textarea id="diagnosis-unknown" rows="2"></textarea></label><label class="field"><span>下一步</span><input id="diagnosis-next" required maxlength="2000"></label><p id="diagnosis-message" class="form-error" hidden role="alert"></p><button type="submit" class="primary">保存人工判断</button></form></details>`:''}
      <details class="advanced-details"><summary>开发人员查看：完整排查记录</summary>${mvpRunJson(analysis)}</details>`;
    $('#diagnosis-refresh').onclick=()=>mvpRenderRunDiagnostics(run,panel,isCurrent);
    const form=$('#diagnosis-form');
    if(form)form.onsubmit=async event=>{
      event.preventDefault();const button=form.querySelector('button[type="submit"]'),message=$('#diagnosis-message');
      const seqs=$('#diagnosis-evidence').value.split(/[,，、\s]+/).filter(Boolean).map(Number);
      if(!seqs.length||seqs.some(value=>!Number.isInteger(value)||value<1)){message.hidden=false;message.textContent='请填写上表中的依据编号，用逗号分开。';return;}
      const body={domain:$('#diagnosis-domain').value,conclusion:$('#diagnosis-conclusion').value.trim(),evidenceSeqs:seqs,
        unconfirmedConditions:$('#diagnosis-unknown').value.split('\n').map(value=>value.trim()).filter(Boolean),nextAction:$('#diagnosis-next').value.trim()};
      try {await withBusy(button,'正在保存…',()=>api('/api/admin/runs/'+encodeURIComponent(run.runId)+'/diagnosis','POST',body));
        if(!isCurrent())return;toast('人工判断已保存，原始记录保留');await mvpRenderRunDiagnostics(run,panel,isCurrent);
      } catch(error){if(isCurrent()){message.hidden=false;message.textContent='保存未完成，请检查所填依据编号后重试。';}}
    };
  } catch(error) {
    if(isCurrent())panel.innerHTML='<p class="form-error">暂时无法加载，请切换页面后重试。</p>';
  }
}

async function mvpRetentionDialog() {
  const authentication=viewSession,view=viewRequest;
  try {
    const policy=await api('/api/admin/policies/retention');
    if(!viewSession||viewSession!==authentication||viewRequest!==view)return;
    dialog(`<header class="dialog-head"><h2>保留与导出设置</h2></header><p>运行记录和原件持续保留，归档只创建副本。</p><label class="selection-row"><input id="retention-reports" type="checkbox" ${policy.includeReports?'checked':''}><span>证据包包含报告文本</span></label><div class="form-grid"><label class="field"><span>单个报告文本上限（MiB）</span><input id="retention-text" type="number" min="0" max="32" step="1" value="${policy.maxTextArtifactBytes/1048576}"></label><label class="field"><span>归档包大小上限（MiB）</span><input id="retention-archive" type="number" min="1" max="256" step="1" value="${policy.maxArchiveBytes/1048576}"></label></div><p id="retention-error" class="form-error" role="alert" hidden></p>${formsDialogFooter('retention-save','保存设置')}`);
    const marker=$('#retention-save');
    marker.onclick=()=>formsSubmit(marker,'正在保存…',async()=>{
      for(const input of [$('#retention-text'),$('#retention-archive')])if(!input.checkValidity())throw new Error('请检查大小上限，填写范围内的整数。');
      const body={mode:'RETAIN_ALL',includeReports:$('#retention-reports').checked,binaryPolicy:'METADATA_ONLY',
        maxTextArtifactBytes:Number($('#retention-text').value)*1048576,maxArchiveBytes:Number($('#retention-archive').value)*1048576};
      await api('/api/admin/policies/retention','POST',body);
      if(viewSession!==authentication||marker!==$('#retention-save'))return;
      formsDialogBusy=false;closeDialog();toast('保留与导出设置已保存');
    },{modal:true,error:'#retention-error'});
  } catch(error){if(viewSession===authentication&&viewRequest===view)toast('暂时无法加载设置，请稍后重试。');}
}

function mvpArchiveControls(run) {
  return `<details class="advanced-details" id="run-archives"><summary>归档副本</summary><div class="inline"><button type="button" id="run-archive-refresh">查看已有副本</button><button type="button" id="run-archive-create" ${['CREATED','RUNNING'].includes(run.status)?'disabled':''}>建立归档副本</button></div><div id="run-archive-list" aria-live="polite"></div></details>`;
}

function mvpArchiveGapNote(item,gaps) {
  const count=Number(item.gapCount);
  return item.gapsComplete===false&&Number.isFinite(count)&&count>gaps.length?
    `<p class="muted">当前显示前 ${gaps.length} 项，共 ${count} 项；完整列表在归档包的 manifest.json 中。</p>`:'';
}

function mvpBindArchives(run) {
  const authentication=viewSession,view=viewRequest,root=$('#run-archives'),list=$('#run-archive-list');
  const isCurrent=()=>viewSession&&viewSession===authentication&&viewRequest===view&&selectedRun===run.runId&&root===$('#run-archives');
  const refresh=async()=>{
    try {
      const records=await api('/api/admin/runs/'+encodeURIComponent(run.runId)+'/archives');
      if(!isCurrent())return;
      list.innerHTML=records.length?`<ul class="validation-list">${records.map(item=>{const ready=['COMPLETE','PARTIAL'].includes(item.archiveStatus),gaps=[...(item.gaps||[]),...(item.archiveGaps||[])];const label=item.availability==='INTEGRITY_FAILED'?'副本校验失败':({COMPLETE:'归档完成',PARTIAL:'归档有缺项',FAILED:'归档失败',STARTED:'归档尚未完成'})[item.archiveStatus]||'归档结果待确认';return `<li><span>${esc(timeLabel(item.createdAt))}</span> <strong>${esc(label)}</strong><span class="muted"> ${esc(formatBytes(item.bytes))}</span><div><code>${esc(item.archiveId)}</code></div>${mvpArchiveGapNote(item,gaps)}${ready?`<button type="button" data-archive="${esc(item.archiveId)}">下载并核验副本</button>`:''}${gaps.length?`<details><summary>查看 ${gaps.length} 项缺项</summary>${mvpRunJson(gaps)}</details>`:''}</li>`;}).join('')}</ul>`:'<p class="muted">尚未建立归档副本。</p>';
      list.querySelectorAll('[data-archive]').forEach(button=>button.onclick=()=>download('/api/admin/archives/'+encodeURIComponent(button.dataset.archive)+'/download','evidence-'+button.dataset.archive+'.zip'));
    } catch(error){if(isCurrent())list.innerHTML='<p class="form-error">暂时无法读取归档列表，请稍后重试。</p>';}
  };
  $('#run-archive-refresh').onclick=refresh;
  $('#run-archive-create').onclick=()=>withBusy($('#run-archive-create'),'正在归档…',async()=>{
    try {const record=await api('/api/admin/runs/'+encodeURIComponent(run.runId)+'/archive','POST',{});if(!isCurrent())return;toast(record.archiveStatus==='PARTIAL'?'副本已保存，有未包含项；请查看缺项清单。':'归档副本已保存，原件保留');await refresh();}
    catch(error){if(isCurrent())list.innerHTML='<p class="form-error">归档结果尚未确认，请先查看已有副本，再决定是否重新建立。</p>';}
  });
}
