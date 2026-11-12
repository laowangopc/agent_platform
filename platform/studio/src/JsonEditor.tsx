import {createContext,useContext,useEffect,useId,useRef,useState,type ReactNode} from 'react';
import {Alert,Button,Input,InputNumber,Segmented,Select,Switch,Tag} from 'antd';
import {DeleteOutlined,PlusOutlined} from '@ant-design/icons';
import {fieldLabel} from './display';
import FieldHelp from './FieldHelp';
import SchemaDefinitionForm from './SchemaDefinitionForm';
import TextListEditor from './TextListEditor';
import {addJsonField,emptyJsonValue,jsonKind,newJsonListItem,parseJsonDraft,removeJsonField,sourceMatchesValue,type JsonKind,type JsonObject} from './jsonEditorModel';
import {formGuides,resolveGuide,guideIssue,labelGuide,type FieldGuide,type FormGuide} from './formGuidance';
import {guidedValues} from './formDefaults';
import {useWorkerBudgetDefaults} from './RuntimeFormDefaults';

type JsonMode='form'|'source';
export const JsonDraftContext=createContext<(()=>void)|undefined>(undefined);
export interface JsonEditorProps {
 value:unknown;onChange:(value:any)=>void;rows?:number;label?:string;defaultMode?:JsonMode;onDraftChange?:()=>void;
 rootType?:JsonKind|JsonKind[];renderForm?:(value:any,onChange:(value:any)=>void)=>ReactNode;
 guide?:string;
 guideList?:string;listKind?:'string';sourceOnly?:boolean;valueMode?:'custom';
 mode?:JsonMode;onModeChange?:(mode:JsonMode)=>void;
}
const types:{value:JsonKind;label:string}[]=[{value:'string',label:'文本'},{value:'number',label:'数字'},{value:'boolean',label:'是 / 否'},{value:'object',label:'对象'},{value:'array',label:'列表'},{value:'null',label:'空值'}];
const multiline=new Set(['description','instructions','prompt','content','text','template','turtle','shapes','expression','source','note','reason','explanation','summary','guidance']);

