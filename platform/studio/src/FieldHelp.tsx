import {useEffect,useId,useRef,useState} from 'react';
import {Button,Popover} from 'antd';
import {CloseOutlined,QuestionCircleOutlined} from '@ant-design/icons';

/** Help is intentional: no examples are inserted into the field or shown in the page. */
export default function FieldHelp({label,help,example,onReset}:{label:string;help?:string;example?:unknown;onReset?:()=>void}){
 const [open,setOpen]=useState(false),button=useRef<HTMLButtonElement>(null),id=useId();
 useEffect(()=>{
  if(!open)return;
  const close=(event:KeyboardEvent)=>{if(event.key==='Escape'){event.preventDefault();event.stopImmediatePropagation();setOpen(false);button.current?.focus();}};
  document.addEventListener('keydown',close,true);return()=>document.removeEventListener('keydown',close,true);
 },[open]);
 if(!help&&(example===undefined||example==='')&&!onReset)return null;
 const sample=typeof example==='object'?JSON.stringify(example,null,2):String(example??'');
 return <Popover open={open} onOpenChange={setOpen} trigger="click" placement="topLeft" autoAdjustOverflow destroyOnHidden classNames={{root:'field-help-popover'}} content={<section id={id} role="note" aria-label={label+'填写说明'} className="field-help-content"><div className="field-help-heading"><strong>{label}</strong><Button type="text" size="small" aria-label="关闭填写说明" icon={<CloseOutlined aria-hidden="true"/>} onClick={()=>{setOpen(false);button.current?.focus();}}/></div>{help&&<p>{help}</p>}{sample&&<div className="help-example"><span>填写示例</span><pre>{sample}</pre></div>}{onReset&&<div className="field-help-actions"><Button type="text" size="small" aria-label={'恢复'+label+'默认设置'} onClick={()=>{onReset();setOpen(false);button.current?.focus();}}>恢复默认</Button></div>}</section>}>
  <Button ref={button} type="text" size="small" className="field-help-trigger" icon={<QuestionCircleOutlined aria-hidden="true"/>} onClick={event=>event.stopPropagation()} aria-label={'查看'+label+'填写说明'} aria-expanded={open} aria-controls={open?id:undefined} aria-haspopup="true"/>
 </Popover>;
}
