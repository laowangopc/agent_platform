/* Shared configuration forms. One draft backs basic fields and advanced JSON. */
const templates = {
  network:{displayName:'受管网络策略',routePolicy:'proxy-required-external',internalOrigins:[],externalOrigins:[],proxyUrl:'',status:'DRAFT'},
  model: {name:'调试模型',baseUrl:'',model:'',protocol:'chat-completions',parameters:{temperature:0,max_tokens:2048},timeout:60,status:'DRAFT'},
  connection: {name:'业务测试连接',baseUrl:'',businessSystemId:'TEST_ONLY',environment:'TEST_ONLY',status:'DRAFT'},
  tool: {name:'fetch_application',description:'按固定修订号读取申请',method:'GET',path:'/api/business/v1/applications/{applicationId}/input',inputSchema:{type:'object',properties:{applicationId:{type:'string'},revision:{type:'integer'},customerId:{type:'string'}},required:['applicationId','revision','customerId'],additionalProperties:false},outputSchema:{type:'object'},businessInput:true,identityMapping:{customerId:'customerId',applicationId:'applicationId',revision:'revision'},readOnly:true,timeout:30,status:'DRAFT'},
  agent: {name:'业务数字员工',skills:[],tools:[],systemPrompt:'根据本次用户请求调用获准工具，依据真实结果回答。',limits:{maxRounds:6,maxToolCalls:12,totalSeconds:180},status:'DRAFT'},
  skill: {name:'review_documents',displayName:'可信脚本',trusted:false,inputSchema:{type:'object'},argumentMapping:{},layout:'run',timeout:60,status:'DRAFT'},
  ontology: {name:'规则包',rules:[],implementations:{},status:'DRAFT'}
};

let formsDialogBusy = false;
let formsRestoreFocus = null;
let formsCallerRecords = [];

/* Only terms that affect configuration choices receive contextual help. */
function formsQuestion(id,label,text) {
  return text&&typeof fieldHelp==='function'?fieldHelp('forms-'+id,label,text):'';
}
function formsHelp(path,context='') {
  if(path==='baseUrl')return context==='model'
    ?'从模型服务商的接口文档复制 API 地址，例如 https://provider.example/v1。这里不填写密钥。'
    :'填写业务接口的服务地址；它会与工具的接口路径直接拼接，/api 等前缀只写一次。';
  if(path==='model'&&context==='model')return '从服务商文档或可用模型列表复制精确模型代码，它决定实际调用哪个模型。';
  if(path==='businessSystemId')return '系统编号和环境用于区分数据来源；按对接约定填写，并与所选业务凭据保持一致。';
  if(path==='entry')return '首次导入留空会按包自动识别；需要指定时填写包内 Python 文件的相对路径。';
  if(path==='limits.maxTotalTokens')return '文字用量 是模型服务计量文本的单位。这里限制一次完整运行的总用量，不是金额；未提供真实用量时会单独说明估算范围。';
  if(path==='limits.maxEstimatedCost')return '使用所选模型配置中的币种与单价。请先填写模型计价；费用按配置费率计算，不是供应商账单。';
  if(path==='trusted')return '勾选表示你已确认脚本来源和行为可信，允许执行；导入本身不代表代码已获安全证明。';
  if(path==='ontologyMode')return '业务规则是一组业务概念和规则；需要它的脚本应选择固定版本。关闭开关不能解除原包声明的关联配置。';
  if(path==='path')return '填写服务地址后的路径，例如 /applications/{applicationId}/input；前缀只写一次，查询参数不写在这里。';
  return '';
}
const formsControlGuides={
  'asset-id':'用于引用这项配置的固定编号，例如 review-agent；以英文或数字开头，不含空格，更新时沿用。',
  'asset-path':'填写运行服务的电脑上已有的包文件夹，例如 F:\\packages\\review-skill；更新已导入配置时留空会沿用原件。',
  'cred-id':'给凭据一个固定编号，例如 model-key；其他配置通过编号和版本选择它，这里不填写密钥正文。',
  'cred-purpose':'业务取数用于访问业务服务，模型服务用于调用模型，平台入站用于业务系统访问本平台；按对接方提供的用途选择。',
  'cred-system':'填写对接约定的系统代号与环境，并与相应业务连接一致；测试可沿用 TEST_ONLY。',
  'cred-target':'只填协议、主机和端口，例如 https://service.example。模型及取数凭据填对应服务站点，平台入站凭据填本平台被访问的站点。',
  'caller-id':'这是接入本平台的业务系统编号，例如 test-business；以英文或数字开头，不含空格，更新时沿用。'
};
function formsGuide(scope) {
  if(!scope)return;
  for(const [id,text] of Object.entries(formsControlGuides)){
    const control=scope.querySelector('#'+id),caption=control?.closest('label.field')?.querySelector(':scope > span');
    if(!caption||caption.querySelector('[data-local-help]'))continue;
    control.removeAttribute('placeholder');
    caption.insertAdjacentHTML('beforeend',`<span data-local-help>${formsQuestion(id,caption.textContent,text)}</span>`);
  }
}
function formsToolAddress(config) {
  const ref=config.connection;
  const connection=ref&&typeof ref==='object'&&ref.version?formsAssets('connection').find(a=>a.id===ref.id&&String(a.version)===String(ref.version)):null;
  if(!connection)return '选择固定的业务连接后显示完整请求地址。';
  const base=connection.config?.baseUrl;
  if(!base||!config.path)return '填写连接服务地址和工具接口路径后显示完整请求地址。';
  return String(base).replace(/\/+$/,'')+String(config.path);
}

