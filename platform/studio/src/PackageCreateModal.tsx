import {useRef,useState} from 'react';
import {Alert,Button} from 'antd';
import type {Data} from './api';
import {EditorModal,JsonEditor,assertJsonEditors} from './EditorParts';
import PackageDraftForm from './PackageDraftForm';
import {packageBasicIssues,packageInstallIssue} from './packageWizardModel';

export default function PackageCreateModal({value,onChange,onCancel,onCreate,busy,error}:{value:Data;onChange:(value:Data)=>void;onCancel:()=>void;onCreate:()=>Promise<void>;busy:boolean;error?:string}){
 const root=useRef<HTMLDivElement>(null),submitting=useRef(false),[current,setCurrent]=useState(0),[furthest,setFurthest]=useState(0),[mode,setMode]=useState<'form'|'source'>('form'),[attempted,setAttempted]=useState(false),[issue,setIssue]=useState('');
 const reveal=(step:number)=>{setMode('form');setCurrent(step);setIssue('');if(step===0)setAttempted(true);};
 function basic(){const errors=packageBasicIssues(value);if(Object.keys(errors).length){setMode('form');setCurrent(0);setAttempted(true);requestAnimationFrame(()=>root.current?.querySelector<HTMLElement>('[data-wizard-step="0"] [aria-invalid="true"]')?.focus());throw Error('请完善本步必填信息。');}}
 function validateStep(step:number){
  if(step===0)basic();
  const panel=root.current?.querySelector<HTMLElement>('[data-wizard-step="'+step+'"]');if(panel)assertJsonEditors(panel);
  if(step===3){const problem=packageInstallIssue(value);if(problem)throw Error(problem);}
 }
 function navigate(step:number){if(busy||submitting.current||step>furthest)return;try{if(step>current)for(let i=current;i<step;i++)validateStep(i);setCurrent(step);setIssue('');}catch(e){setIssue((e as Error).message);}}
 async function advance(){
  if(busy||submitting.current)return;
  try{
   if(mode==='source'){
    assertJsonEditors(root.current??document);basic();const problem=packageInstallIssue(value);if(problem){reveal(3);throw Error(problem);}setMode('form');setCurrent(3);setFurthest(3);setIssue('');return;
   }
   validateStep(current);
   if(current<3){setCurrent(current+1);setFurthest(Math.max(furthest,current+1));setIssue('');return;}
   basic();assertJsonEditors(root.current??document);setIssue('');submitting.current=true;await onCreate();
  }catch(e){setIssue((e as Error).message);}finally{submitting.current=false;}
 }
 return <EditorModal open title="新建应用" width={720} className="package-create-modal" onCancel={()=>!busy&&onCancel()} closable={!busy} maskClosable={!busy} footer={<div className="wizard-actions"><Button disabled={busy} onClick={onCancel}>取消</Button><div>{mode==='form'&&current>0&&<Button disabled={busy} onClick={()=>navigate(current-1)}>上一步</Button>}<Button type="primary" loading={busy} onClick={()=>void advance()}>{mode==='source'?'检查并核对':current===3?'创建并继续':'下一步'}</Button></div></div>}>
  <div ref={root}>
   {(issue||error)&&<Alert className="error-alert" type="error" showIcon message={issue||error}/>}
   <JsonEditor label="应用内容" value={value} onChange={next=>{onChange(next);setIssue('');}} rows={24} rootType="object" mode={mode} onModeChange={setMode} renderForm={(next,change)=><PackageDraftForm value={next} onChange={change} current={current} furthest={furthest} showBasicErrors={attempted} onNavigate={navigate} onReveal={reveal}/>}/>
  </div>
 </EditorModal>;
}
