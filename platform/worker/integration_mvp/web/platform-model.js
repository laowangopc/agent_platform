/* One tenant-scoped, fixed model selection shared with the original Core/Harness. */
async function renderPlatformModelPolicy(){
 if(bridge.features?.platformModelPolicy===false)return;
 const panel=document.createElement('section');panel.className='panel workbench-model-default';panel.id='platform-model-policy';
 panel.innerHTML='<div class="section-head"><h3>平台默认模型</h3></div><p role="status">正在读取当前选择…</p>';
 $('#content').append(panel);
 const session=viewSession,view=viewRequest;
 const isCurrent=()=>!destroyed&&viewSession===session&&viewRequest===view&&current==='assets'&&assetKind==='model'&&panel===$('#platform-model-policy');
 try{
  const policy=await api('/api/admin/policies/model');if(!isCurrent())return;
  const available=(overview.assets?.model||[]).filter(asset=>asset.status==='AVAILABLE');
  const key=policy.modelRef?JSON.stringify({id:policy.modelRef.id,version:Number(policy.modelRef.version)}):'';
  const currentModel=policy.modelRef?(overview.assets?.model||[]).find(asset=>asset.id===policy.modelRef.id&&String(asset.version)===String(policy.modelRef.version)):null;
  const label=policy.modelRef?(currentModel?assetName(currentModel):policy.modelRef.id)+' · v'+policy.modelRef.version:'尚未选择';
  panel.innerHTML=`<div class="section-head"><h3>平台默认模型 ${fieldHelp('platform-model','平台默认模型','原应用执行与会话使用这一份固定模型选择；密钥沿用该模型配置，不需要重复填写。未选择时不会自动启用其他模型。')}</h3><span class="muted">当前租户</span></div><p id="platform-model-status">${esc(label)}</p>
   ${workbenchAdmin?`<div class="form-section"><label class="field" for="platform-model-ref"><span>固定模型版本</span><select id="platform-model-ref"><option value="">不启用平台模型</option>${available.map(asset=>{const value=JSON.stringify({id:asset.id,version:Number(asset.version)});return `<option value="${esc(value)}" ${value===key?'selected':''}>${esc(assetName(asset))} · ${esc(asset.id)} · v${esc(asset.version)}</option>`;}).join('')}${key&&!available.some(asset=>asset.id===policy.modelRef.id&&String(asset.version)===String(policy.modelRef.version))?`<option value="${esc(key)}" selected disabled>${esc(label)}（当前不可用）</option>`:''}</select></label>
   <details class="advanced-config"><summary>输出与思考设置</summary><div class="form-grid"><label class="field"><span>输出格式</span><select id="platform-model-format">${[['json_object','JSON对象'],['json_schema','按约束返回JSON']].map(([value,name])=>`<option value="${value}" ${policy.responseFormat===value?'selected':''}>${name}</option>`).join('')}</select></label><label class="field"><span>思考模式</span><select id="platform-model-thinking">${[['default','沿用模型默认'],['disabled','关闭（模型支持时）'],['enabled','启用（模型支持时）']].map(([value,name])=>`<option value="${value}" ${policy.thinkingMode===value?'selected':''}>${name}</option>`).join('')}</select></label><label class="field"><span>最多输出量（token）</span><input id="platform-model-output" type="number" min="1" max="8192" step="1" value="${esc(policy.maxOutputTokens||2048)}"></label></div></details>
   <p id="platform-model-error" class="form-error" role="alert" hidden></p><button type="button" id="platform-model-save">保存平台选择</button></div>`:''}`;
  if(!workbenchAdmin)return;
  $('#platform-model-save').onclick=()=>formsSubmit($('#platform-model-save'),'正在保存…',async()=>{
   const output=$('#platform-model-output');if(!output.checkValidity()){output.reportValidity();throw new Error('请填写1至8192的整数。');}
   const value=$('#platform-model-ref').value;
   const updated=await api('/api/admin/policies/model','POST',{modelRef:value?JSON.parse(value):null,
    responseFormat:$('#platform-model-format').value,thinkingMode:$('#platform-model-thinking').value,maxOutputTokens:Number(output.value)});
   if(!isCurrent())return;
   const chosen=updated.modelRef?(overview.assets?.model||[]).find(asset=>asset.id===updated.modelRef.id&&String(asset.version)===String(updated.modelRef.version)):null;
   $('#platform-model-status').textContent=updated.modelRef?(chosen?assetName(chosen):updated.modelRef.id)+' · v'+updated.modelRef.version:'尚未选择';
   toast('平台默认模型选择已保存');
  },{error:'#platform-model-error'});
 }catch(error){if(isCurrent())panel.innerHTML='<h3>平台默认模型</h3><p class="form-error">暂时无法读取当前选择，请刷新重试。</p>';}
}
