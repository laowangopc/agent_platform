import {createContext} from 'react';
export const FormAttemptContext=createContext(false);
function reveal(node:HTMLElement){
 for(let p=node.parentElement;p;p=p.parentElement)if(p instanceof HTMLDetailsElement)p.open=true;
 node.dispatchEvent(new Event('uap-reveal-editor',{bubbles:true}));
 requestAnimationFrame(()=>{node.scrollIntoView({block:'center',behavior:'auto'});node.querySelector<HTMLElement>('input,textarea,button,[tabindex]')?.focus();});
}
/** Scope every check to the active form, rather than other mounted workspaces. */
export function validateFormSection(scope:ParentNode,validateJson:(scope:ParentNode)=>void,oneOf?:string[]){
 const missing=scope.querySelector<HTMLElement>('[data-field-issue]');
 if(missing){reveal(missing);throw Error(missing.dataset.fieldIssue);}
 if(oneOf?.length){const fields=Array.from(scope.querySelectorAll<HTMLElement>('[data-field-label]')).filter(n=>oneOf.includes(n.dataset.fieldLabel||''));if(fields.length&&fields.every(n=>n.dataset.fieldEmpty==='true')){reveal(fields[0]);throw Error('请提供'+oneOf.join('或')+'。');}}
 const business=scope.querySelector<HTMLElement>('[data-business-issue]');if(business){reveal(business);throw Error(business.dataset.businessIssue);}
 for(const input of scope.querySelectorAll<HTMLInputElement>('[role=spinbutton][aria-valuemin],[role=spinbutton][aria-valuemax]')){
  if(input.value==='')continue;const value=Number(input.value),min=input.getAttribute('aria-valuemin'),max=input.getAttribute('aria-valuemax');if(Number.isFinite(value)&&(min!==null&&value<Number(min)||max!==null&&value>Number(max))){reveal(input.parentElement!);throw Error((input.getAttribute('aria-label')||'数值')+'超出允许范围。');}
 }
 validateJson(scope);
}
export function reviewFormFields(scope:ParentNode){
 return Array.from(scope.querySelectorAll<HTMLElement>('[data-field-label]')).filter(n=>n.dataset.fieldEmpty!=='true').map(node=>{
  const label=node.dataset.fieldLabel||'';
  if(node.dataset.fieldKind==='structured'||/密码|密钥|令牌|凭据/.test(label))return {label,value:'按本次设置保存'};
  const input=node.querySelector<HTMLInputElement|HTMLTextAreaElement>('input:not([role=combobox]),textarea');
  if(input?.type==='password')return {label,value:'已填写'};
  const selected=Array.from(node.querySelectorAll<HTMLElement>('.ant-select-selection-item')).map(n=>n.textContent?.trim()).filter(Boolean).join('、');
  const toggle=node.querySelector<HTMLElement>('[role=switch]');
  return {label,value:(selected||(toggle?toggle.getAttribute('aria-checked')==='true'?'是':'否':input?.value)||'按本次设置保存').slice(0,300)};
 }).filter((row,index,all)=>all.findIndex(other=>other.label===row.label)===index);
}