function formsClone(value) { return JSON.parse(JSON.stringify(value ?? {})); }
function formsGet(object,path) { return path.split('.').reduce((v,k)=>v?.[k],object); }
// Executor defaults are not the new-resource template and never include credentials or permissions.
function formsAssetValue(kind,path,config) {
  const saved=formsGet(config,path);if(saved!==undefined)return saved;
  const limits={'limits.maxRounds':8,'limits.maxToolCalls':24,'limits.totalSeconds':180,
    'limits.maxTotalTokens':100000,'limits.maxEventCount':2000,'limits.maxEventBytes':67108864,
    'limits.maxArtifactCount':100,'limits.maxArtifactBytes':134217728};
  const defaults={model:{protocol:'chat-completions',timeout:45},tool:{method:'GET',timeout:45},
    agent:limits,skill:{timeout:60,layout:'run','ontologyBinding.executionMode':'script'}};
  if(path==='status')return 'DRAFT';
  if(kind==='agent'&&path.startsWith('completionPolicy.reports.')){
    const bank=(config.skills||[]).filter(ref=>ref.enabled!==false).map(ref=>formsAssets('skill').find(a=>a.id===ref.id&&String(a.version)===String(ref.version)))
      .map(a=>a?.config?.adapter).filter(adapter=>['bank-acceptance-v1.5.3','bank-acceptance-family-v1'].includes(adapter));
    const scenario=!Object.hasOwn(config,'completionPolicy')&&(config.scenario==='bank-acceptance'||bank.length>0&&bank.length===(config.skills||[]).filter(r=>r.enabled!==false).length);
    if(path==='completionPolicy.reports.minimum')return scenario?2:0;
    return scenario&&['completionPolicy.reports.types.html','completionPolicy.reports.types.json'].includes(path)?1:0;
  }
  return defaults[kind]?.[path];
}
function formsInputDefaults(schema,input={}) {
  const value=formsClone(input);
  if(!schema||typeof schema!=='object'||['$ref','allOf','anyOf','oneOf','if'].some(k=>Object.hasOwn(schema,k))||!value||typeof value!=='object'||Array.isArray(value))return value;
  for(const [key,rule] of Object.entries(schema.properties||{})){
    if(!rule||typeof rule!=='object'||rule.readOnly||['$ref','allOf','anyOf','oneOf','if'].some(k=>Object.hasOwn(rule,k)))continue;
    const present=Object.hasOwn(value,key);
    let next=present?value[key]:Object.hasOwn(rule,'default')?formsClone(rule.default):undefined;
    if(next&&typeof next==='object'&&!Array.isArray(next))next=formsInputDefaults(rule,next);
    else if(Array.isArray(next))next=next.map(row=>row&&typeof row==='object'&&!Array.isArray(row)?formsInputDefaults(rule.items,row):row);
    else if(!present&&rule.properties){const nested=formsInputDefaults(rule,{});if(Object.keys(nested).length)next=nested;}
    if(next!==undefined)Object.defineProperty(value,key,{value:next,writable:true,enumerable:true,configurable:true});
  }
  return value;
}
function formsSet(object,path,value) {
  const parts=path.split('.'); let target=object;
  parts.slice(0,-1).forEach(key=>{if(!target[key]||typeof target[key]!=='object'||Array.isArray(target[key]))target[key]={};target=target[key];});
  if(value===undefined)delete target[parts.at(-1)];else target[parts.at(-1)]=value;
}
function formsParse(value,label='高级配置') {
  let result;
  try { result=JSON.parse(value); } catch (_) { throw new Error(label+'格式不正确，请检查双引号、逗号和括号。'); }
  if(!result||typeof result!=='object'||Array.isArray(result))throw new Error(label+'须是用大括号包围的对象。');
  return result;
}
function formsError(element,error,input) {
  if(destroyed)return;
  if(!element){toast(error.message||String(error));return;}
  element.hidden=false;element.textContent=error.message||String(error);element.setAttribute('role','alert');
  if(input){input.setAttribute('aria-invalid','true');input.focus();}
}
function formsClearError(element) {if(element){element.hidden=true;element.textContent='';}}
function formsName(asset) { return asset?.config?.displayName||asset?.config?.name||asset?.id||''; }
function formsAssets(kind) { return overview.assets?.[kind]||[]; }
function formsOptions(options,value) {
  const rows=options.map(x=>Array.isArray(x)?x:[x,x]);
  if((value===undefined||value===null)&&!rows.some(([v])=>v===''))rows.unshift(['','请选择']);
  if(value!==undefined&&value!==null&&value!==''&&!rows.some(([v])=>String(v)===String(value)))rows.unshift([value,String(value)]);
  return rows.map(([v,label])=>`<option value="${esc(v)}" ${String(v)===String(value)?'selected':''}>${esc(label)}</option>`).join('');
}
const formsFieldExamples={
 name:'customer-review',displayName:'客户资料核对',businessSystemId:'customer-service',environment:'TEST_ONLY',
 baseUrl:'https://service.example/api',path:'/customers/{customerId}',model:'服务商提供的精确模型代码',
 systemPrompt:'核对用户提供的资料，调用获准工具，输出结论、依据和缺失信息。',description:'按客户编号读取固定版本的客户资料。',
 entry:'main.py',question:'整理本次需求，列出用户故事和验收条件。',
 'limits.maxRounds':'6','limits.maxToolCalls':'12','limits.totalSeconds':'180',timeout:'60',
 'completionPolicy.reports.minimum':'1','limits.maxTotalTokens':'20000',provider:'平台已接入的服务商',
};
function formsField(path,label,value,options={}) {
  label=label.replace(/（可选）|\(可选\)/g,'');
  const example=options.example??formsFieldExamples[path];
  options={...options,placeholder:undefined};
  const id=options.id||'field-'+path.replace(/[^a-z0-9]/gi,'-');
  const explanation=[formsHelp(path,options.helpContext),example?'填写示例：'+example+'。':''].filter(Boolean).join(' ');
  const question=formsQuestion(id,label,explanation);
  const caption=`${esc(label)}${options.required?'<span class="required"> *</span>':''}${question}`;
  const attrs=`id="${esc(id)}" data-draft-path="${esc(path)}" ${options.valueType?'data-draft-type="'+esc(options.valueType)+'"':''} ${options.required?'required':''} ${options.readOnly?'readonly':''}`;
  let control;
  if(options.type==='checkbox')control=`<label class="selection-row"><input ${attrs} type="checkbox" ${value?'checked':''}><span>${caption}</span></label>`;
  else if(options.options)control=`<label class="field" for="${esc(id)}"><span>${caption}</span><select ${attrs}>${formsOptions(options.options,value)}</select></label>`;
  else if(options.multiline)control=`<label class="field" for="${esc(id)}"><span>${caption}</span><textarea ${attrs} rows="${options.rows||3}" ${options.placeholder?'placeholder="'+esc(options.placeholder)+'"':''}>${esc(value??'')}</textarea></label>`;
  else control=`<label class="field" for="${esc(id)}"><span>${caption}</span><input ${attrs} type="${options.type||'text'}" value="${esc(value??'')}" ${options.min!==undefined?'min="'+esc(options.min)+'"':''} ${options.max!==undefined?'max="'+esc(options.max)+'"':''} ${options.step!==undefined?'step="'+esc(options.step)+'"':''} ${options.placeholder?'placeholder="'+esc(options.placeholder)+'"':''}></label>`;
  return `<div class="field-wrap ${options.full?'form-full':''}">${control}</div>`;
}
function formsReference(path,label,kind,value,{purpose,optional=true}={}) {
  const items=kind==='credential'?(overview.credentials||[]).filter(c=>!purpose||c.purpose===purpose):formsAssets(kind);
  const current=value&&typeof value==='object'?value:null;
  const rows=items.map(a=>({ref:{id:a.id||a.credentialId,version:String(a.version)},label:`${kind==='credential'?(a.id||a.credentialId):formsName(a)} · v${a.version}${a.status?' · '+(states[a.status]||a.status):''}`,digest:a.digest}));
  if(current&&!rows.some(a=>a.ref.id===current.id&&String(a.ref.version)===String(current.version)))rows.unshift({ref:current,label:`${current.id||'未指定编号'} · ${current.version?'v'+current.version:'未固定版本'}（当前引用）`});
  const currentKey=current?JSON.stringify({id:current.id,version:current.version?String(current.version):undefined}):'';
  const id='ref-'+path.replaceAll('.','-');
  const explanation=kind==='credential'?(purpose==='model'
    ?'先在凭据页录入模型服务商给你的密钥，再选择对应编号和版本；这里不填写秘密值。'
    :purpose==='platform'?'选择用途为“平台入站访问”的凭据版本；业务系统用它访问本平台。'
    :'选择用途为“业务取数”、且系统与环境对应的凭据版本；银承脚本必须配置。'):'';
  return `<label class="field" for="${esc(id)}"><span>${esc(label)}${!optional?'<span class="required"> *</span>':''}${formsQuestion(id,label,explanation)}</span><select id="${esc(id)}" ${!optional?'required aria-required="true"':''} data-draft-ref="${esc(path)}" data-ref-kind="${esc(kind)}"><option value="">${optional?'不关联 / 稍后配置':'选择一个已保存版本'}</option>${rows.map(a=>{const key=JSON.stringify({id:a.ref.id,version:a.ref.version?String(a.ref.version):undefined});return `<option value="${esc(key)}" ${key===currentKey?'selected':''} ${a.digest?'data-digest="'+esc(a.digest)+'"':''}>${esc(a.label)}</option>`;}).join('')}</select></label>`;
}
function formsBindings(path,title,kind,refs=[]) {
  const values=Array.isArray(refs)?refs:[];
  const candidates=formsAssets(kind).map(a=>({id:a.id,version:String(a.version),name:formsName(a),status:a.status}));
  values.forEach(r=>{if(r&&typeof r==='object'&&!candidates.some(a=>a.id===r.id&&String(a.version)===String(r.version)))candidates.unshift({id:r.id,version:r.version,name:r.id,status:'未在当前列表中'});});
  return `<fieldset class="binding-group"><legend>${esc(title)}</legend><div class="selection-list">${candidates.length?candidates.map(a=>{const old=values.find(r=>r.id===a.id&&String(r.version)===String(a.version));return `<label class="selection-row"><input type="checkbox" data-draft-binding="${esc(path)}" data-id="${esc(a.id)}" data-version="${esc(a.version)}" ${old&&old.enabled!==false?'checked':''}><span><strong>${esc(a.name)}</strong><span class="form-note">${esc(a.id)} · v${esc(a.version)} · ${esc(states[a.status]||a.status||'未提供状态')}</span></span></label>`;}).join(''):'<p class="empty">尚无'+esc(kindNames[kind])+'版本。</p>'}</div></fieldset>`;
}
function formsEditor({fields,advanced,error,initial,render,afterPatch,afterPaint,normalize}) {
  const state={value:formsClone(initial),valid:true};
  const fieldRoot=$(fields),json=$(advanced),problem=$(error);
  function lock(value){fieldRoot.querySelectorAll('input,select,textarea').forEach(el=>el.disabled=value);}
  function paint(){fieldRoot.innerHTML=render(state.value);formsGuide(fieldRoot);bind();if(afterPaint)afterPaint(state.value);}
  function commit(){json.value=JSON.stringify(state.value,null,2);json.removeAttribute('aria-invalid');state.valid=true;formsClearError(problem);if(afterPatch)afterPatch(state.value);}
  function patch(path,value){if(path==='model'&&typeof value==='string'&&value!==state.value.model)delete state.value.pricing;formsSet(state.value,path,value);commit();fieldRoot.querySelectorAll('[data-visible-path]').forEach(el=>{el.hidden=formsGet(state.value,el.dataset.visiblePath)!==el.dataset.visibleValue;});}
  function bind(){
    fieldRoot.querySelectorAll('[data-draft-path]').forEach(el=>el.addEventListener(el.tagName==='SELECT'||el.type==='checkbox'?'change':'input',()=>{
      let value=el.type==='checkbox'?el.checked:el.type==='number'?(el.value===''?undefined:Number(el.value)):el.value;
      if(el.dataset.draftType==='boolean')value=el.value===''?undefined:el.value==='true';
      if(el.type==='number'&&value!==undefined&&!Number.isFinite(value))return;
      patch(el.dataset.draftPath,value);
      if(el.dataset.draftPath==='entry'&&state.value.package){state.value.package.entry=value;commit();}
    }));
    fieldRoot.querySelectorAll('[data-draft-ref]').forEach(el=>el.addEventListener('change',()=>{
      const path=el.dataset.draftRef;
      if(!el.value){patch(path,undefined);return;}
      const selected=JSON.parse(el.value),previous=formsGet(state.value,path)||{};
      const next={...previous,...selected};
      if(path==='ontologyBinding'){const digest=el.selectedOptions[0]?.dataset.digest;if(digest)next.digest=digest;else delete next.digest;}
      patch(path,next);
    }));
    fieldRoot.querySelectorAll('[data-draft-binding]').forEach(el=>el.addEventListener('change',()=>{
      const path=el.dataset.draftBinding,values=Array.isArray(formsGet(state.value,path))?formsClone(formsGet(state.value,path)):[];
      const prior=values.find(r=>r.id===el.dataset.id&&String(r.version)===el.dataset.version);
      if(prior)prior.enabled=el.checked;else if(el.checked)values.push({id:el.dataset.id,version:el.dataset.version,enabled:true});
      patch(path,values);
      if(path==='skills'||path==='tools'){
        const reference={path:el.dataset.draftBinding,id:el.dataset.id,version:el.dataset.version};
        paint();[...fieldRoot.querySelectorAll('[data-draft-binding]')].find(input=>input.dataset.draftBinding===reference.path&&input.dataset.id===reference.id&&input.dataset.version===reference.version)?.focus();
      }
    }));
    fieldRoot.querySelectorAll('[data-draft-string-list]').forEach(el=>el.addEventListener('change',()=>{
      const path=el.dataset.draftStringList,values=Array.isArray(formsGet(state.value,path))?[...formsGet(state.value,path)]:[];
      const next=values.filter(v=>v!==el.value);if(el.checked)next.push(el.value);patch(path,next);
    }));
  }
  json.value=JSON.stringify(state.value,null,2);paint();
  json.oninput=()=>{
    try{const parsed=formsParse(json.value,json.dataset.jsonLabel||'高级配置'),value=normalize?normalize(parsed,state.value):parsed;if(JSON.stringify(value)!==JSON.stringify(parsed))json.value=JSON.stringify(value,null,2);state.value=value;state.valid=true;json.removeAttribute('aria-invalid');formsClearError(problem);paint();if(afterPatch)afterPatch(state.value);}
    catch(e){state.valid=false;lock(true);json.setAttribute('aria-invalid','true');problem.hidden=false;problem.textContent=e.message;}
  };
  return {get value(){return state.value;},get valid(){return state.valid;},read(){let value=formsParse(json.value,json.dataset.jsonLabel||'高级配置');if(normalize)value=normalize(value,state.value);json.value=JSON.stringify(value,null,2);for(const el of fieldRoot.querySelectorAll('input,select,textarea')){const wasDisabled=el.disabled,wasActive=!wasDisabled||el._formsWasDisabled===false;if(!wasActive)continue;if(wasDisabled)el.disabled=false;const valid=el.checkValidity();if(!valid){for(let parent=el.parentElement;parent;parent=parent.parentElement)if(parent.tagName==='DETAILS')parent.open=true;el.reportValidity();el.focus();if(wasDisabled)el.disabled=true;throw new Error('请检查标出的字段后再保存。');}if(wasDisabled)el.disabled=true;}state.value=value;return formsClone(value);},patch(path,value){patch(path,value);},replace(value){state.value=formsClone(value);commit();paint();},show(){paint();commit();}};
}

