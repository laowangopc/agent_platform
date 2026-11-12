import {cloneElement,isValidElement,useContext,useEffect,useId,useRef,useState} from 'react';
import {Alert,Button,Empty,Input,InputNumber,Modal,Select,Space,Switch,type ModalProps} from 'antd';
import {DeleteOutlined,PlusOutlined} from '@ant-design/icons';
import {Asset} from './domain';
import {assertJsonEditors} from './JsonEditor';
import {labelGuide} from './formGuidance';
import FieldHelp from './FieldHelp';
import GuidedEditorModal from './GuidedEditorModal';
import {formFlows,missingFormValue,requiredFieldIssue,type FormFlowId} from './formFlows';
import {FormAttemptContext,validateFormSection} from './formValidation';
export {default as JsonEditor,assertJsonEditors,JsonDraftContext} from './JsonEditor';

/** Keep an invalid source draft from submitting the last valid definition. */
export function EditorModal({flow,feedback,...props}:ModalProps&{flow?:FormFlowId;feedback?:string}){
 const content=useRef<HTMLDivElement>(null),pending=useRef(false),[error,setError]=useState(''),[attempted,setAttempted]=useState(false);
 useEffect(()=>{if(props.open){setError('');setAttempted(false);}},[props.open]);
 if(flow)return props.open?<GuidedEditorModal {...props} profile={formFlows[flow]} fieldType={FieldLabel} validateJson={assertJsonEditors} feedback={feedback}/>:null;
 return <Modal {...props} className={['structured-editor-modal',props.className].filter(Boolean).join(' ')} destroyOnHidden={props.destroyOnHidden??true} onOk={async event=>{
  if(pending.current||props.confirmLoading||props.okButtonProps?.disabled)return;
  try{setAttempted(true);validateFormSection(content.current??document,assertJsonEditors);setError('');pending.current=true;return await props.onOk?.(event);}
  catch(e){setError((e as Error).message);}finally{pending.current=false;}
 }}><div ref={content} onChange={()=>setError('')}>{(error||feedback)&&<Alert type="error" showIcon className="error-alert" message={error||feedback}/>}<FormAttemptContext.Provider value={attempted}>{props.children}</FormAttemptContext.Provider></div></Modal>;
}
export function AssetEditor({items,kind,onChange,create,children,showName=true}:{items:Asset[];kind:string;onChange:(v:Asset[])=>void;create:()=>Asset;children:(v:Asset,update:(v:Asset)=>void)=>React.ReactNode;showName?:boolean}){
 const [selected,setSelected]=useState(items[0]?.id||'');
 useEffect(()=>{if(!items.some(i=>i.id===selected))setSelected(items[0]?.id||'');},[items,selected]);
 const index=items.findIndex(i=>i.id===selected),value=items[index];
 return <div className="asset-editor"><div className="asset-rail"><div className="asset-rail-header"><strong>{kind}</strong><Button aria-label={'添加'+kind} type="text" icon={<PlusOutlined aria-hidden="true"/>} onClick={()=>{const n=create();const ids=new Set(items.map(i=>i.id));let suffix=items.length+1;while(ids.has(n.id+'-'+suffix))suffix++;n.id=n.id+'-'+suffix;onChange([...items,n]);setSelected(n.id);}}/></div>{items.map(i=><button className={selected===i.id?'selected':''} key={i.id} onClick={()=>setSelected(i.id)}><strong>{i.name||i.id}</strong><small>{i.id}</small></button>)}{!items.length&&<small className="muted">点击 + 添加{kind}</small>}</div><div className="asset-content">{value?<><div className="asset-fields"><div><label>编号 <span className="required">*</span></label><Input aria-label={kind+"编号"} value={value.id} onChange={e=>{const next=[...items];next[index]={...value,id:e.target.value};onChange(next);setSelected(e.target.value);}}/></div>{showName&&<div><label>名称</label><Input aria-label={kind+"名称"} value={value.name||''} onChange={e=>onChange(items.map((v,i)=>i===index?{...v,name:e.target.value}:v))}/></div>}<Button danger type="text" icon={<DeleteOutlined aria-hidden="true"/>} aria-label={'删除'+kind} onClick={()=>Modal.confirm({title:'删除 '+(value.name||value.id)+'？',content:'保存时会验证引用关系，请同时更新引用此资源的配置。',onOk:()=>onChange(items.filter((_,i)=>i!==index))})}/></div>{children(value,v=>onChange(items.map((o,i)=>i===index?v:o)))}</>:<Empty description={'添加'+kind+'后配置内容。'}/>}</div></div>;
}
export function FieldLabel({name,help,example,required,children}:{name:string;help?:string;example?:string;required?:boolean;children:React.ReactNode}){
 const label=name.replace(/（可选）|\(可选\)/g,''),id=useId(),guide=labelGuide(label),hint=help||guide?.help,sample=example||guide?.example;
 const node=isValidElement(children)?children as React.ReactElement<any>:undefined;
 const attempted=useContext(FormAttemptContext),input=node&&[Input,Input.TextArea,Input.Password,Select,InputNumber,Switch].includes(node.type as any),kind=input?(node?.type===Switch?'boolean':'control'):'structured';
 const raw=node&&(Object.hasOwn(node.props,'value')?node.props.value:Object.hasOwn(node.props,'checked')?node.props.checked:node.props.defaultValue),empty=node&&(input||Object.hasOwn(node.props,'value'))?missingFormValue(raw):false,issue=required?requiredFieldIssue(label,raw):undefined,invalid=!!issue&&attempted;
 const control=node&&input?cloneElement(node,{id:node.props.id||id,'aria-label':node.props['aria-label']||label,'aria-required':required||undefined,'aria-invalid':invalid||node.props['aria-invalid'],...(node.type===InputNumber?{changeOnBlur:false}:{}),...(node.type!==Switch&&invalid?{status:'error'}:{}),placeholder:undefined,'aria-describedby':node.props['aria-describedby']}):children;
 return <div className={'editor-field'+(node?.type===Input.TextArea?' json-form-field-wide':'')} data-field-label={label} data-field-kind={kind} data-field-empty={empty} data-field-issue={issue} data-required-field={!!required}><div className="field-label-row"><label htmlFor={input?(node?.props.id||id):undefined}>{label}{required&&<span className="required"> *</span>}</label><FieldHelp label={label} help={hint} example={sample}/></div>{control}{invalid&&<p className="json-form-error" role="alert">{issue}</p>}</div>;
}
/** Keep mounted children so collapsing an advanced section preserves incomplete drafts. */
export function AdvancedFields({children,summary='更多设置',description}:{children:React.ReactNode;summary?:string;description?:string}){return <details className="form-advanced"><summary>{summary}</summary>{description&&<p className="field-help">{description}</p>}{children}</details>;}
export function SectionActions({children}:{children:React.ReactNode}){return <Space wrap style={{marginBottom:18}}>{children}</Space>;}
