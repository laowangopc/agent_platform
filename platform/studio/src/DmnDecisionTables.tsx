import {useEffect,useMemo,useState} from 'react';
import {Alert,Button,Empty,Input,Select,Space,Table,Tag} from 'antd';
import {DeleteOutlined,PlusOutlined} from '@ant-design/icons';
import {editDecisionTable,readDecisionTables,type DecisionTableEdit} from './dmnTableModel';

const policies=[{value:'UNIQUE',label:'唯一命中'},{value:'FIRST',label:'按顺序取首条'},{value:'ANY',label:'命中结果须一致'},{value:'COLLECT',label:'收集所有命中'}];
const aggregations=[{value:'',label:'逐条返回结果'},{value:'COUNT',label:'统计命中条数'},{value:'SUM',label:'结果求和'},{value:'MIN',label:'取最小结果'},{value:'MAX',label:'取最大结果'}];
export default function DmnDecisionTables({xml,onChange}:{xml:string;onChange:(xml:string)=>void}){
 const [selected,setSelected]=useState(''),[error,setError]=useState('');
 const parsed=useMemo(()=>{try{return {tables:readDecisionTables(xml),error:''};}catch(e){return {tables:[],error:(e as Error).message};}},[xml]);
 const model=parsed.tables.find(table=>table.key===selected)||parsed.tables[0];
 useEffect(()=>{if(model&&model.key!==selected)setSelected(model.key);},[model?.key,selected]);
 function edit(change:DecisionTableEdit){if(!model)return;try{const next=editDecisionTable(xml,model.key,change);setError('');onChange(next);}catch(e){setError((e as Error).message);}}
 if(parsed.error)return <Alert type="warning" showIcon message={parsed.error}/>;
 if(!model)return <Empty description="当前模型没有可直接编辑的标准决策表。可以导入模型、使用样例，或在图形中建设决策。"/>;
 const numeric=model.outputTypes.length===1&&['number','integer'].includes(model.outputTypes[0]);
 return <div className="dmn-decision-tables">
  <Space wrap style={{marginBottom:16}}>
   <label>决策表 <Select aria-label="选择决策表" style={{minWidth:200}} value={model.key} options={parsed.tables.map(table=>({value:table.key,label:table.name}))} onChange={setSelected}/></label>
   <label>命中策略 <Select aria-label="决策表命中策略" style={{minWidth:180}} value={model.hitPolicy} options={[...policies,...(policies.some(policy=>policy.value===model.hitPolicy)?[]:[{value:model.hitPolicy,label:'现有策略：'+model.hitPolicy,disabled:true}])]} onChange={value=>edit({kind:'policy',value})}/></label>
   {model.hitPolicy==='COLLECT'&&<label>结果汇总 <Select aria-label="决策表结果汇总" style={{minWidth:180}} value={model.aggregation} options={aggregations.map(aggregation=>({...aggregation,disabled:!!aggregation.value&&(model.outputs.length!==1||(!numeric&&aggregation.value!=='COUNT'))}))} onChange={value=>edit({kind:'aggregation',value})}/></label>}
   <Button icon={<PlusOutlined aria-hidden="true"/>} disabled={model.rows.length>=200} onClick={()=>edit({kind:'add-row'})}>添加规则行</Button>
  </Space>
  <p className="field-help">每行先判断条件，再返回结果。条件用 - 表示任意值；文字结果请加英文双引号，null 表示未知。</p>
  {(error||parsed.error)&&<Alert type="warning" showIcon message={error||parsed.error} style={{marginBottom:12}}/>}
  <Table rowKey="id" size="small" pagination={false} dataSource={model.rows} scroll={{x:Math.max(650,(model.inputs.length+model.outputs.length)*200)}} columns={[
   {title:'顺序',width:65,render:(_:unknown,__:unknown,index:number)=>index+1},
   ...model.inputs.map((label,column)=>({title:<><Tag>条件</Tag>{label}</>,key:'input-'+column,width:210,render:(_:unknown,row:{inputs:string[]},index:number)=><Input.TextArea aria-label={'决策表第'+(index+1)+'行条件'+(column+1)} autoSize={{minRows:1,maxRows:5}} value={row.inputs[column]} onChange={event=>edit({kind:'cell',row:index,column,side:'input',value:event.target.value})}/>})),
   ...model.outputs.map((label,column)=>({title:<><Tag color="blue">结果</Tag>{label}</>,key:'output-'+column,width:230,render:(_:unknown,row:{outputs:string[]},index:number)=><Input.TextArea aria-label={'决策表第'+(index+1)+'行结果'+(column+1)} autoSize={{minRows:1,maxRows:5}} value={row.outputs[column]} onChange={event=>edit({kind:'cell',row:index,column,side:'output',value:event.target.value})}/>})),
   {title:'操作',width:70,render:(_:unknown,__:unknown,index:number)=><Button type="text" danger icon={<DeleteOutlined aria-hidden="true"/>} aria-label={'删除决策表第'+(index+1)+'行'} onClick={()=>edit({kind:'remove-row',row:index})}/>},
  ]}/>
 </div>;
}