function dialog(html) {
  if(destroyed)return;
  const modal=$('#dialog');
  if(!modal.open)formsRestoreFocus=document.activeElement;
  formsDialogBusy=false;$('#dialogbody').innerHTML=html;formsGuide($('#dialogbody'));
  if(standaloneWorkbench){const heading=$('#dialogbody .dialog-head');if(heading&&!heading.querySelector('.dialog-head-close'))heading.insertAdjacentHTML('beforeend','<button type="button" class="dialog-head-close" aria-label="关闭对话框" data-wb-action="close-dialog">'+icons('close')+'</button>');}
  const title=$('#dialogbody h2')||$('#dialogbody h1');if(title)title.id='dialog-title';
  if(standaloneWorkbench){const root=$('#dialogbody'),head=root.querySelector(':scope > .dialog-head'),foot=root.querySelector(':scope > .dialog-actions, :scope > .dialog-foot'),scroll=document.createElement('div');scroll.className='dialog-scroll';for(const child of [...root.childNodes])if(child!==head&&child!==foot)scroll.append(child);if(head)root.append(head);root.append(scroll);if(foot)root.append(foot);}
  modal.setAttribute('aria-labelledby','dialog-title');modal.setAttribute('aria-modal','true');
  modal.oncancel=e=>{if(formsDialogBusy)e.preventDefault();};
  modal.onclose=()=>{modal.querySelector('#dialogbody')?.querySelectorAll('input[type="password"]').forEach(el=>el.value='');if(!destroyed&&formsRestoreFocus?.isConnected)formsRestoreFocus.focus();};
  if(!modal.open)modal.showModal();
}
function closeDialog() { if(destroyed||formsDialogBusy)return;$('#dialogbody').querySelectorAll('input[type="password"]').forEach(el=>el.value='');$('#dialog').close(); }
async function formsSubmit(button,label,action,{modal=false,error}={}) {
  if(destroyed||button.dataset.busy==='true')return;
  const before=button.textContent,scope=modal?$('#dialogbody'):null;
  const controls=scope?[...scope.querySelectorAll('input,select,textarea,button')].map(el=>[el,el.disabled]):[];
  button.dataset.busy='true';button.disabled=true;button.textContent=label;button.setAttribute('aria-busy','true');
  if(modal){formsDialogBusy=true;controls.forEach(([el,disabled])=>{el._formsWasDisabled=disabled;el.disabled=true;});}
  try { await action(); }
  catch(e){formsError(error?$(error):null,e);}
  finally {formsDialogBusy=false;controls.forEach(([el,disabled])=>{if(el.isConnected)el.disabled=disabled;delete el._formsWasDisabled;});button.dataset.busy='false';button.disabled=false;button.textContent=before;button.removeAttribute('aria-busy');applyWorkbenchPermissions();}
}
function formsDialogFooter(saveId,label) { return `<div class="dialog-actions dialog-foot"><button type="button" data-wb-action="close-dialog">取消</button><button type="button" class="primary" id="${esc(saveId)}">${esc(label)}</button></div>`; }
function formsOntologySupport(config) {
  const support=config.support;if(!support)return '';
  return `<details class="advanced-config"><summary>查看规则与函数支持范围</summary><div class="support-list"><table class="data-table"><thead><tr><th>检查项</th><th>实际支持</th><th>原定义</th></tr></thead><tbody>${[...(support.rules||[]).map(item=>({...item,definition:(config.rules||[]).find(rule=>(rule.ruleId||rule.id||rule.code)===item.ruleId),key:item.ruleId})),...(support.functions||[]).map(item=>({...item,definition:(config.functions||[]).find(fn=>(fn.functionId||fn.id)===item.functionId),key:item.functionId}))].map(item=>`<tr><td><code>${esc(item.key)}</code></td><td>${esc(['SUPPORTED','IMPLEMENTED','EXECUTABLE'].includes(item.status)?'支持':item.status==='DESIGNED'?'待提供实现':'需处理缺项')}</td><td><details><summary>查看定义与映射</summary><pre class="code">${pretty({definition:item.definition,support:item})}</pre></details></td></tr>`).join('')}</tbody></table></div></details>`;
}
function formsAdvanced(id,label='高级配置（代码配置）',note='') {
  const text=id==='debug-input'?'复杂输入按所选能力的字段要求填写；业务规则待检查的数据放在 facts 中。字段名和文字使用英文双引号。'
    :id==='replay-changes'?'保留 {} 不更换版本；需要比较时，只指定一项已保存资源的编号和版本。'
    :'这里编辑未在基础表单中列出的配置，字段名和文字使用英文双引号。未理解的字段先保留，密钥在凭据表单录入。';
  return `<details class="advanced-config"><summary>${esc(label)}${formsQuestion(id,label,text)}</summary><label class="field" for="${esc(id)}"><span class="sr-only">${esc(label)}</span><textarea id="${esc(id)}" data-json-label="${esc(label)}" class="json-editor" spellcheck="false" rows="12"></textarea></label></details>`;
}

