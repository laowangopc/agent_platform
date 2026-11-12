import {useId,useLayoutEffect,useRef,type ReactNode} from 'react';

export interface WizardStep {key:string;label:string;content:ReactNode;}
/** Ordered creation keeps visited inputs mounted and routes errors to their actual step. */
export default function FormWizard({steps,current,furthest,onNavigate,onReveal,label='创建应用步骤'}:{steps:WizardStep[];current:number;furthest:number;onNavigate:(step:number)=>void;onReveal:(step:number)=>void;label?:string}){
 const id=useId(),root=useRef<HTMLElement>(null);
 useLayoutEffect(()=>{root.current?.closest<HTMLElement>('.ant-modal-body')?.scrollTo({top:0});},[current]);
 useLayoutEffect(()=>{const node=root.current;if(!node)return;const reveal=(event:Event)=>{const panel=Array.from(node.children).find(child=>child.hasAttribute('data-wizard-step')&&child.contains(event.target as Node)) as HTMLElement|undefined;if(panel)onReveal(Number(panel.dataset.wizardStep));};node.addEventListener('uap-reveal-editor',reveal);return()=>node.removeEventListener('uap-reveal-editor',reveal);},[onReveal]);
 return <section ref={root} className={'form-wizard'+(steps.length>4?' wizard-many':'')} data-wizard-current={steps[current].key}>
  <nav className="wizard-progress" aria-label={label}>{steps.map((step,index)=><button type="button" key={step.key} disabled={index>furthest} aria-current={index===current?'step':undefined} aria-controls={id+'-'+step.key} onClick={()=>onNavigate(index)}><span className="wizard-step-number" aria-hidden="true">{index+1}</span><span>{step.label}</span></button>)}</nav>
  <div className="wizard-mobile-progress" role="status" aria-live="polite"><span>第 {current+1} 步，共 {steps.length} 步</span><strong>{steps[current].label}</strong></div>
  {steps.map((step,index)=><div key={step.key} id={id+'-'+step.key} data-wizard-step={index} role="group" aria-label={step.label} hidden={index!==current} className="wizard-panel">{step.content}</div>)}
 </section>;
}