function JsonGroup({label,description,children,actions}:{label:string;description?:string;children:ReactNode;actions?:ReactNode}) {
 const [opened,setOpened]=useState(false);
 return <details className="json-form-group" onToggle={e=>setOpened(e.currentTarget.open)}><summary><span>{label}</span><small>{description}</small></summary>{opened&&<div className="json-form-group-body">{actions}{children}</div>}</details>;
}
function AddField({value,onChange}:{value:JsonObject;onChange:(value:JsonObject)=>void}) {
 const [adding,setAdding]=useState(false),[name,setName]=useState(''),[kind,setKind]=useState<JsonKind>(),[error,setError]=useState('');
 return <div className="json-form-add-field">{adding?<><div className="json-form-add-controls"><Input autoFocus aria-label="新增配置项名称" placeholder="配置项名称" value={name} onChange={e=>{setName(e.target.value);setError('');}} onPressEnter={()=>{if(!kind){setError('请先选择配置值类型。');return;}try{onChange(addJsonField(value,name,kind));setAdding(false);setName('');}catch(e){setError((e as Error).message);}}}/><Select aria-label="新增配置值类型" placeholder="选择内容类型" value={kind} onChange={setKind} options={types}/><Button disabled={!name.trim()||!kind} onClick={()=>{if(!kind){setError('请先选择配置值类型。');return;}try{onChange(addJsonField(value,name,kind));setAdding(false);setName('');}catch(e){setError((e as Error).message);}}}>添加</Button><Button type="text" onClick={()=>{setAdding(false);setError('');}}>取消</Button></div>{error&&<p role="alert" className="json-form-error">{error}</p>}</>:<Button type="dashed" size="small" icon={<PlusOutlined aria-hidden="true"/>} onClick={()=>setAdding(true)}>添加配置项</Button>}</div>;
}
function TypeControl({name,value,onChange,onRemove}:{name:string;value:unknown;onChange:(value:any)=>void;onRemove?:()=>void}) {
 return <div className="json-form-type-controls"><Select size="small" aria-label={name+'配置值类型'} value={jsonKind(value)} onChange={(type:JsonKind)=>onChange(emptyJsonValue(type))} options={types}/>{onRemove&&<Button size="small" type="text" danger aria-label={'移除配置项 '+name} icon={<DeleteOutlined aria-hidden="true"/>} onClick={onRemove}/>}</div>;
}
function JsonValueField({name,value,onChange,onRemove,path}:{name:string;value:any;onChange:(value:any)=>void;onRemove?:()=>void;path:string}) {
 const id=useId(),type=jsonKind(value),label=fieldLabel(name),hint=labelGuide(fieldLabel(name)),long=multiline.has(name)||String(value??'').length>180||String(value??'').includes('\n');
 const controls=<TypeControl name={label} value={value} onChange={onChange} onRemove={onRemove}/>;
 return <div className={'json-form-field '+(type==='array'||type==='object'||long?'json-form-field-wide':'')} data-field-key={name} data-field-path={path}>
 {type==='object'||type==='array'?<JsonGroup label={label} description={type==='array'?value.length+' 项':Object.keys(value).length+' 个字段'} actions={controls}>{type==='object'?<JsonObjectFields value={value} onChange={onChange} path={path}/>:<JsonListFields name={name} value={value} onChange={onChange} path={path}/>}</JsonGroup>:<><div className="json-form-label"><label htmlFor={id}>{label}</label><FieldHelp label={label} help={hint?.help} example={hint?.example}/>{controls}</div>{type==='boolean'?<Switch id={id} aria-label={label} checked={value} checkedChildren="是" unCheckedChildren="否" onChange={onChange}/>:type==='number'?<InputNumber id={id} aria-label={label} value={value} onChange={onChange} style={{width:'100%'}}/>:type==='null'?<Tag>空值</Tag>:long?<Input.TextArea id={id} aria-label={label} placeholder={undefined} rows={4} value={value} onChange={e=>onChange(e.target.value)}/>:<Input id={id} aria-label={label} placeholder={undefined} value={value} onChange={e=>onChange(e.target.value)}/>}</>}
 </div>;
}
function JsonObjectFields({value,onChange,path=''}:{value:JsonObject;onChange:(value:JsonObject)=>void;path?:string}) {
 const entries=Object.entries(value);
 const preferred=new Set(['id','name','title','description','instructions','prompt','question','value','url','baseUrl','method','expression']);
 const basic=entries.filter(([name])=>preferred.has(name)).slice(0,6),first=basic.length?basic:entries.slice(0,6),keys=new Set(first.map(([key])=>key)),advanced=entries.filter(([key])=>!keys.has(key));
 const render=(rows:[string,any][])=>rows.map(([name,item])=><JsonValueField key={name} name={name} value={item} path={path?path+'.'+name:name} onChange={next=>onChange({...value,[name]:next})} onRemove={()=>onChange(removeJsonField(value,name))}/>);
 return <div className="json-form-object"><div className="json-form-grid">{render(first)}</div>{!entries.length&&<p className="json-form-empty">暂无配置。</p>}<details className="form-advanced"><summary>更多设置 <small>{advanced.length?advanced.length+' 项其他配置':'扩展配置'}</small></summary><div className="json-form-grid">{render(advanced)}</div><AddField value={value} onChange={onChange}/></details></div>;
}
function JsonListFields({name,value,onChange,path}:{name:string;value:any[];onChange:(value:any[])=>void;path:string}) {
 const [kind,setKind]=useState<JsonKind|undefined>(value.length?jsonKind(value[0]):undefined);
 const [current,setCurrent]=useState(0),page=Math.min(current,Math.max(0,Math.ceil(value.length/10)-1));
 return <div className="json-form-array">{value.slice(page*10,(page+1)*10).map((item,localIndex)=>{const index=page*10+localIndex;return <div className="json-form-array-item" key={index}><JsonValueField name={item&&typeof item==='object'&&!Array.isArray(item)?String(item.name||item.id||'第 '+(index+1)+' 项'):'第 '+(index+1)+' 项'} value={item} path={path+'['+index+']'} onChange={next=>onChange(value.map((old,i)=>i===index?next:old))} onRemove={()=>onChange(value.filter((_,i)=>i!==index))}/></div>;})}{!value.length&&<p className="json-form-empty">暂无内容。</p>}{value.length>10&&<div className="collection-pager"><span>第 {page+1} 页 · 共 {value.length} 项</span><span><Button size="small" disabled={!page} onClick={()=>setCurrent(page-1)}>上一页</Button><Button size="small" disabled={(page+1)*10>=value.length} onClick={()=>setCurrent(page+1)}>下一页</Button></span></div>}<div className="json-form-add-controls"><Select aria-label={fieldLabel(name)+'新增项类型'} size="small" value={kind} onChange={setKind} options={types}/><Button size="small" type="dashed" icon={<PlusOutlined aria-hidden="true"/>} disabled={!kind} onClick={()=>{if(!kind)return;setCurrent(Math.floor(value.length/10));onChange([...value,newJsonListItem(value,kind,name)]);}}>添加一项</Button></div></div>;
}

