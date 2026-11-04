/* Short help belongs to its field. No glossary, search or default explanatory text. */
let contextHelpTrigger=null;
function fieldHelp(id,label,text){
  if(!text)return '';
  return `<button type="button" class="context-help-trigger" data-help-key="${esc(id)}" data-help-label="${esc(label)}" data-help-text="${esc(text)}" aria-label="${esc(label)}的说明" aria-expanded="false" aria-controls="context-help-popover" data-wb-action="toggle-help">?</button>`;
}
function contextHelpPanel(){
  let panel=document.querySelector('#context-help-popover');
  if(!panel){
    panel=document.createElement('div');panel.id='context-help-popover';panel.className='context-help-popover';
    panel.setAttribute('popover','manual');panel.setAttribute('role','note');panel.setAttribute('aria-labelledby','context-help-title');
    panel.innerHTML='<div class="context-help-heading"><strong id="context-help-title"></strong><button type="button" aria-label="关闭说明" data-wb-action="close-help">×</button></div><p id="context-help-text"></p>';
  }
  if(!panel.dataset.helpReady){panel.dataset.helpReady='true';panel.addEventListener('toggle',()=>{if(!panel.matches(':popover-open'))resetFieldHelpTrigger();});}
  return panel;
}
function resetFieldHelpTrigger(){
  if(contextHelpTrigger){contextHelpTrigger.setAttribute('aria-expanded','false');contextHelpTrigger.removeAttribute('aria-describedby');}
  contextHelpTrigger=null;
}
function closeFieldHelp(restoreFocus=false){
  const trigger=contextHelpTrigger,panel=document.querySelector('#context-help-popover');
  if(panel?.matches(':popover-open'))panel.hidePopover();
  resetFieldHelpTrigger();
  if(restoreFocus&&trigger?.isConnected)trigger.focus();
}
function toggleFieldHelp(trigger,event){
  event?.preventDefault();event?.stopPropagation();
  const panel=contextHelpPanel();
  if(contextHelpTrigger===trigger&&panel.matches(':popover-open')){closeFieldHelp();return;}
  closeFieldHelp();
  const parent=trigger.closest('dialog')||document.body;
  if(panel.parentElement!==parent)parent.append(panel);
  panel.querySelector('#context-help-title').textContent=trigger.dataset.helpLabel;
  panel.querySelector('#context-help-text').textContent=trigger.dataset.helpText;
  contextHelpTrigger=trigger;trigger.setAttribute('aria-expanded','true');trigger.setAttribute('aria-describedby','context-help-text');
  panel.showPopover();
  const anchor=trigger.getBoundingClientRect(),box=panel.getBoundingClientRect(),edge=12;
  panel.style.left=Math.max(edge,Math.min(anchor.left,innerWidth-box.width-edge))+'px';
  panel.style.top=(anchor.bottom+8+box.height<=innerHeight-edge?anchor.bottom+8:Math.max(edge,anchor.top-box.height-8))+'px';
}
document.addEventListener('keydown',event=>{
  if(event.key==='Escape'&&contextHelpTrigger){event.preventDefault();event.stopPropagation();closeFieldHelp(true);}
},true);
document.addEventListener('focusin',event=>{
  const panel=document.querySelector('#context-help-popover');
  if(contextHelpTrigger&&event.target!==contextHelpTrigger&&!panel?.contains(event.target))closeFieldHelp();
});
document.addEventListener('pointerdown',event=>{
  const panel=document.querySelector('#context-help-popover');
  if(contextHelpTrigger&&!contextHelpTrigger.contains(event.target)&&!panel?.contains(event.target))closeFieldHelp();
},true);
document.addEventListener('close',event=>{
  const panel=document.querySelector('#context-help-popover');
  if(event.target.tagName==='DIALOG'&&panel&&event.target.contains(panel))closeFieldHelp();
},true);
document.addEventListener('scroll',event=>{
  const panel=document.querySelector('#context-help-popover');
  if(contextHelpTrigger&&!panel?.contains(event.target))closeFieldHelp();
},true);
window.addEventListener('resize',()=>closeFieldHelp());
