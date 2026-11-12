import {Alert,Button,Input,Select,Table} from 'antd';
import {DeleteOutlined,PlusOutlined} from '@ant-design/icons';
import {Asset,DomainPackage} from './domain';
import {FieldLabel,JsonEditor} from './EditorParts';

const sources=[{value:'request',label:'业务输入'},{value:'object',label:'对象字段'},{value:'binding',label:'数据版本计算关联'},{value:'constant',label:'规则常量'}];
export default function RuleDetails({value,onChange,pkg}:{value:Asset;onChange:(rule:Asset)=>void;pkg:DomainPackage}){
 const governance=value.governance||{},parameters:Asset[]=governance.parameterSources||[];
 const patch=(changes:Asset)=>onChange({...value,governance:{...governance,...changes}});
 const fieldOptions=pkg.objectTypes.flatMap(type=>(type.fields||[]).map((field:Asset)=>({value:type.id+'.'+field.name,label:(type.name||type.id)+' · '+(field.label||field.name)})));
 function setParameter(index:number,changes:Asset){patch({parameterSources:parameters.map((row,i)=>i===index?{...row,...changes}:row)});}
 function references(row:Asset){if(row.source==='object')return fieldOptions;if(row.source==='binding')return pkg.inputBindings.map(binding=>({value:binding.name,label:binding.name}));if(row.source==='constant')return Object.keys(value.inputs||{}).map(name=>({value:name,label:name}));return [];}
 return <>
  <FieldLabel name="业务说明"><Input.TextArea aria-label="规则业务说明" rows={2} maxLength={2000} value={value.description||''} onChange={event=>onChange({...value,description:event.target.value})}/></FieldLabel>
  <FieldLabel name="计算条件" help="用于模型建设。数值、日期与阈值由决策引擎计算，缺失输入保留为未知。"><Input.TextArea aria-label="规则决策表达式" className="mono" rows={6} value={value.expression||''} onChange={event=>onChange({...value,expression:event.target.value})}/></FieldLabel>
  <FieldLabel name="判断目的"><Input.TextArea aria-label="规则判断目的" rows={2} maxLength={2000} value={governance.purpose||''} onChange={event=>patch({purpose:event.target.value})}/></FieldLabel>
  <FieldLabel name="业务依据与版本"><Input.TextArea aria-label="规则业务依据" rows={3} maxLength={4000} placeholder="填写制度名称、版本和条款，或约定的业务口径。" value={governance.businessBasis||''} onChange={event=>patch({businessBasis:event.target.value})}/></FieldLabel>
  <FieldLabel name="维护责任人"><Input aria-label="规则维护责任人" maxLength={120} value={governance.owner||''} onChange={event=>patch({owner:event.target.value})}/></FieldLabel>
  <div className="toolbar"><strong>参数来源说明</strong><Button icon={<PlusOutlined aria-hidden="true"/>} disabled={parameters.length>=100} onClick={()=>patch({parameterSources:[...parameters,{name:'',source:'request',reference:'',description:''}]})}>添加参数说明</Button></div>
  <Table size="small" pagination={false} scroll={{x:740}} rowKey={(_,index)=>String(index)} dataSource={parameters} columns={[
   {title:'参数名称',width:160,render:(_:unknown,row:Asset,index:number)=><Input aria-label={'参数名称 '+(index+1)} value={row.name} maxLength={120} onChange={event=>setParameter(index,{name:event.target.value})}/>},
   {title:'来源',width:160,render:(_:unknown,row:Asset,index:number)=><Select aria-label={'参数来源 '+(index+1)} style={{width:'100%'}} value={row.source} options={sources} onChange={source=>setParameter(index,{source,reference:''})}/>},
   {title:'来源字段或名称',width:220,render:(_:unknown,row:Asset,index:number)=>row.source==='request'?<Input aria-label={'参数来源名称 '+(index+1)} value={row.reference} maxLength={120} onChange={event=>setParameter(index,{reference:event.target.value})}/>:<Select aria-label={'参数来源引用 '+(index+1)} style={{width:'100%'}} value={row.reference||undefined} placeholder="选择来源" options={references(row)} onChange={reference=>setParameter(index,{reference})}/>},
   {title:'口径说明',width:240,render:(_:unknown,row:Asset,index:number)=><Input.TextArea aria-label={'参数口径说明 '+(index+1)} rows={1} maxLength={2000} value={row.description||''} onChange={event=>setParameter(index,{description:event.target.value})}/>},
   {title:'',width:50,render:(_:unknown,__:Asset,index:number)=><Button aria-label={'删除参数说明 '+(index+1)} type="text" danger icon={<DeleteOutlined aria-hidden="true"/>} onClick={()=>patch({parameterSources:parameters.filter((_,i)=>i!==index)})}/>},
  ]}/>
  <p className="field-help">此处记录参数口径；需要从数据版本计算参数时，请同时配置“数据版本输入关联”。</p>
  <FieldLabel name="读取字段"><Select aria-label="规则读取字段" mode="multiple" style={{width:'100%'}} options={fieldOptions} value={governance.readFields||[]} onChange={readFields=>patch({readFields})}/></FieldLabel>
  <FieldLabel name="结果用途字段" help="说明规则结果供哪些字段使用。规则计算不会自动修改对象，需要写入时须另行配置受控业务动作。"><Select aria-label="规则结果用途字段" mode="multiple" style={{width:'100%'}} options={fieldOptions} value={governance.resultFields||[]} onChange={resultFields=>patch({resultFields})}/></FieldLabel>
  <details><summary>高级输入常量</summary><FieldLabel name="规则默认输入"><JsonEditor valueMode="custom" label="规则输入常量" value={value.inputs||{}} onChange={inputs=>onChange({...value,inputs})}/></FieldLabel></details>
  <Alert type="info" showIcon message="规则说明与表达式随应用一起保存和发布，历史版本保留原来的计算口径。"/>
 </>;
}