function formsModelOrigin(value,strict=true) {
  try{const url=new URL(value);return ['http:','https:'].includes(url.protocol)&&!url.username&&!url.password&&(!strict||!url.search&&!url.hash)?url.origin:'';}catch(_){return '';}
}
function formsModelKeyMatches(credential,config) {
  const origin=formsModelOrigin(config.baseUrl);
  const targets=Array.isArray(credential?.allowedTarget)?credential.allowedTarget:[credential?.allowedTarget];
  return !!origin&&credential?.purpose==='model'&&targets.some(value=>formsModelOrigin(value,false)===origin);
}
function formsModelNonce() { return typeof crypto.randomUUID==='function'?crypto.randomUUID().replaceAll('-',''):Date.now().toString(36)+Math.random().toString(36).slice(2,14); }
function modelAssetDialog(ref) {
  const original=ref?.id?formsAssets('model').find(a=>a.id===ref.id&&String(a.version)===String(ref.version)):null;
  const providers=typeof MODEL_PROVIDERS==='undefined'?[]:MODEL_PROVIDERS;
  const providerFor=id=>typeof modelProviderById==='function'?modelProviderById(id):{id:'custom',label:'自定义 · OpenAI 兼容服务',baseUrl:'',protocol:'chat-completions',models:[],parameters:{}};
  const infer=config=>typeof inferModelProvider==='function'?inferModelProvider(config):'custom';
  let id=original?.id||'model-'+Date.now().toString(36)+'-'+formsModelNonce().slice(0,8);
  let config=formsClone(original?.config||templates.model),lastSaved=original,lastSavedConfig=original?JSON.stringify(original.config):null;
  if(original?.status)config.status=original.status;
  if(original)lastSavedConfig=JSON.stringify(config);
  if(!original){const preset=providers.find(p=>p.id!=='custom')||providerFor('custom');config={...config,provider:preset.id,baseUrl:preset.baseUrl||'',protocol:preset.protocol||'chat-completions',model:preset.models?.[0]?.id||'',parameters:formsClone(preset.parameters||{})};}
  let providerId=infer(config),keyMode=config.credentialRef||!workbenchAdmin?'existing':'new',secret='',pendingKey=null,advancedOpen=false,editor;
  let activeOrigin=formsModelOrigin(config.baseUrl),testRunId=null;
  const credentialRecords=[...(overview.credentials||[])];
  const sameRef=(a,b)=>a?.id===b?.id&&String(a?.version||'')===String(b?.version||'');
  const usable=record=>!['DISABLED','INACTIVE','ARCHIVED','REVOKED','EXPIRED','REJECTED','REMOTE_REJECTED'].includes(String(record.status||'').toUpperCase())&&(!record.expiryKnown||!record.expiresAt||new Date(record.expiresAt)>new Date());
  const modelChanged=()=>!lastSaved||id!==lastSaved.id||JSON.stringify(editor?.value||config)!==lastSavedConfig||!!secret||!!pendingKey;
  dialog(`<header class="dialog-head"><h2>${original?'配置模型':'添加模型'}</h2><p id="model-save-note" class="muted" role="status">${original?'当前配置 v'+esc(original.version):''}</p></header><label class="field" for="asset-kind"><span class="sr-only">资源类型</span><select id="asset-kind" ${original?'disabled':''}>${formsOptions(Object.entries(kindNames),'model')}</select></label><div id="asset-fields"></div>${formsAdvanced('asset-config','完整配置（代码配置）')}<p id="asset-error" class="form-error" role="alert" hidden></p><div id="model-test-result" role="status" hidden></div><div class="dialog-actions dialog-foot"><button type="button" data-wb-action="close-dialog">关闭</button><button type="button" id="model-test">${original?'测试连接':'保存并测试'}</button>${formsQuestion('model-test','测试连接','发送一条短消息验证模型响应，会使用当前模型额度。')}<button type="button" class="primary" id="asset-save">保存模型</button></div>`);
  const marker=$('#model-save-note'),authentication=viewSession;
  const isCurrent=()=>!destroyed&&$('#dialog')?.open&&$('#model-save-note')===marker&&viewSession===authentication;
  const ensureCurrent=()=>{if(!isCurrent()){secret='';throw new Error('此配置窗口已结束，请重新打开后继续。');}};
  const previousClose=$('#dialog').onclose;$('#dialog').onclose=()=>{secret='';pendingKey=null;if(previousClose)previousClose();};
  function updateActions(){const test=$('#model-test');if(test&&test.dataset.busy!=='true')test.textContent=modelChanged()?'保存并测试':'测试连接';}
  function render(value){
    const provider=providerFor(providerId),models=provider.models||[];
    const keyRequired=String(value.status||'DRAFT').toUpperCase()!=='DRAFT';
    const custom=!models.some(model=>model.id===value.model),choices=[...models.map(model=>[model.id,model.label]),['__custom_model__','自定义模型代码']];
    const matches=credentialRecords.filter(c=>formsModelKeyMatches(c,value)&&usable(c));
    const selected=value.credentialRef?JSON.stringify({id:value.credentialRef.id,version:String(value.credentialRef.version||'')}):'';
    let keyOptions=matches.map(c=>{const key=JSON.stringify({id:c.id||c.credentialId,version:String(c.version)});return `<option value="${esc(key)}" ${key===selected?'selected':''}>${esc(c.id||c.credentialId)} · v${esc(c.version)}</option>`;}).join('');
    const currentAvailable=matches.some(c=>sameRef({id:c.id||c.credentialId,version:c.version},value.credentialRef))||(!workbenchAdmin&&!!value.credentialRef?.version);
    if(!workbenchAdmin&&value.credentialRef?.version)keyOptions+=`<option value="${esc(selected)}" selected>${esc(value.credentialRef.id)} · v${esc(value.credentialRef.version)}（管理员配置）</option>`;
    const keyLink=provider.keyUrl&&/^https:\/\//.test(provider.keyUrl)?`<a href="${esc(provider.keyUrl)}" target="_blank" rel="noopener noreferrer">获取 API 密钥 ↗</a>`:'';
    return `<div class="form-grid"><label class="field" for="model-provider"><span>模型厂商</span><select id="model-provider">${formsOptions(providers.map(p=>[p.id,p.label]),providerId)}</select></label><label class="field" for="model-choice"><span>模型</span><select id="model-choice">${formsOptions(choices,custom?'__custom_model__':value.model)}</select></label>${custom?formsField('model','自定义模型代码',value.model,{required:true,helpContext:'model'}):''}${formsField('name','配置名称',value.name,{required:true})}<label class="field" for="asset-id"><span>配置编号<span class="required"> *</span></span><input id="asset-id" value="${esc(id)}" ${lastSaved?'readonly':''} required autocomplete="off"></label>${formsField('baseUrl','模型服务地址',value.baseUrl,{type:'url',required:true,helpContext:'model'})}</div><section class="form-section"><div class="section-head"><h3>API 密钥 ${formsQuestion('model-key','API 密钥','填写所选厂商签发的密钥，或选择同一服务地址的已保存密钥。保存后只保留引用。')}</h3>${keyLink}</div><label class="field" for="model-key-mode"><span class="sr-only">密钥来源</span><select id="model-key-mode">${formsOptions([['new','输入新的 API 密钥'],['existing','选择已保存密钥']],keyMode)}</select></label><div ${keyMode==='new'?'':'hidden'}><label class="field" for="model-secret"><span>API 密钥${keyRequired?'': '（草稿可稍后填）'}</span><input id="model-secret" type="password" autocomplete="new-password" spellcheck="false" ${keyMode==='new'&&keyRequired?'required':''}></label></div><div ${keyMode==='existing'?'':'hidden'}><label class="field" for="model-key-ref"><span>已保存密钥${formsQuestion('model-key-ref','已保存密钥','仅列出用途为模型服务、且获准地址与当前服务相同的可用版本。')}</span><select id="model-key-ref" ${keyMode==='existing'&&keyRequired?'required':''}><option value="" ${!currentAvailable?'selected':''}>${selected&&!currentAvailable?'当前引用不可用，请重新选择':'选择密钥版本'}</option>${keyOptions}</select></label></div></section><details id="model-settings" class="advanced-config" ${advancedOpen?'open':''}><summary>更多设置${formsQuestion('model-settings','更多设置','厂商预设已填写服务地址；使用代理或私有部署时在这里调整。生成参数在完整配置 代码配置 的 parameters 中编辑。')}</summary><div class="form-grid">${formsField('protocol','接口协议',formsAssetValue('model','protocol',value),{options:[['chat-completions','Chat Completions']]})}${formsField('timeout','单次超时（秒）',formsAssetValue('model','timeout',value),{type:'number',min:1,max:600})}${formsField('status','配置状态',value.status??lastSaved?.status,{options:[['DRAFT','草稿'],['AVAILABLE','可用'],['DISABLED','已停用']]})}</div></details><details class="advanced-config"><summary>模型计价${formsQuestion('model-pricing','模型计价','从服务商价格说明填写，每百万文字用量的输入和输出单价。未知请留空；填写后才可设置可靠的费用控制。')}</summary><div class="form-grid">${formsField('pricing.currency','计费币种',value.pricing?.currency,{options:[['','未配置'],['CNY','人民币'],['USD','美元']]})}${formsField('pricing.inputPerMillion','每百万输入用量单价',value.pricing?.inputPerMillion,{type:'number',min:0,step:0.0001})}${formsField('pricing.outputPerMillion','每百万输出用量单价',value.pricing?.outputPerMillion,{type:'number',min:0,step:0.0001})}</div></details>`;
  }
  function detachOldKey(value){delete value.credentialRef;secret='';pendingKey=null;keyMode=workbenchAdmin?'new':'existing';}
  function bind(value){
    $('#asset-id').oninput=event=>{id=event.target.value;updateActions();};
    $('#model-settings').ontoggle=event=>{advancedOpen=event.target.open;};
    $('#model-provider').onchange=event=>{const preset=providerFor(event.target.value),next=formsClone(editor.value),oldOrigin=formsModelOrigin(next.baseUrl);delete next.pricing;providerId=preset.id;next.provider=preset.id;next.baseUrl=preset.baseUrl||'';next.protocol=preset.protocol||'chat-completions';next.model=preset.models?.[0]?.id||'';next.parameters=formsClone(preset.parameters||{});if(oldOrigin!==formsModelOrigin(next.baseUrl))detachOldKey(next);activeOrigin=formsModelOrigin(next.baseUrl);if(preset.id==='custom')advancedOpen=true;editor.replace(next);updateActions();};
    $('#model-choice').onchange=event=>{const next=formsClone(editor.value);next.model=event.target.value==='__custom_model__'?'':event.target.value;delete next.pricing;editor.replace(next);if(event.target.value==='__custom_model__')$('#field-model')?.focus();};
    $('#model-key-mode').onchange=event=>{keyMode=event.target.value;secret='';pendingKey=null;editor.patch('credentialRef',undefined);editor.show();updateActions();};
    $('#model-secret').value=secret;$('#model-secret').oninput=event=>{secret=event.target.value;pendingKey=null;updateActions();};
    $('#model-key-ref').onchange=event=>{secret='';pendingKey=null;const selected=event.target.value?JSON.parse(event.target.value):undefined;const previous=editor.value.credentialRef;editor.patch('credentialRef',selected?{...(previous||{}),...selected}:undefined);updateActions();};
    $('#field-baseUrl').addEventListener('change',()=>{const next=formsClone(editor.value),origin=formsModelOrigin(next.baseUrl);if(origin!==activeOrigin){delete next.pricing;detachOldKey(next);activeOrigin=origin;}providerId=infer(next);editor.replace(next);});
    $('#field-status').addEventListener('change',()=>editor.show());
    if(formsDialogBusy)$('#asset-fields').querySelectorAll('input,select,textarea,button').forEach(control=>{control._formsWasDisabled=control.disabled;control.disabled=true;});
  }
  editor=formsEditor({fields:'#asset-fields',advanced:'#asset-config',error:'#asset-error',initial:config,render,afterPaint:bind,afterPatch:updateActions,normalize:(parsed,previous)=>{const next=formsClone(parsed),originChanged=formsModelOrigin(next.baseUrl)!==formsModelOrigin(previous.baseUrl);if((originChanged||next.model!==previous.model)&&JSON.stringify(next.pricing)===JSON.stringify(previous.pricing))delete next.pricing;if(originChanged&&sameRef(next.credentialRef,previous.credentialRef))delete next.credentialRef;if(originChanged||!sameRef(next.credentialRef,previous.credentialRef)){secret='';pendingKey=null;keyMode=next.credentialRef||!workbenchAdmin?'existing':'new';}activeOrigin=formsModelOrigin(next.baseUrl);providerId=infer(next);return next;}});
  $('#asset-kind').onchange=event=>{secret='';pendingKey=null;assetDialog({kind:event.target.value});};
  function rememberKey(record){const reference={id:record.id||record.credentialId,version:String(record.version)};if(!reference.id||!record.version)throw new Error('未取得密钥保存结果，请刷新凭据列表确认后再试。');if(!credentialRecords.some(c=>sameRef(c,reference)))credentialRecords.push(record);secret='';pendingKey=null;keyMode='existing';editor.patch('credentialRef',reference);editor.show();marker.textContent='密钥已保存，请继续保存模型配置。';return reference;}
  async function findPendingKey(){ensureCurrent();const records=await api('/api/admin/credentials');ensureCurrent();return records.find(record=>record.creationRequestId===pendingKey?.requestId&&formsModelKeyMatches(record,editor.value));}
  async function saveModel(){
    ensureCurrent();formsClearError($('#asset-error'));const value=editor.read();id=$('#asset-id').value.trim();
    if(!/^[A-Za-z0-9][A-Za-z0-9_.:@-]{0,199}$/.test(id))throw new Error('配置编号须以英文或数字开头，最多 200 个字符，不含空格。');
    if(!String(value.name||'').trim())throw new Error('请填写配置名称。');
    if(!String(value.model||'').trim())throw new Error('请选择模型或填写自定义模型代码。');
    const origin=formsModelOrigin(value.baseUrl);if(!origin){advancedOpen=true;$('#model-settings').open=true;throw new Error('请在基础信息填写完整的模型服务地址，不要包含账号、查询参数或片段。');}
    const isDraft=String(value.status||'DRAFT').toUpperCase()==='DRAFT';
    if(keyMode==='new'&&(secret||pendingKey||!isDraft)){
      if(!secret&&!pendingKey)throw new Error('请填写 API 密钥，或选择一个已保存密钥。');
      if(pendingKey){const recovered=await findPendingKey();if(recovered)rememberKey(recovered);}
      if(keyMode==='new'){
        if(!pendingKey)pendingKey={id:id.slice(0,160)+'-key-'+formsModelNonce().slice(0,20),requestId:formsModelNonce()};
        try{const record=await api('/api/admin/credentials','POST',{id:pendingKey.id,secret,metadata:{purpose:'model',allowedTarget:origin,expiryKnown:false,status:'CONFIGURED',issuer:providerFor(providerId).label,creationRequestId:pendingKey.requestId,sourceModelId:id}});ensureCurrent();rememberKey(record);}
        catch(error){let recovered;try{recovered=await findPendingKey();}catch(_){throw new Error('密钥保存结果尚未确认。请保持此窗口，恢复连接后再次保存。');}if(recovered)rememberKey(recovered);else throw error;}
      }
    }
    const finalConfig=editor.read(),reference=finalConfig.credentialRef;
    const credential=credentialRecords.find(record=>sameRef({id:record.id||record.credentialId,version:record.version},reference));
    if((workbenchAdmin&&(!credential||!formsModelKeyMatches(credential,finalConfig)||!usable(credential)))||(!workbenchAdmin&&(!reference?.id||!reference?.version))){
      if(!isDraft)throw new Error('请选择与当前模型服务地址匹配的可用密钥。');
      delete finalConfig.credentialRef;editor.replace(finalConfig);
    }
    try{ensureCurrent();const result=await api('/api/admin/assets/model','POST',{id,config:finalConfig});ensureCurrent();lastSaved=result;}
    catch(error){if(keyMode==='existing'&&reference)marker.textContent='密钥引用已保留。请修正配置后再次保存模型。';throw error;}
    lastSavedConfig=JSON.stringify(finalConfig);pendingKey=null;secret='';marker.textContent='模型已保存 · v'+lastSaved.version;editor.show();updateActions();await reload();return lastSaved;
  }
  function restoreModelForm(){if(!isCurrent())return;const problem=$('#asset-error'),message=problem&&!problem.hidden?problem.textContent:'';if(editor.valid)editor.show();updateActions();if(message){problem.hidden=false;problem.textContent=message;problem.setAttribute('role','alert');}}
  $('#asset-save').onclick=async()=>{await formsSubmit($('#asset-save'),'正在保存…',async()=>{await saveModel();toast('模型已保存');},{modal:true,error:'#asset-error'});restoreModelForm();};
  $('#model-test').onclick=async()=>{await formsSubmit($('#model-test'),'正在测试…',async()=>{
    formsClearError($('#asset-error'));const value=editor.read(),key=credentialRecords.find(record=>sameRef({id:record.id||record.credentialId,version:record.version},value.credentialRef));
    if(!secret.trim()&&!pendingKey&&(workbenchAdmin?(!key||!formsModelKeyMatches(key,value)||!usable(key)):(!value.credentialRef?.id||!value.credentialRef?.version)))throw new Error('请先填写 API 密钥，或选择与当前模型服务匹配的已保存密钥。');
    if(modelChanged())await saveModel();
    const output=$('#model-test-result');output.hidden=false;output.textContent='正在验证模型响应…';
    if(typeof checkSavedAsset!=='function')throw new Error('测试功能尚未加载，请刷新页面后重试。');
    const result=await checkSavedAsset({kind:'model',id:lastSaved.id,version:lastSaved.version},{},isCurrent);if(!isCurrent())return;
    output.textContent=result.message;testRunId=result.runId;
    if(testRunId){const link=document.createElement('button');link.type='button';link.textContent='查看检测记录';link.onclick=()=>{formsDialogBusy=false;closeDialog();current='runs';selectedRun=testRunId;reload();};output.append(document.createTextNode(' '),link);}
  },{modal:true,error:'#asset-error'});restoreModelForm();};
}

