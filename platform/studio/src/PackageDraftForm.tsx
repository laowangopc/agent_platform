import {Alert,Button,Input,Tag} from 'antd';
import type {Data} from './api';
import {FieldLabel} from './EditorParts';
import {JsonFormFields} from './JsonEditor';
import FormWizard from './FormWizard';
import SchemaDefinitionForm from './SchemaDefinitionForm';
import {schemaObject} from './schemaEditorModel';
import {packageBasicIssues,packageInstallIssue,packageReview} from './packageWizardModel';
import {effectiveBusinessApp} from './formDefaults';

const sections=[['objectTypes','对象'],['rules','规则'],['skills','工作技能'],['agents','数字员工'],['workflows','流程'],['pages','页面']] as const;
const options=['protocolVersion','packageKind'];
export default function PackageDraftForm({value,onChange,current,furthest,onNavigate,onReveal,showBasicErrors}:{value:Data;onChange:(value:Data)=>void;current:number;furthest:number;onNavigate:(step:number)=>void;onReveal:(step:number)=>void;showBasicErrors:boolean}) {
 const patch=(key:string,next:string)=>onChange({...value,[key]:next});
 const contents=sections.filter(([key])=>Array.isArray(value[key])&&value[key].length>0),business=value.businessApp;
 const businessValue=Object.fromEntries(Object.entries(schemaObject(business)?business:{}).filter(([key])=>key!=='inputSchema'));
 const effective=effectiveBusinessApp(value),businessInvalid=business!==undefined&&!schemaObject(business),schema=business?.inputSchema;
 const original=Object.fromEntries(Object.entries(value).filter(([key])=>!['id','name','version','description','businessApp',...options,...sections.map(([key])=>key),'ontology','report','seedObjects','inputBindings','mappings','actions','tests','dependencies','capabilityBindings','domainProfileReferences','semanticMappingReferences'].includes(key)));
 const basicIssues=showBasicErrors?packageBasicIssues(value):{},review=packageReview(value),installIssue=packageInstallIssue(value);
 const basicInput=(key:string,name:string,help:string,example:string)=><div><FieldLabel name={name} required help={help} example={example}><Input value={value[key]??''} status={basicIssues[key]?'error':undefined} aria-invalid={!!basicIssues[key]} aria-describedby={basicIssues[key]?'package-'+key+'-error':undefined} onChange={e=>patch(key,e.target.value)}/></FieldLabel>{basicIssues[key]&&<p className="json-form-error" id={'package-'+key+'-error'} role="alert">{basicIssues[key]}</p>}</div>;
 return <div className="package-draft-form"><FormWizard current={current} furthest={furthest} onNavigate={onNavigate} onReveal={onReveal} steps={[
  {key:'basic',label:'基本信息',content:<div className="json-form-grid">
   {basicInput('name','应用名称','使用业务人员容易理解的应用名称。','客户资料核对')}
   {basicInput('id','应用编号','用于接口和资源引用，创建后保持稳定。','customer-review')}
   {basicInput('version','应用版本','使用三段数字；发布后保留固定版本。','0.1.0')}
   <div className="json-form-field-wide"><FieldLabel name="用途说明" help="一句话说明业务范围和预期成果。" example="核对客户资料，输出缺失材料和需人工确认的问题。"><Input.TextArea id="package-draft-description" value={value.description??''} rows={3} onChange={e=>patch('description',e.target.value)}/></FieldLabel></div>
   {contents.length>0&&<details className="package-draft-contents json-form-field-wide"><summary>已导入内容</summary><div>{contents.map(([key,label])=><Tag key={key}>{label} {value[key].length}</Tag>)}</div></details>}
  </div>},
  {key:'entry',label:'使用入口',content:businessInvalid?<Alert type="warning" message="原有使用入口需要在编辑代码中维护。"/>:<JsonFormFields guide="business-app" fields={['name','description','samplePrompts','agentId','mode','enabled','hidden']} value={businessValue} defaults={effective} onChange={next=>onChange({...value,businessApp:{...next,...(schemaObject(business)&&Object.hasOwn(business,'inputSchema')?{inputSchema:business.inputSchema}:{})}})}/>},
  {key:'input',label:'填写项目',content:businessInvalid||schema!==undefined&&!schemaObject(schema)?<Alert type="warning" message="原有输入规则需要在编辑代码中维护。"/>:<SchemaDefinitionForm value={effective.inputSchema} onChange={next=>onChange({...value,businessApp:{...(business??{}),inputSchema:next}})}/>},
  {key:'review',label:'核对创建',content:<>
   <section className="wizard-review-section"><div className="wizard-review-heading"><h3>应用信息</h3><Button type="link" size="small" onClick={()=>onNavigate(0)}>修改基本信息</Button></div><dl className="wizard-review-values"><div><dt>应用名称</dt><dd>{review.name}</dd></div><div><dt>应用编号</dt><dd>{review.id}</dd></div><div><dt>应用版本</dt><dd>{review.version}</dd></div>{review.description&&<div><dt>用途说明</dt><dd>{review.description}</dd></div>}</dl></section>
   <section className="wizard-review-section"><div className="wizard-review-heading"><h3>使用入口</h3><Button type="link" size="small" onClick={()=>onNavigate(1)}>修改使用入口</Button></div><p>{review.entryName}</p></section>
   <section className="wizard-review-section"><div className="wizard-review-heading"><h3>填写项目</h3><Button type="link" size="small" onClick={()=>onNavigate(2)}>修改填写项目</Button></div><p>{review.fieldCount?review.fieldCount+' 项，其中 '+review.requiredCount+' 项必填':'尚未添加填写项'}</p></section>
   <details className="schema-detail-section wizard-install-settings" ref={node=>{if(node&&installIssue)node.open=true;}}><summary>高级设置</summary><div data-guidance-issue={installIssue}><JsonFormFields guide="package-options" fields={options} expandAll requiredFields={value.protocolVersion==='2.0'?['packageKind']:[]} value={Object.fromEntries(options.filter(key=>Object.hasOwn(value,key)).map(key=>[key,value[key]]))} onChange={next=>onChange({...Object.fromEntries(Object.entries(value).filter(([key])=>!options.includes(key))),...next})}/></div></details>
   {Object.keys(original).length>0&&<details className="schema-detail-section"><summary>其他原始配置</summary><pre className="schema-original-code">{JSON.stringify(original,null,2)}</pre></details>}
  </>},
 ]}/></div>;
}
