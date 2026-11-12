import {Alert,Collapse,Descriptions,Table,Tag} from 'antd';
import {Data} from './api';

const controls:Record<string,string>={'CTL-ONT-PROFILE':'支持范围','CTL-ONT-CONSISTENCY':'逻辑一致性','CTL-ONT-DATA':'数据约束','CTL-ONT-VIEW':'受检对象覆盖','CTL-ONT-CQ':'能力问题验收','CTL-INPUT-QUALITY':'输入质量','CTL-QUERY-COMPUTATION':'查询执行','CTL-QUERY-CONSISTENCY':'查询一致性','CTL-QUERY-DETERMINACY':'结论是否确定','CTL-QUERY-EXPLANATION':'结论依据'};
const results:Record<string,string>={pass:'通过',fail:'未通过',not_run:'未完成',not_applicable:'已确认不适用'};
const reasons:Record<string,string>={CHECK_PASSED:'实际检查满足要求',CHECK_FAILED:'实际结果未满足要求',EXECUTION_NOT_RUN:'尚未执行',EXECUTION_TIMEOUT:'执行超时',EXECUTION_INCOMPLETE:'执行未完成',EXECUTION_NOT_SUPPORTED:'当前不支持',EXECUTION_ERROR:'执行异常',EXECUTION_EVIDENCE_MISSING:'缺少可核验的执行证据',CONTROL_LIST_INCOMPLETE:'检查项清单不完整',NON_APPLICABILITY_NOT_CONFIRMED:'需要独立审核确认适用范围',CONFIRMED_NOT_APPLICABLE:'适用范围已有独立审核依据',CONDITION_NOT_RESOLVED:'适用条件尚未确定',UNKNOWN_EXECUTION_STATUS:'执行状态未识别',EXECUTION_OUTCOME_CONTRADICTION:'执行状态与结果不一致',LEGACY_VALIDATION_RECHECK_REQUIRED:'历史记录未按当前机制复核'};
export default function ControlGateResult({gate,quality,queries}:{gate?:Data;quality?:Data;queries?:Data[]}){
 const rows:Data[]=gate?.controls||[],targets:Data[]=quality?.targetCoverage||[];
 if(!gate&&!targets.length&&!queries?.length)return null;
 return <section aria-label="质量检查与使用条件" className="bottom-card">
  {gate&&<Alert type={gate.gateDecision==='eligible'?'success':'warning'} message={gate.gateDecision==='eligible'?'本次技术检查满足要求':'本次检查尚有阻断项'} description="这里只判断当前技术检查条件，业务批准和工具授权仍按原流程执行。"/>}
  <Collapse style={{marginTop:16}} items={[
   ...(rows.length?[{key:'checks',label:'逐项检查结果',children:<Table size="small" rowKey="controlId" dataSource={rows} pagination={{pageSize:6,hideOnSinglePage:true}} columns={[{title:'检查项',dataIndex:'controlId',render:(id:string)=>controls[id]||(id.startsWith('SCOPE-')?'空范围确认':'检查项完整性')},{title:'结果',dataIndex:'controlResult',render:(value:string)=><Tag color={value==='pass'?'success':value==='not_applicable'?'default':'warning'}>{results[value]||'状态未识别'}</Tag>},{title:'说明',dataIndex:'reasonCode',render:(value:string)=>reasons[value]||'请查看执行证据'}]}/>}]:[]),
   ...(targets.length?[{key:'targets',label:'哪些对象接受了检查',children:<Table size="small" rowKey="shapeIri" dataSource={targets} pagination={{pageSize:5,hideOnSinglePage:true}} scroll={{x:600}} columns={[{title:'约束',dataIndex:'shapeIri',render:(v:string)=>v.split(/[:/#]/).at(-1)},{title:'检查依据',dataIndex:'validationView',render:(v:string)=>v==='asserted'?'原始断言':'推导后视图'},{title:'应检对象',dataIndex:'expectedFocusNodes',render:(v:string[])=>v?.length?v.length+' 个':'按固定目标选择'},{title:'实际受检',dataIndex:'actualCount'},{title:'覆盖结果',dataIndex:'coverageStatus',render:(v:string)=>v==='COMPLETE'?'符合本次目标要求':v==='TARGET_COVERAGE_GAP'?'缺少应检对象':v==='SHAPE_DEACTIVATED'?'约束已停用':'空范围待确认'}]}/>}]:[]),
   ...(queries?.length?[{key:'queries',label:'能力问题的预期与实际',children:<Table size="small" rowKey="id" dataSource={queries} pagination={{pageSize:5,hideOnSinglePage:true}} columns={[{title:'检查编号',dataIndex:'id'},{title:'比较方式',dataIndex:'comparison',render:(v:string)=>({exact_set:'精确集合',multiset:'含重复的集合',ordered:'有序结果',numeric_tolerance:'数值容差',ask:'是否匹配',legacy_exact_values:'旧契约精确值'}[v]||'固定断言')},{title:'结果',dataIndex:'passed',render:(v:boolean)=>v?'满足预期':'不满足预期'},{title:'实际行数',dataIndex:'rows',render:(v:unknown[])=>v?.length??0}]}/>}]:[]),
   {key:'evidence',label:'检查依据与技术详情',children:<><Descriptions column={1} size="small" items={[{key:'scope',label:'判断范围',children:'当前技术候选'},{key:'binding',label:'绑定摘要',children:gate?.bindingDigest||'详见原运行'}]}/><pre className="json-view">{JSON.stringify({gate,quality,queries},null,2)}</pre></>}
  ]}/>
 </section>;
}