function assetDialog(ref) {
  let kind=ref?.kind||'agent';
  if(kind==='model'){modelAssetDialog(ref);return;}
  const saved=ref?formsAssets(kind).find(a=>a.id===ref.id&&String(a.version)===String(ref.version)):null;
  const drafts={};let editor;
  const initial=formsClone(saved?.config||templates[kind]);
  if(kind==='skill'&&initial.package?.entry)initial.entry=initial.package.entry;
  if(saved?.status)initial.status=saved.status;
  dialog(`<header class="dialog-head"><h2>${saved?'保存资源新版本':'新增资源'}</h2>${saved?'<p class="muted">当前配置 v'+esc(saved.version)+'</p>':''}</header><div class="form-grid"><label class="field" for="asset-kind"><span>资源类型</span><select id="asset-kind" ${saved?'disabled':''}>${formsOptions(Object.entries(kindNames),kind)}</select></label><label class="field" for="asset-id"><span>稳定编号<span class="required"> *</span></span><input id="asset-id" value="${esc(saved?.id||'')}" ${saved?'readonly':''} required placeholder="例如 review-agent" autocomplete="off"></label></div><div id="asset-package-row"><label class="field" for="asset-path"><span>导入包目录</span><input id="asset-path" placeholder="选择本机已有包目录，例如 F:\\…\\package" autocomplete="off"></label></div><div id="asset-fields"></div>${formsAdvanced('asset-config')}<p id="asset-error" class="form-error" role="alert" hidden></p>${formsDialogFooter('asset-save','保存新版本')}`);
  function render(config) {
    const field=(path,label,options={})=>formsField(path,label,formsAssetValue(kind,path,config),{helpContext:kind,...options});
    let body=`<section class="form-section"><h3>基础设置</h3>${field('name',['skill','tool'].includes(kind)?'工具调用名（英文）':'名称',{required:true})}</section><details class="advanced-config"><summary>更多设置：显示名称与状态</summary><div class="form-grid">${field('displayName','显示名称（可选）')}${field('status','新版本状态',{options:[['DRAFT','草稿'],['AVAILABLE','可用'],['DISABLED','已停用']]})}</div></details>`;
    if(kind==='model')body+=`<section class="form-section"><div class="section-head"><h3>模型服务</h3></div><div class="form-grid">${field('baseUrl','服务地址',{type:'url',placeholder:'https://provider.example/v1'})}${field('model','模型代码（服务方提供）',{placeholder:'填写服务商提供的模型名称'})}${field('provider','服务商（可选）')}${field('protocol','接口协议',{options:[['chat-completions','Chat Completions']]})}${formsReference('credentialRef','模型凭据','credential',config.credentialRef,{purpose:'model'})}${field('timeout','单次超时（秒）',{type:'number',min:1,max:600})}${field('parameters.temperature','温度',{type:'number',min:0,max:2,step:0.1})}${field(config.parameters?.max_completion_tokens!==undefined?'parameters.max_completion_tokens':'parameters.max_tokens','最大输出量',{type:'number',min:1,step:1})}</div></section>`;
    if(kind==='network')body+=`<section class="form-section"><h3>内外网路由</h3><p class="muted">内部来源明确直连；外部来源必须经过登记代理，没有代理时拒绝请求。来源列表在高级配置中以 internalOrigins 和 externalOrigins 数组填写；只接受协议、主机与端口。</p><div class="form-grid">${field('proxyUrl','出站代理地址',{type:'url',placeholder:'http://proxy-host:3128'})}${formsReference('proxyCredentialRef','代理认证（独立用途）','credential',config.proxyCredentialRef,{purpose:'proxy'})}${field('caRef','企业CA来源引用（可选）')}${field('caFile','企业CA服务器文件（可选）')}</div></section>`;
    if(kind==='connection')body+=`${formsReference('networkProfileRef','固定网络策略','network',config.networkProfileRef)}`;
    if(kind==='connection')body+=`<section class="form-section"><div class="section-head"><h3>业务服务</h3></div><div class="form-grid">${field('baseUrl','服务地址',{type:'url',placeholder:'https://service.example/api/business/v1'})}${formsReference('credentialRef','业务取数凭据','credential',config.credentialRef,{purpose:'business'})}${field('businessSystemId','业务系统编号')}${field('environment','环境')}</div></section>`;
    if(kind==='tool')body+=`<section class="form-section"><div class="section-head"><h3>请求设置</h3></div>${field('description','工具用途',{multiline:true,rows:2})}<div class="form-grid">${formsReference('connection','业务连接','connection',config.connection,{optional:false})}${field('method','请求方法',{options:['GET','HEAD','POST']})}${field('path','接口路径',{placeholder:'/applications/{applicationId}/input'})}${field('timeout','单次超时（秒）',{type:'number',min:1,max:600})}${field('readOnly','只读工具',{type:'checkbox'})}${field('businessInput','核对业务归属与修订号',{type:'checkbox'})}</div></section>`;
    if(kind==='tool')body+=`<div class="field"><span id="tool-address-label">请求地址预览</span><output id="tool-address-preview" class="code" aria-labelledby="tool-address-label" aria-live="polite">${esc(formsToolAddress(config))}</output></div>`;
    if(kind==='agent')body+=`<section class="form-section"><div class="section-head"><h3>模型与指令</h3></div>${formsReference('model','固定模型配置','model',config.model,{optional:false})}${field('systemPrompt','数字员工指令',{multiline:true,rows:4})}</section><section class="form-section">${formsBindings('skills','关联 工作技能','skill',config.skills)}${formsBindings('tools','关联 API 工具','tool',config.tools)}</section><details class="advanced-config"><summary>更多设置：运行限制</summary><div class="form-grid">${field('limits.maxRounds','最多模型轮数',{type:'number',min:1,max:100})}${field('limits.maxToolCalls','最多工具调用',{type:'number',min:1,max:1000})}${field('limits.totalSeconds','总运行时限（秒）',{type:'number',min:1,max:3600})}</div></details>`;
    if(kind==='skill')body+=`<section class="form-section"><div class="section-head"><h3>脚本与关联配置</h3></div><div class="form-grid">${field('adapter','执行适配器',{options:[['','随导入包自动识别'],['trusted-python-v1','可信 Python 脚本'],['bank-acceptance-v1.5.3','银承报告（受控脚本）']]})}${formsField('entry','Python 入口',config.package?.entry||config.entry,{placeholder:'留空，自动识别包内入口'})}${formsReference('connection','业务连接（可选）','connection',config.connection)}${field('timeout','执行时限（秒）',{type:'number',min:1,max:600})}${field('layout','输出布局',{options:[['run','每次执行独立目录'],['flat','平铺目录，文件名加执行前缀']]})}${field('trusted','已核验并信任此脚本包',{type:'checkbox'})}${field('ontologyMode','业务规则关联',{options:[['','随导入包自动识别'],['none','不关联业务规则'],['pinned','固定关联一个版本']]})}</div><div data-visible-path="ontologyMode" data-visible-value="pinned" ${config.ontologyMode!=='pinned'?'hidden':''}>${formsReference('ontologyBinding','固定业务规则版本','ontology',config.ontologyBinding,{optional:false})}<div class="form-grid">${field('ontologyBinding.executionMode','业务规则使用方式',{options:[['script','工作技能 脚本判定'],['rules','执行已支持规则，再运行脚本']]})}${field('allowIncompatibleDiagnostic','允许受限诊断',{type:'checkbox'})}</div></div></section>`;
    if(kind==='ontology'){const rules=Array.isArray(config.rules)?config.rules:[],functions=Array.isArray(config.functions)?config.functions:[];body+=`<section class="form-section"><div class="section-head"><h3>规则与实现</h3></div><div class="settings-summary"><span>${esc(rules.length)} 条已保存规则</span><span>${esc(functions.length)} 项函数声明</span>${config.package?.internalVersion?'<span>包内版本 '+esc(config.package.internalVersion)+'</span>':''}</div></section>`;}
    if(kind==='ontology')body+=formsOntologySupport(config);
    if(kind==='agent'){
      const choices=(path,refs,assetKind)=>`<fieldset class="binding-group"><legend>${assetKind==='skill'?'必须完成的工作技能':'必须完成的接口工具'}</legend>${(refs||[]).filter(ref=>ref.enabled!==false).map(ref=>{const asset=formsAssets(assetKind).find(item=>item.id===ref.id&&String(item.version)===String(ref.version));return `<label class="selection-row"><input type="checkbox" data-draft-string-list="${path}" value="${esc(ref.id)}" ${(formsGet(config,path)||[]).includes(ref.id)?'checked':''}><span>${esc(asset?formsName(asset):ref.id)}</span></label>`;}).join('')||'<span class="muted">先选择要关联的能力。</span>'}</fieldset>`;
      body+=`<details class="advanced-config"><summary>完成条件与用量限制${formsQuestion('completion-policy','完成条件','仅勾选本场景必须完成的能力。未完成所选能力或未生成要求的报告时，结果显示为部分完成。规则和函数可在完整配置中按编号指定。')}</summary>${choices('completionPolicy.requiredSkills',config.skills,'skill')}${choices('completionPolicy.requiredTools',config.tools,'tool')}<div class="form-grid">${field('completionPolicy.reports.minimum','至少生成几个文件',{type:'number',min:0,max:100})}${field('completionPolicy.reports.types.html','HTML报告至少几个',{type:'number',min:0,max:100})}${field('completionPolicy.reports.types.pdf','PDF报告至少几个',{type:'number',min:0,max:100})}${field('limits.maxTotalTokens','单次总用量上限（文字用量）',{type:'number',min:1,max:2000000})}${field('limits.maxEstimatedCost','单次费用上限',{type:'number',min:0,step:0.01})}${field('limits.maxEventCount','最多保存几条过程记录',{type:'number',min:20,max:100000})}${field('limits.maxEventBytes','过程记录总大小（字节）',{type:'number',min:4096})}${field('limits.maxArtifactCount','最多保存几个文件',{type:'number',min:1,max:1000})}${field('limits.maxArtifactBytes','文件总大小（字节）',{type:'number',min:1024})}</div></details>`;
    }
    return body;
  }
  function create(value){editor=formsEditor({fields:'#asset-fields',advanced:'#asset-config',error:'#asset-error',initial:value,render,afterPatch:config=>{const preview=$('#tool-address-preview');if(kind==='tool'&&preview)preview.textContent=formsToolAddress(config);},normalize:(parsed,previous)=>{if(kind!=='skill'||!parsed.package)return parsed;const value=formsClone(parsed),topChanged=value.entry!==previous.entry,packageChanged=value.package.entry!==previous.package?.entry;if(topChanged&&!packageChanged)value.package.entry=value.entry;else if(packageChanged&&!topChanged)value.entry=value.package.entry;else if(value.entry!==undefined&&value.package.entry!==undefined&&value.entry!==value.package.entry)throw new Error('入口配置不一致，请将 entry 与 package.entry 设为同一路径。');return value;}});$('#asset-package-row').hidden=!['skill','ontology'].includes(kind);}
  create(initial);
  $('#asset-kind').onchange=event=>{try{drafts[kind]=editor.read();kind=event.target.value;if(kind==='model'){modelAssetDialog({kind});return;}create(drafts[kind]||templates[kind]);formsClearError($('#asset-error'));}catch(e){event.target.value=kind;formsError($('#asset-error'),e,$('#asset-config'));}};
  $('#asset-save').onclick=()=>formsSubmit($('#asset-save'),'正在保存…',async()=>{
    formsClearError($('#asset-error'));
    const config=editor.read(),id=$('#asset-id').value.trim();
    if(kind==='skill'){if(!config.adapter)delete config.adapter;if(!config.ontologyMode)delete config.ontologyMode;}
    if(kind==='skill'&&!String(config.entry||'').trim()){delete config.entry;if(config.package&&!String(config.package.entry||'').trim())delete config.package.entry;}
    if(!id)throw new Error('请填写稳定编号，后续版本会沿用这个编号。');
    const result=await api('/api/admin/assets/'+kind,'POST',{id,path:['skill','ontology'].includes(kind)?$('#asset-path').value.trim()||undefined:undefined,config});
    formsDialogBusy=false;closeDialog();toast('资源新版本已保存');await reload();
    const validation=result.config?.bindingValidation;
    if(validation){const gaps=validation.gaps||[];dialog(`<header class="dialog-head"><h2>${validation.compatible?'业务规则关联已核对':'业务规则关联存在差异'}</h2><p>${esc(formsName(result))} · 配置 v${esc(result.version)}</p></header><p>${validation.compatible?'已保存本次固定关联。真实执行范围以规则与函数支持清单为准。':'新版本已保存。请处理下列差异，或使用明确编号的受限诊断。'}</p>${gaps.length?'<ul class="validation-list">'+gaps.map(g=>'<li>'+esc(g.code==='RULE_SET_MISMATCH'?`工作技能 声明 ${g.skillRuleCount} 条、业务规则 ${g.ontologyRuleCount} 条；业务规则缺少 ${(g.missingInOntology||[]).join('、')||'无'}。`:g.code==='PACKAGE_REQUIRES_ONTOLOGY'?'原包声明业务规则关联配置，不能仅通过关闭关联解除。':g.code==='ONTOLOGY_DEPENDENCY_UNAVAILABLE'?'固定业务规则版本不可取得，请核对编号和版本。':g.code==='PACKAGE_ONTOLOGY_VERSION_CONFLICT'?'包内声明与所选业务规则版本不一致。':'请展开逐项结果核对 '+g.code)+'</li>').join('')+'</ul>':''}<details class="advanced-config"><summary>查看逐项校验结果</summary><pre class="code">${pretty(validation)}</pre></details><div class="dialog-actions"><button type="button" data-wb-action="close-dialog">关闭</button></div>`);}
  },{modal:true,error:'#asset-error'});
}

