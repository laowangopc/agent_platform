/* Explicit user-triggered checks; saving or selecting a provider never runs a model. */
async function checkSavedAsset(reference,inputs={},isCurrent=()=>true){
  const authentication=viewSession;
  const assertCurrent=()=>{if(!viewSession||viewSession!==authentication||!isCurrent())throw new Error('检测显示已结束，可在运行记录中查看已发起的测试。');};
  assertCurrent();
  if(reference.kind==='connection'){
    const result=await api('/api/admin/connections/check','POST',{id:reference.id,version:String(reference.version)});
    assertCurrent();return {ok:result.reachable,runId:result.runId,status:result.reachability,message:result.message,details:result};
  }
  if(!['model','tool'].includes(reference.kind))throw new Error('请在独立调试中测试这项能力。');
  const started=await api('/api/admin/debug','POST',{kind:reference.kind,id:reference.id,version:String(reference.version),inputs:reference.kind==='model'?{probe:'connection'}:inputs});
  assertCurrent();
  if(!started.runId)throw new Error('未取得检测记录，请刷新运行列表确认。');
  const deadline=Date.now()+125000;
  while(Date.now()<deadline){
    assertCurrent();
    const run=await api('/api/admin/runs/'+encodeURIComponent(started.runId));
    assertCurrent();
    if(!['CREATED','RUNNING'].includes(run.status))return {ok:run.status==='SUCCEEDED',runId:run.runId,status:run.status,message:run.status==='SUCCEEDED'?(reference.kind==='model'?'模型已响应，当前配置可完成一次短消息请求。':'接口已返回，请结合本次输入核对结果。'):run.error?.message||'本次检测未完成，请查看运行详情。'};
    await workbenchPause(800);
  }
  return {ok:false,runId:started.runId,status:'RUNNING',message:'检测仍在执行，可在运行记录中继续查看。'};
}
function assetDebug(reference){window.mvpDebugPreset=reference;go('debug');}
async function assetConnectionCheck(reference,button){
  if(reference.kind==='tool'){assetDebug(reference);return;}
  const authentication=viewSession;
  dialog(`<header class="dialog-head"><h2>${reference.kind==='model'?'测试模型连接':'测试业务地址'}</h2></header><div id="quick-check-result" role="status">正在检测…</div><div id="quick-check-details"></div><div class="dialog-actions"><button type="button" data-wb-action="close-dialog">关闭</button></div>`);
  const marker=$('#quick-check-result');
  const isCurrent=()=>!destroyed&&$('#dialog')?.open&&$('#quick-check-result')===marker&&viewSession===authentication;
  try{
    const result=await withBusy(button,'检测中…',()=>checkSavedAsset(reference,{},isCurrent));
    if(!isCurrent())return;
    marker.textContent=result.message;
    if(result.runId){const link=document.createElement('button');link.type='button';link.textContent='查看检测记录';link.onclick=()=>{closeDialog();current='runs';selectedRun=result.runId;reload();};$('#quick-check-details').append(link);}
    if(result.details){const note=document.createElement('p');note.className='muted';note.textContent=`${result.details.httpStatus?'HTTP '+result.details.httpStatus+' · ':''}未核验业务凭据与取数权限`;$('#quick-check-details').append(note);}
  }catch(error){if(isCurrent())marker.textContent=error.message;}
}
