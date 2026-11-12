import {useRef,useState} from 'react';
import {Alert,Button,Modal,type ModalProps} from 'antd';
import FormWizard from './FormWizard';
import type {FormFlow} from './formFlows';
import {partitionFlowChildren} from './formFlowLayout';
import {FormAttemptContext,reviewFormFields,validateFormSection} from './formValidation';

export default function GuidedEditorModal({profile,fieldType,validateJson,feedback,...props}:ModalProps&{profile:FormFlow;fieldType:unknown;validateJson:(scope:ParentNode)=>void;feedback?:string}){
 const root=useRef<HTMLDivElement>(null),pending=useRef(false),[current,setCurrent]=useState(0),[furthest,setFurthest]=useState(0),[attempts,setAttempts]=useState<Set<number>>(()=>new Set()),[error,setError]=useState(''),[review,setReview]=useState<{label:string;value:string}[]>([]);
 const {groups,shared}=partitionFlowChildren(props.children,profile,fieldType,Alert),last=profile.groups.length,busy=!!props.confirmLoading;
 function reveal(step:number){setCurrent(step);setAttempts(old=>new Set(old).add(step));}
 function validate(step:number){const panel=root.current?.querySelector<HTMLElement>('[data-wizard-step="'+step+'"]');setAttempts(old=>new Set(old).add(step));if(panel){validateFormSection(panel,validateJson,profile.groups[step]?.oneOf);if(panel.querySelector('[data-editor-pending="true"]'))throw Error('请等待相关配置载入后再继续。');}}
 function navigate(step:number){if(busy||pending.current||step>furthest)return;try{if(step>current)for(let i=current;i<step;i++)validate(i);if(step===last&&root.current)setReview(reviewFormFields(root.current));setCurrent(step);setError('');}catch(e){setError((e as Error).message);}}
 async function advance(event:React.MouseEvent<HTMLElement>){
  if(busy||pending.current||props.okButtonProps?.disabled)return;
  try{
   validate(current);
   if(current<last){if(current+1===last&&root.current)setReview(reviewFormFields(root.current));setCurrent(current+1);setFurthest(Math.max(furthest,current+1));setError('');return;}
   for(let i=0;i<last;i++)validate(i);
   pending.current=true;setError('');await props.onOk?.(event as React.MouseEvent<HTMLButtonElement>);
  }catch(e){setError((e as Error).message);}finally{pending.current=false;}
 }
 const steps=profile.groups.map((group,index)=>({key:group.key,label:group.label,content:<FormAttemptContext.Provider value={attempts.has(index)}><div className="guided-modal-fields">{groups[group.key]}</div></FormAttemptContext.Provider>}));
 steps.push({key:'review',label:'核对提交',content:<div className="guided-modal-review"><dl className="wizard-review-values">{review.map(row=><div key={row.label}><dt>{row.label}</dt><dd>{row.value}</dd></div>)}</dl><div className="guided-modal-review-links">{profile.groups.map((group,index)=><Button key={group.key} type="link" size="small" onClick={()=>navigate(index)}>修改{group.label}</Button>)}</div></div>});
 return <Modal {...props} className={['structured-editor-modal','guided-editor-modal',props.className].filter(Boolean).join(' ')} destroyOnHidden={props.destroyOnHidden??true} closable={!busy&&props.closable!==false} maskClosable={busy?false:props.maskClosable} onCancel={event=>{if(!busy)props.onCancel?.(event);}} footer={<div className="wizard-actions"><Button disabled={busy} onClick={event=>props.onCancel?.(event as React.MouseEvent<HTMLButtonElement>)}>取消</Button><div>{current>0&&<Button disabled={busy} onClick={()=>navigate(current-1)}>上一步</Button>}<Button {...props.okButtonProps} type="primary" loading={busy} onClick={event=>void advance(event)}>{current===last?props.okText||'保存':'下一步'}</Button></div></div>}>
  <div ref={root} onChange={()=>setError('')}>
   {(error||feedback)&&<Alert className="error-alert" type="error" showIcon message={error||feedback}/>}{shared}
   <FormWizard label="表单填写步骤" steps={steps} current={current} furthest={furthest} onNavigate={navigate} onReveal={reveal}/>
  </div>
 </Modal>;
}