function credentialDialog(existing) {
  const record=existing&&typeof existing==='object'?existing:null;
  const metadata=record?formsClone(record):{purpose:'business',businessSystemId:'TEST_ONLY',environment:'TEST_ONLY',issuer:'人工录入，待签发方核验',scope:{declared:[],verified:false},expiryKnown:false};
  ['id','credentialId','version','maskedValue','secretStorageRef','supersedes','createdAt','updatedAt','lastUsedAt'].forEach(k=>delete metadata[k]);
  metadata.status='CONFIGURED';
  const expiry=record?.expiryKnown&&record?.expiresAt?new Date(record.expiresAt):null;
  const localExpiry=expiry&&!Number.isNaN(expiry.valueOf())?`${expiry.getFullYear()}-${String(expiry.getMonth()+1).padStart(2,'0')}-${String(expiry.getDate()).padStart(2,'0')}T${String(expiry.getHours()).padStart(2,'0')}:${String(expiry.getMinutes()).padStart(2,'0')}`:'';
  dialog(`<header class="dialog-head"><h2>录入凭据新版本</h2></header><div class="form-grid"><label class="field" for="cred-id"><span>凭据编号<span class="required"> *</span></span><input id="cred-id" value="${esc(record?.id||record?.credentialId||'')}" ${record?'readonly':''} autocomplete="off" required></label><label class="field" for="cred-purpose"><span>用途</span><select id="cred-purpose">${formsOptions([['business','业务取数 Token'],['model','模型服务密钥'],['platform','平台入站访问凭据'],['proxy','出网代理认证']],metadata.purpose)}</select></label><label class="field" for="cred-system"><span>业务系统编号</span><input id="cred-system" value="${esc(metadata.businessSystemId||'')}"></label><label class="field" for="cred-env"><span>环境</span><input id="cred-env" value="${esc(metadata.environment||'')}"></label></div><label class="field" for="cred-target"><span>获准服务地址</span><textarea id="cred-target" rows="2" placeholder="https://service.example">${esc(Array.isArray(metadata.allowedTarget)?metadata.allowedTarget.join('\n'):metadata.allowedTarget||'')}</textarea></label><label class="field" for="cred-secret"><span>新凭据值<span class="required"> *</span></span><input id="cred-secret" type="password" autocomplete="new-password" required></label><label class="field" for="cred-expiry"><span>已知过期时间</span><input id="cred-expiry" type="datetime-local" value="${esc(localExpiry)}"></label><p id="cred-error" class="form-error" role="alert" hidden></p>${formsDialogFooter('cred-save','保存凭据')}`);
  $('#cred-save').onclick=()=>formsSubmit($('#cred-save'),'正在保存…',async()=>{
    const id=$('#cred-id').value.trim(),secret=$('#cred-secret').value;
    if(!id||!secret)throw new Error('请填写凭据编号和新的凭据值。');
    const targets=$('#cred-target').value.split(/\r?\n/).map(v=>v.trim()).filter(Boolean);
    if(!targets.length)throw new Error('请填写此凭据获准访问的服务地址。');
    targets.forEach(target=>{let parsed;try{parsed=new URL(target);}catch(_){throw new Error('服务地址不完整，请填写 http:// 或 https:// 开头的地址。');}if(!['http:','https:'].includes(parsed.protocol)||parsed.username||parsed.password||parsed.search||parsed.hash)throw new Error('服务地址不能包含账号、密码、查询参数或片段。');});
    const rawExpiry=$('#cred-expiry').value,instant=rawExpiry?new Date(rawExpiry):null;
    if(instant&&Number.isNaN(instant.valueOf()))throw new Error('过期时间无效，请重新选择。');
    await api('/api/admin/credentials','POST',{id,secret,metadata:{...metadata,purpose:$('#cred-purpose').value,businessSystemId:$('#cred-system').value.trim(),environment:$('#cred-env').value.trim(),allowedTarget:targets.length===1?targets[0]:targets,expiryKnown:!!instant,expiresAt:instant?instant.toISOString():null}});
    $('#cred-secret').value='';formsDialogBusy=false;closeDialog();toast('凭据新版本已保存');await reload();
  },{modal:true,error:'#cred-error'});
}

function runDialog() {
  const agents=formsAssets('agent').filter(a=>a.status==='AVAILABLE');
  dialog(`<header class="dialog-head"><h2>发起数字员工运行</h2></header><label class="field" for="run-agent"><span>数字员工与固定版本</span><select id="run-agent">${agents.map(a=>`<option value="${esc(a.id)}|${esc(a.version)}">${esc(formsName(a))} · ${esc(a.id)} · v${esc(a.version)}</option>`).join('')}</select></label>${agents.length?'':'<p class="empty">尚无可用数字员工。请先在资源页配置关联配置并启用一个版本。</p>'}<label class="field" for="run-question"><span>本次请求</span><textarea id="run-question" rows="5" placeholder="描述本次要完成的任务；业务审查请写明请求编号、客户 ID、申请 ID 和修订号。"></textarea></label><p id="run-error" class="form-error" role="alert" hidden></p>${formsDialogFooter('run-start','开始执行')}`);
  $('#run-start').disabled=!agents.length;
  $('#run-start').onclick=()=>formsSubmit($('#run-start'),'正在建立运行…',async()=>{
    const [agent,version]=$('#run-agent').value.split('|'),question=$('#run-question').value.trim();
    if(!agent)throw new Error('请先选择一个可用数字员工。');if(!question)throw new Error('请填写本次请求。');
    const result=await api('/api/admin/runs','POST',{agent,version,question});formsDialogBusy=false;closeDialog();current='runs';selectedRun=result.runId;await reload();
  },{modal:true,error:'#run-error'});
}