function GuidedField({field,value,displayed,onChange}:{field:FieldGuide;value:JsonObject;displayed:JsonObject;onChange:(value:JsonObject)=>void}) {
 const id=useId(),f=field,v=displayed[f.key],nested=f.profile?formGuides[f.profile]:undefined;
 const set=(next:any)=>onChange(next===undefined?removeJsonField(value,f.key):{...value,[f.key]:next});
 if(f.valueEditor)return <div className="json-form-field-wide"><JsonValueField name={f.label} path={f.key} value={v} onChange={set}/></div>;
 if(v!==undefined&&jsonKind(v)!==f.kind)return <Alert type={f.preserveComplex?'info':'error'} showIcon message={f.preserveComplex?f.label+'使用复杂结构，原值已保留，可在源码模式维护。':f.label+'的类型不符合契约，请切换源码修正。'}/>;
 const help=<FieldHelp label={f.label} help={f.help+(f.kind==='number'?' 范围 '+(f.minimum??'不限')+'～'+(f.maximum??'不限')+'。':'')} example={f.example} onReset={!f.required&&Object.hasOwn(value,f.key)?()=>set(undefined):undefined}/>;
 if(f.kind==='object')return <details className="guided-subsection json-form-field-wide" data-field-key={f.key}><summary><span>{f.label}{f.required&&<span className="required"> *</span>}</span>{help}</summary>{nested?<GuidedObjectFields guide={nested} value={v??{}} onChange={set}/>:<JsonObjectFields value={v??{}} onChange={set} path={f.key}/>}</details>;
 const accessibility={'aria-label':f.label,'aria-required':f.required||undefined};
 const long=['instructions','description','body','css','script','content','html','prompt','proposal','tasks','notes','expression','new','old'].includes(f.key);
 if(f.kind==='array'&&f.itemKind==='object'&&nested)return <div className="json-form-field-wide" data-field-key={f.key}><div className="guided-field-label"><strong>{f.label}</strong>{help}</div><GuidedListFields value={v??[]} guide={nested} onChange={set}/></div>;
 return <div className={'guided-field '+(['object','array'].includes(f.kind)||long?'json-form-field-wide':'')} data-field-key={f.key}>
  <div className="guided-field-label"><label htmlFor={id}>{f.label}{f.required&&<span className="required"> *</span>}</label>{help}</div>
  {f.options?<Select mode={f.kind==='array'?'multiple':undefined} id={id} {...accessibility} value={v} allowClear={!f.required} options={f.options} onChange={set} style={{width:'100%'}}/>:f.kind==='boolean'?<Select id={id} {...accessibility} value={v} allowClear={!f.required} options={[{value:true,label:'是'},{value:false,label:'否'}]} onChange={set} style={{width:'100%'}}/>:f.kind==='number'?<InputNumber id={id} {...accessibility} changeOnBlur={false} value={v} min={f.minimum} max={f.maximum} precision={f.integer?0:undefined} onChange={next=>set(next===null?undefined:next)} style={{width:'100%'}}/>:f.kind==='array'&&f.key==='samplePrompts'&&Array.isArray(v??[])&&(v??[]).every((item:unknown)=>typeof item==='string')?<TextListEditor label={f.label} value={v??[]} onChange={set}/>:f.kind==='array'&&f.itemKind==='string'?<Select id={id} {...accessibility} mode="tags" value={v??[]} onChange={set} style={{width:'100%'}}/>:f.secret?<Input.Password id={id} {...accessibility} autoComplete="new-password" value={v??''} onChange={e=>set(e.target.value)}/>:long?<Input.TextArea id={id} {...accessibility} value={v??''} rows={3} onChange={e=>set(e.target.value)}/>:<Input id={id} {...accessibility} value={v??''} onChange={e=>set(e.target.value)}/>}
  
 </div>;
}
function GuidedListFields({guide,value,onChange}:{guide:FormGuide;value:any[];onChange:(value:any[])=>void}){
 const [current,setCurrent]=useState(0),page=Math.min(current,Math.max(0,Math.ceil(value.length/5)-1));
 if(!Array.isArray(value))return <Alert type="warning" message="原配置不是条目列表，请在编辑代码中核对。"/>;
 return <div className="guided-contract-list" aria-label={guide.title+'列表'}>{value.slice(page*5,(page+1)*5).map((item,offset)=>{const index=page*5+offset;return <section className="policy-card" key={index}><div className="policy-card-heading"><strong>{guide.title} {index+1}</strong><Button type="text" danger aria-label={'删除'+guide.title+' '+(index+1)} icon={<DeleteOutlined aria-hidden="true"/>} onClick={()=>onChange(value.filter((_,i)=>i!==index))}/></div>{jsonKind(item)==='object'?<GuidedObjectFields guide={guide} value={item} onChange={next=>onChange(value.map((old,i)=>i===index?next:old))}/>:<Alert type="warning" message="原条目结构已保留，请在编辑代码中核对。"/>}</section>;})}{value.length>5&&<div className="collection-pager"><span>第 {page+1} 页 · 共 {value.length} 条</span><span><Button size="small" disabled={!page} onClick={()=>setCurrent(page-1)}>上一页</Button><Button size="small" disabled={(page+1)*5>=value.length} onClick={()=>setCurrent(page+1)}>下一页</Button></span></div>}<Button size="small" type="dashed" icon={<PlusOutlined aria-hidden="true"/>} onClick={()=>{const item=Object.fromEntries(guide.fields.filter(f=>f.required).map(f=>[f.key,emptyJsonValue(f.kind)]));setCurrent(Math.floor(value.length/5));onChange([...value,item]);}}>添加{guide.title}</Button></div>;
}
function GuidedObjectFields({guide,value,onChange,defaults}:{guide:FormGuide;value:JsonObject;onChange:(value:JsonObject)=>void;defaults?:JsonObject}) {
 const budget=useWorkerBudgetDefaults(),displayed=guidedValues(value,guide,guide===formGuides['agent-budget']?budget:defaults);
 if(guide===formGuides['json-schema'])return <SchemaDefinitionForm value={value} onChange={onChange}/>;
 const known=new Set(guide.fields.map(f=>f.key)),extra=Object.fromEntries(Object.entries(value).filter(([key])=>!known.has(key)));
 const managed=new Set(['status','sha256','digest','createdAt','updatedAt','previews','executionReadiness','contrastMeasurements','adoptionState']);
 const editable=Object.fromEntries(Object.entries(extra).filter(([key])=>!managed.has(key))),readOnly=Object.fromEntries(Object.entries(extra).filter(([key])=>managed.has(key)));
 return <div className="guided-object" data-guide-title={guide.title}>
  <div className="json-form-grid">{guide.fields.filter(f=>!f.advanced).map(f=><GuidedField key={f.key} field={f} value={value} displayed={displayed} onChange={onChange}/>)}</div>
  {(guide.fields.some(f=>f.advanced)||Object.keys(extra).length>0||guide.extensible)&&<details className="form-advanced"><summary>{guide.advancedTitle||'更多设置'}</summary><div className="json-form-grid">{guide.fields.filter(f=>f.advanced).map(f=><GuidedField key={f.key} field={f} value={value} displayed={displayed} onChange={onChange}/>)}</div>{Object.keys(editable).length>0&&<details className="guided-extra-fields"><summary>其他原始配置</summary>{guide.extensible?<JsonObjectFields value={editable} onChange={next=>{const keep=Object.fromEntries(Object.entries(value).filter(([key])=>!Object.hasOwn(editable,key)));onChange({...keep,...next});}}/>:<pre className="schema-original-code">{JSON.stringify(editable,null,2)}</pre>}</details>}{Object.keys(readOnly).length>0&&<details className="guided-readonly"><summary>系统与验证记录（只读）</summary><pre>{JSON.stringify(readOnly,null,2)}</pre></details>}{guide.extensible&&<AddField value={value} onChange={onChange}/>}</details>}
 </div>;
}