function runOptions() {
  return (overview.runs||[]).map(r=>{const question=String(r.request?.question||r.request?.debugKind&&('单项调试 · '+(kindNames[r.request.debugKind]||r.request.debugKind))||'未提供请求');return `<option value="${esc(r.runId)}">${esc(question.slice(0,28))} · ${esc(r.runId.slice(0,12))}… · ${esc(states[r.status]||r.status)}</option>`;}).join('');
}
function renderDebug() {
  $('#content').innerHTML=`<div class="settings-layout"><section class="panel"><header class="section-head"><div><h2>单项调试</h2><p class="muted">选择固定版本，填写本次输入。</p></div></header><div class="form-grid"><label class="field" for="debug-kind"><span>能力类型</span><select id="debug-kind">${formsOptions(['model','tool','skill','ontology','agent'].map(k=>[k,kindNames[k]]),'model')}</select></label><label class="field" for="debug-asset"><span>资源与版本</span><select id="debug-asset"></select></label></div><div id="debug-fields"></div>${formsAdvanced('debug-input','高级输入（代码配置）','与上方字段同步。仅提交本次输入，不使用历史聊天补齐业务事实。')}<p class="form-note" id="debug-action-note">执行会调用所选能力。</p><p id="debug-error" class="form-error" role="alert" hidden></p><button type="button" class="primary" id="debug-start">执行本次调试</button></section><section class="panel"><header class="section-head"><div><h2>比较两次运行</h2><p class="muted">核对变化因素、结果和未对齐条件。</p></div></header><div class="form-grid"><label class="field" for="compare-left"><span>原任务</span><select id="compare-left">${runOptions()}</select></label><label class="field" for="compare-right"><span>对照运行</span><select id="compare-right">${runOptions()}</select></label></div><button type="button" id="compare-start">查看差异</button><p id="compare-error" class="form-error" role="alert" hidden></p><div id="comparison" class="section">${(overview.runs||[]).length<2?'<p class="empty">至少保存两次运行后，可在这里比较。</p>':'<p class="muted">选择两次不同运行后查看对照结果。</p>'}</div></section></div>`;
  const drafts={};let editor=null,lastKey='';
  function fillAssets(){const kind=$('#debug-kind').value;$('#debug-asset').innerHTML=formsAssets(kind).map(a=>`<option value="${esc(a.id)}|${esc(a.version)}">${esc(formsName(a))} · ${esc(a.id)} · v${esc(a.version)} · ${esc(states[a.status]||a.status)}</option>`).join('');fillInputs();}
  function fillInputs(){
    if(editor&&lastKey){try{drafts[lastKey]=editor.read();}catch(_){drafts[lastKey]=formsClone(editor.value);}}
    const kind=$('#debug-kind').value,[id,version]=($('#debug-asset').value||'').split('|'),asset=formsAssets(kind).find(a=>a.id===id&&String(a.version)===version);
    lastKey=kind+'|'+id+'|'+version;
    const defaults=kind==='model'?{probe:'generation',question:'请回复一条简短的联调测试消息。'}:kind==='agent'?{question:''}:kind==='ontology'?{facts:{}}:formsInputDefaults(asset?.config?.inputSchema||{});
    editor=formsEditor({fields:'#debug-fields',advanced:'#debug-input',error:'#debug-error',initial:drafts[lastKey]||defaults,render:value=>{
      if(!asset)return '<p class="empty">尚无这类资源。请先导入或保存一个版本。</p>';
      if(kind==='model')return `<div class="form-grid">${formsField('probe','检测内容',value.probe,{options:[['generation','基本生成'],['tool_call','工具调用'],['reasoning','可见推理摘要'],['connection','连接检测']]})}</div>${formsField('question','本次测试消息',value.question,{helpContext:'debug-model',multiline:true,rows:4})}`;
      if(kind==='agent')return formsField('question','本次请求',value.question,{multiline:true,rows:5});
      if(kind==='ontology'){const rules=asset.config?.rules||[],functions=asset.config?.functions||[];return `<div class="form-grid">${formsField('ruleId','检查规则',value.ruleId||'',{options:[['','全部已配置规则'],...rules.map(r=>[r.ruleId||r.id||r.code,(r.ruleId||r.id||r.code)+' · '+(r.name||'')])]})}${formsField('functionId','或单独计算函数',value.functionId||'',{options:[['','按规则需要调用'],...functions.map(f=>[f.functionId||f.id,(f.functionId||f.id)+' · '+(f.name||'')])]})}</div>${formsQuestion('ontology-debug-facts','填写业务事实','展开高级输入，在 facts 对象中填写本次数据。字段路径以该业务规则的函数输入映射为准；缺少的数据会明确列出，不从历史资料补齐。')}`;}
      const schema=asset.config?.inputSchema||{},properties=schema.properties||{},required=schema.required||[];
      const rows=Object.entries(properties).filter(([,p])=>p&&['string','number','integer','boolean'].includes(p.type));
      return (rows.length?'<div class="form-grid">'+rows.map(([key,p])=>formsField(key,p.title||key,value[key],{...(p.type==='boolean'?{options:(p.enum||[true,false]).map(v=>[v,v?'是':'否']),valueType:'boolean',required:required.includes(key)}:p.enum?{options:p.enum,required:required.includes(key)}:{type:['number','integer'].includes(p.type)?'number':'text',step:p.type==='integer'?1:'any',required:required.includes(key)})})).join('')+'</div>':'<p class="empty">请在高级输入中填写本次参数。</p>')+(Object.values(properties).some(p=>['object','array'].includes(p?.type))?'':'');
    },afterPaint:()=>{if(kind!=='ontology')return;for(const [key,other] of [['ruleId','functionId'],['functionId','ruleId']]){const control=$('#field-'+key),otherControl=$('#field-'+other);if(control)control.addEventListener('change',()=>{if(!control.value)return;editor.patch(other,undefined);if(otherControl)otherControl.value='';});}}});
    $('#debug-start').disabled=!asset;$('#debug-action-note').textContent=kind==='model'?'执行会调用模型服务。':kind==='ontology'?'计算本次选择的规则或函数。':'执行会调用所选能力。';
  }
  fillAssets();$('#debug-kind').onchange=fillAssets;$('#debug-asset').onchange=fillInputs;
  $('#debug-start').onclick=()=>formsSubmit($('#debug-start'),'正在执行调试…',async()=>{const [id,version]=($('#debug-asset').value||'').split('|');if(!id)throw new Error('请先选择一个资源版本。');formsClearError($('#debug-error'));const result=await api('/api/admin/debug','POST',{kind:$('#debug-kind').value,id,version,inputs:editor.read()});current='runs';selectedRun=result.runId;await reload();},{error:'#debug-error'});
  $('#compare-start').disabled=(overview.runs||[]).length<2;
  $('#compare-start').onclick=()=>formsSubmit($('#compare-start'),'正在读取对照…',async()=>{formsClearError($('#compare-error'));const left=$('#compare-left').value,right=$('#compare-right').value;if(!left||!right||left===right)throw new Error('请选择两次不同的运行。');const result=await api('/api/admin/compare?left='+encodeURIComponent(left)+'&right='+encodeURIComponent(right));const factors=result.changedFactors||[];$('#comparison').innerHTML=`<div class="section-head"><h3>${factors.length?'发现 '+esc(factors.length)+' 项配置或输入变化':'配置与输入未发现变化'}</h3></div><div class="settings-summary"><span>原任务：${esc(states[result.status?.left]||result.status?.left||'未提供')}</span><span>对照运行：${esc(states[result.status?.right]||result.status?.right||'未提供')}</span></div>${factors.length?'<div class="table-wrap"><table class="data-table"><thead><tr><th>变化位置</th><th>原值</th><th>对照值</th></tr></thead><tbody>'+factors.map(f=>'<tr><td><code>'+esc(f.path)+'</code></td><td>'+esc(typeof f.left==='object'?JSON.stringify(f.left):f.left??'—')+'</td><td>'+esc(typeof f.right==='object'?JSON.stringify(f.right):f.right??'—')+'</td></tr>').join('')+'</tbody></table></div>':''}<h3>未对齐条件</h3><ul>${(result.comparisonGaps||[]).map(g=>'<li>'+esc(g)+'</li>').join('')}</ul><details class="advanced-config"><summary>完整结果、轨迹与产物对照</summary><pre class="code">${pretty(result)}</pre></details>`;},{error:'#compare-error'});
  formsGuide($('#content'));
  const preset=window.mvpDebugPreset;
  if(preset){delete window.mvpDebugPreset;if(['model','tool','skill','ontology','agent'].includes(preset.kind)){$('#debug-kind').value=preset.kind;fillAssets();const key=preset.id+'|'+String(preset.version);if([...$('#debug-asset').options].some(option=>option.value===key)){$('#debug-asset').value=key;fillInputs();}}}
}

async function replayDialog(id) {
  dialog('<header class="dialog-head"><h2>按原输入新建运行</h2><p class="muted">正在读取原任务的固定版本…</p></header><p id="replay-loading-error" class="form-error" hidden></p><div class="dialog-actions"><button data-wb-action="close-dialog">取消</button></div>');
  try {
    const original=await api('/api/admin/runs/'+encodeURIComponent(id));
    if(!$('#dialog').open)return;
    const binding=original.binding||{},groups={agent:binding.agent?[binding.agent]:[],model:binding.model?[binding.model]:[],skill:Object.values(binding.skills||{}),tool:Object.values(binding.tools||{}),ontology:Object.values(binding.ontologies||{})};
    dialog(`<header class="dialog-head"><h2>按原输入新建运行</h2><p class="muted">原任务保留，本次使用新运行编号。</p></header><label class="field" for="replay-mode"><span>执行方式</span><select id="replay-mode"><option value="isolated">隔离重放 · 复用已捕获输入</option><option value="live">实时重跑 · 重新调用外部服务</option></select></label><p class="form-note" id="replay-mode-note">不访问外部服务，使用原记录重新执行支持的本地步骤。</p><div class="form-grid"><label class="field" for="replay-kind"><span>本次变更</span><select id="replay-kind"><option value="">沿用原固定版本</option>${Object.entries(groups).filter(([,items])=>items.length).map(([k])=>`<option value="${k}">更换${kindNames[k]}版本</option>`).join('')}</select></label><label class="field" for="replay-asset" id="replay-asset-field" hidden><span>替换为固定版本</span><select id="replay-asset"></select></label></div>${formsAdvanced('replay-changes','高级变更（代码配置）','每次最多明确变更一个资源版本。关联关联配置随版本变化时，会在对照中列出。')}<p id="replay-error" class="form-error" role="alert" hidden></p>${formsDialogFooter('replay-start','建立并执行新运行')}`);
    $('#replay-changes').value='{}';
    const setChange=()=>{const kind=$('#replay-kind').value,value=$('#replay-asset').value;$('#replay-changes').value=kind&&value?JSON.stringify({[kind]:JSON.parse(value)},null,2):'{}';formsClearError($('#replay-error'));};
    function fillChange(){const kind=$('#replay-kind').value;$('#replay-asset-field').hidden=!kind;if(!kind){setChange();return;}const originalIds=new Set(groups[kind].map(a=>a.id)),options=formsAssets(kind).filter(a=>['agent','model'].includes(kind)||originalIds.has(a.id));$('#replay-asset').innerHTML=options.map(a=>`<option value="${esc(JSON.stringify({id:a.id,version:String(a.version)}))}">${esc(formsName(a))} · ${esc(a.id)} · v${esc(a.version)}</option>`).join('');setChange();}
    $('#replay-kind').onchange=fillChange;$('#replay-asset').onchange=setChange;
    $('#replay-changes').oninput=()=>{try{const changes=formsParse($('#replay-changes').value,'高级变更');const keys=Object.keys(changes);if(keys.length>1)throw new Error('一次只可变更一个资源版本。');if(keys.length===0){$('#replay-kind').value='';$('#replay-asset-field').hidden=true;}else if(groups[keys[0]]){const kind=keys[0];$('#replay-kind').value=kind;const selected=changes[kind];$('#replay-asset-field').hidden=false;const options=formsAssets(kind).filter(a=>['agent','model'].includes(kind)||groups[kind].some(b=>b.id===a.id));const key=JSON.stringify(selected);$('#replay-asset').innerHTML=options.map(a=>`<option value="${esc(JSON.stringify({id:a.id,version:String(a.version)}))}">${esc(formsName(a))} · ${esc(a.id)} · v${esc(a.version)}</option>`).join('');if(![...$('#replay-asset').options].some(o=>o.value===key))$('#replay-asset').insertAdjacentHTML('afterbegin',`<option value="${esc(key)}">${esc(selected?.id||'未指定')} · v${esc(selected?.version||'未固定')}（高级变更）</option>`);$('#replay-asset').value=key;}formsClearError($('#replay-error'));}catch(e){formsError($('#replay-error'),e);}};
    $('#replay-mode').onchange=()=>{$('#replay-mode-note').textContent=$('#replay-mode').value==='live'?'本次会重新调用模型和业务服务。':'不访问外部服务，使用原记录重新执行支持的本地步骤。';};
    $('#replay-start').onclick=()=>formsSubmit($('#replay-start'),'正在建立并执行…',async()=>{const changes=formsParse($('#replay-changes').value,'高级变更');if(Object.keys(changes).length>1)throw new Error('一次只可变更一个资源版本。');const result=await api('/api/admin/runs/'+encodeURIComponent(id)+'/replay','POST',{mode:$('#replay-mode').value,changes});formsDialogBusy=false;closeDialog();current='runs';selectedRun=result.runId;await reload();},{modal:true,error:'#replay-error'});
  } catch(e){formsError($('#replay-loading-error'),e);}
}