/** Reuse a form inside an existing editor without creating a second mode switch. */
export function JsonFormFields({value,onChange,guide:guideKey,fields,expandAll=false,requiredFields=[],defaults}:{value:JsonObject;onChange:(value:JsonObject)=>void;guide:string;fields?:string[];expandAll?:boolean;requiredFields?:string[];defaults?:JsonObject}) {
 const original=formGuides[guideKey],guide=fields||expandAll||requiredFields.length?{...original,fields:original.fields.filter(f=>!fields||fields.includes(f.key)).map(f=>({...f,...(expandAll?{advanced:false}:{}),required:f.required||requiredFields.includes(f.key)}))}:original;
 return <div data-guidance-issue={guideIssue(value,guide)}><GuidedObjectFields guide={guide} value={value} onChange={onChange} defaults={defaults}/></div>;
}

/** Gate a save on the actual editor draft, including a collapsed invalid section. */
export function assertJsonEditors(scope:ParentNode=document):void {
 const selector='[data-json-invalid="true"],[data-guidance-issue]',invalid=Array.from(scope.querySelectorAll<HTMLElement>(selector)).find(node=>!node.querySelector(selector));
 if(!invalid)return;
 for(let parent=invalid.parentElement;parent;parent=parent.parentElement)if(parent instanceof HTMLDetailsElement)parent.open=true;
 invalid.dispatchEvent(new Event('uap-reveal-editor',{bubbles:true}));
 requestAnimationFrame(()=>{invalid.scrollIntoView({block:'center',behavior:'auto'});invalid.querySelector<HTMLElement>('textarea,input,button')?.focus();});
 throw new Error(invalid.dataset.guidanceIssue||'配置尚有未应用的修改，请先修正表单或源码中的错误后再保存。');
}
export default function JsonEditor({value,onChange,rows=8,label='配置',defaultMode='form',rootType,renderForm,onDraftChange,guide:guideKey,guideList,listKind,sourceOnly=false,mode:controlledMode,onModeChange}:JsonEditorProps) {
 const notifyDraft=useContext(JsonDraftContext);
 const editorRoot=useRef<HTMLDivElement>(null);
 const [localMode,setMode]=useState<JsonMode>(defaultMode),[text,setText]=useState(()=>JSON.stringify(value===undefined?{}:value,null,2)),[error,setError]=useState('');
 const mode=sourceOnly?'source':controlledMode??localMode;
 const currentText=useRef(text),localChange=useRef(false),lastAccepted=useRef(JSON.stringify(value===undefined?{}:value));
 const expected=rootType??(['object','array'].includes(jsonKind(value))?jsonKind(value):undefined);
 const guide=jsonKind(value)==='object'?resolveGuide(label,value as JsonObject,guideKey):undefined,listGuide=guideList?formGuides[guideList]:undefined,issue=guide?guideIssue(value as JsonObject,guide):listGuide&&Array.isArray(value)?value.map(item=>jsonKind(item)==='object'?guideIssue(item,listGuide):'条目需要采用对象结构。').find(Boolean):undefined;
 useEffect(()=>{
  const canonical=JSON.stringify(value===undefined?{}:value);
  if(localChange.current&&sourceMatchesValue(currentText.current,value)){localChange.current=false;lastAccepted.current=canonical;return;}
  // Parent projections may clone the same saved value while a source draft is incomplete.
  if(canonical===lastAccepted.current)return;
  lastAccepted.current=canonical;currentText.current=JSON.stringify(value===undefined?{}:value,null,2);setText(currentText.current);setError('');localChange.current=false;
 },[value]);
 function apply(next:any):boolean {try{onChange(next);setError('');return true;}catch(e){setError((e as Error).message||'此配置未通过校验。');return false;}}
 function sourceChange(next:string) {
  onDraftChange?.();
  notifyDraft?.();
  setText(next);currentText.current=next;
  try{const parsed=parseJsonDraft(next,expected);localChange.current=true;if(!apply(parsed))localChange.current=false;}
  catch(e){setError((e as Error).message);}
 }
 function switchMode(next:JsonMode) {
  if(next===mode)return;
  if(next==='form'){try{const parsed=parseJsonDraft(currentText.current,expected);localChange.current=true;if(!apply(parsed))return;}catch(e){setError((e as Error).message);return;}}
  else{const invalid=editorRoot.current?.querySelector<HTMLElement>('[data-json-invalid="true"]');if(invalid){invalid.scrollIntoView({block:'nearest'});invalid.querySelector<HTMLElement>('input,textarea')?.focus();setError('请先修正当前填写项的输入。');return;}currentText.current=JSON.stringify(value===undefined?{}:value,null,2);setText(currentText.current);}
  setMode(next);onModeChange?.(next);setError('');
 }
 return <div ref={editorRoot} className="json-editor" data-json-invalid={!!error} data-guidance-issue={issue} data-editor-label={label}>
  <div className="json-editor-toolbar">{!renderForm&&<span className="json-editor-heading"><strong>{label}</strong><FieldHelp label={label} help={guide?.purpose}/></span>}{!sourceOnly&&<Segmented aria-label={label+'编辑模式'} value={mode} onChange={next=>switchMode(next as JsonMode)} options={[{value:'form',label:<span>填写内容</span>},{value:'source',label:<span>编辑代码</span>}]}/>}</div>
  <Input.TextArea hidden={mode!=='source'} aria-label={label+'源码'} spellCheck={false} className="mono" rows={rows} value={text} onChange={e=>sourceChange(e.target.value)} aria-invalid={!!error}/>
  <div hidden={mode!=='form'} className="json-form-editor" aria-label={label+'表单'}>{sourceOnly?null:renderForm?renderForm(value,apply):listKind==='string'?<TextListEditor label={label} addLabel={'添加'+label} value={value} onChange={apply}/>:listGuide&&Array.isArray(value)?<GuidedListFields guide={listGuide} value={value} onChange={apply}/>:guide?<GuidedObjectFields guide={guide} value={value as JsonObject} onChange={apply}/>:jsonKind(value)==='object'?<JsonObjectFields value={value as JsonObject} onChange={apply}/>:<JsonValueField name={label} value={value} onChange={apply} path=""/>}</div>
  {error&&<Alert type="error" showIcon message={error} description="当前修改未应用，修正后才能切换或保存。"/>}
 </div>;
}