async function renderCallers() {
  if(!viewSession||current!=='callers')return;
  const authentication=viewSession,authenticationView=viewRequest;
  const callers=await api('/api/admin/callers');
  if(!viewSession||viewSession!==authentication||viewRequest!==authenticationView||current!=='callers')return;
  formsCallerRecords=callers;
  $('#content').innerHTML=`<header class="section-head"><div><h2>获授权业务调用方</h2><p class="muted">按业务系统分配数字员工与报告访问权限。</p></div><button type="button" class="primary" data-wb-action="add-caller" data-workbench-admin>登记调用方</button></header><section class="panel"><div class="table-wrap"><table class="data-table"><thead><tr><th>调用方 / 版本</th><th>系统与环境</th><th>获准能力</th><th>凭据引用</th><th>操作</th></tr></thead><tbody>${callers.map((c,index)=>`<tr><td><strong>${esc(c.config?.name||c.id)}</strong><div class="muted">${esc(c.id)} · v${esc(c.version)}</div>${badge(c.status)}</td><td>${esc(c.config?.businessSystemId||'—')}<div class="muted">${esc(c.config?.environment||'—')}</div></td><td>${esc((c.config?.agents||[]).join('、')||'未分配数字员工')}<div class="muted">${esc((c.config?.capabilities||[]).map(v=>({'agent:chat':'数字员工聊天','agent:chat/report':'报告下载','report:download':'报告下载'})[v]||v).join(' · ')||'未分配权限')}</div></td><td><code>${esc(c.config?.credentialRef?.id||'未配置')}</code><div class="muted">${c.config?.credentialRef?.version?'v'+esc(c.config.credentialRef.version):'未固定版本'}</div></td><td><button type="button" data-caller-index="${index}">查看 / 新版本</button></td></tr>`).join('')}</tbody></table></div>${callers.length?'':'<div class="empty">尚未登记调用方。先录入平台访问凭据，再分配获准数字员工。</div>'}</section><section class="panel"><header class="section-head"><h2>接入约定</h2></header><details class="advanced-config"><summary>查看接口路径</summary><dl class="endpoint-list"><dt>发起聊天</dt><dd><code>POST ${esc(workbenchPublicEndpoint('/api/open/v1/agent/chat'))}</code></dd><dt>流式聊天</dt><dd><code>POST ${esc(workbenchPublicEndpoint('/api/open/v1/agent/chat/stream'))}</code></dd><dt>查询运行</dt><dd><code>GET ${esc(workbenchPublicEndpoint('/api/open/v1/agent/runs/{runId}'))}</code></dd><dt>MCP 工具接入</dt><dd><code>POST ${esc(workbenchPublicEndpoint('/api/open/v1/mcp/agent'))}</code></dd><dt>A2A 员工卡片</dt><dd><code>GET ${esc(workbenchPublicEndpoint('/a2a/{agent}/.well-known/agent.json'))}</code></dd><dt>查询授权</dt><dd><code>GET ${esc(workbenchPublicEndpoint('/api/open/v1/me'))}</code></dd><dt>下载原件</dt><dd><code>GET ${esc(workbenchPublicEndpoint('/api/open/v1/report/download?file=报告清单中的文件名'))}</code></dd></dl><p class="form-note">聊天必填 agent、question；续接会话时回传 conversationId。问答权限为 agent:chat，报告下载权限为 agent:chat/report。</p></details><details class="advanced-config"><summary>查看业务调用记录</summary><button type="button" id="caller-refresh-logs">加载最近记录</button><div id="caller-open-logs" aria-live="polite"></div></details></section>`;
  document.querySelectorAll('[data-caller-index]').forEach(b=>b.onclick=()=>callerDialog(formsCallerRecords[Number(b.dataset.callerIndex)]));
  $('#caller-refresh-logs').onclick=loadCallerOpenLogs;
  const latest=new Map();callers.forEach(item=>{if(!latest.has(item.id)||Number(item.version)>Number(latest.get(item.id).version))latest.set(item.id,item);});
  document.querySelectorAll('[data-caller-index]').forEach(button=>{const record=callers[Number(button.dataset.callerIndex)];if(latest.get(record.id)!==record||record.status==='DISABLED')return;const stop=document.createElement('button');stop.type='button';stop.textContent='停用授权';stop.onclick=()=>withBusy(stop,'正在停用…',async()=>{await api('/api/admin/callers/'+encodeURIComponent(record.id)+'/disable','POST',{});toast('该调用方已停用');await reload();}).catch(()=>toast('停用未完成，请稍后重试。'));button.after(stop);});
}
async function loadCallerOpenLogs() {
  const authentication=viewSession,authenticationView=viewRequest,button=$('#caller-refresh-logs'),target=$('#caller-open-logs');
  if(!authentication||current!=='callers'||!button||!target)return;
  button.disabled=true;
  try {
    const logs=await api('/api/admin/open-logs');
    if(!viewSession||viewSession!==authentication||viewRequest!==authenticationView||current!=='callers'||target!==$('#caller-open-logs'))return;
    target.innerHTML=logs.length?`<div class="table-wrap"><table class="data-table"><thead><tr><th>时间</th><th>调用方</th><th>接口</th><th>结果</th><th>耗时</th></tr></thead><tbody>${logs.map(item=>`<tr><td>${esc(timeLabel(item.createdAt))}</td><td>${esc(item.callerId||'未识别')}</td><td><code>${esc(item.method||'')} ${esc(item.path||'—')}</code></td><td>${esc(item.statusCode??'—')}</td><td>${esc(item.durationMs??'—')} ms</td></tr>`).join('')}</tbody></table></div>`:'<p class="empty">尚无业务调用记录。</p>';
  } catch(error) {
    if(viewSession&&viewSession===authentication&&viewRequest===authenticationView&&current==='callers'&&target===$('#caller-open-logs'))target.innerHTML='<p class="form-error">暂时无法加载，请稍后重试。</p>';
  } finally {
    if(button.isConnected)button.disabled=false;
  }
}
function callerDialog(existing) {
  const prior=existing?.config?existing:null,config=formsClone(prior?.config||{businessSystemId:'TEST_ONLY',environment:'TEST_ONLY',agents:[],capabilities:['agent:chat','agent:chat/report'],waitSeconds:60});
  config.capabilities=[...new Set((config.capabilities||[]).map(capability=>capability==='report:download'?'agent:chat/report':capability))];
  dialog(`<header class="dialog-head"><h2>${prior?'保存调用方新版本':'登记业务调用方'}</h2></header><label class="field" for="caller-id"><span>调用方编号<span class="required"> *</span></span><input id="caller-id" value="${esc(prior?.id||'')}" ${prior?'readonly':''} required></label><div id="caller-fields"></div>${formsAdvanced('caller-config','高级授权配置（代码配置）')}<p id="caller-error" class="form-error" role="alert" hidden></p>${formsDialogFooter('caller-save','保存授权新版本')}`);
  const editor=formsEditor({fields:'#caller-fields',advanced:'#caller-config',error:'#caller-error',initial:config,render:value=>{
    const agents=[...new Map(formsAssets('agent').map(a=>[a.id,{id:a.id,name:formsName(a)}])).values()];
    (value.agents||[]).forEach(id=>{if(!agents.some(a=>a.id===id))agents.push({id,name:id});});
    return `<div class="form-grid">${formsField('businessSystemId','业务系统编号',value.businessSystemId)}${formsField('environment','环境',value.environment)}${formsReference('credentialRef','平台访问凭据','credential',value.credentialRef,{purpose:'platform',optional:false})}${formsField('waitSeconds','等待最终结果（秒）',value.waitSeconds,{type:'number',min:0,max:120})}</div><fieldset class="binding-group"><legend>获准数字员工</legend><div class="selection-list">${agents.length?agents.map(a=>`<label class="selection-row"><input type="checkbox" data-draft-string-list="agents" value="${esc(a.id)}" ${(value.agents||[]).includes(a.id)?'checked':''}><span><strong>${esc(a.name)}</strong><span class="form-note">${esc(a.id)}</span></span></label>`).join(''):'<p class="empty">尚无数字员工，请先保存数字员工资源。</p>'}</div></fieldset><fieldset class="binding-group"><legend>允许操作</legend><div class="selection-list">${[['agent:chat','发起数字员工聊天'],['agent:chat/report','下载所属运行的报告']].map(([key,label])=>`<label class="selection-row"><input type="checkbox" data-draft-string-list="capabilities" value="${key}" ${(value.capabilities||[]).includes(key)?'checked':''}><span>${label}</span></label>`).join('')}</div></fieldset>`;
  }});
  $('#caller-save').onclick=()=>formsSubmit($('#caller-save'),'正在保存授权…',async()=>{const id=$('#caller-id').value.trim(),value=editor.read();if(!id)throw new Error('请填写调用方编号。');if((value.capabilities||[]).includes('agent:chat')&&(!Array.isArray(value.agents)||!value.agents.length))throw new Error('请至少选择一个获准数字员工。');if(!value.credentialRef?.id)throw new Error('请选择用途为平台入站访问的凭据。');await api('/api/admin/callers','POST',{id,config:value});formsDialogBusy=false;closeDialog();toast('调用方授权新版本已保存');await reload();},{modal:true,error:'#caller-error'});
}
