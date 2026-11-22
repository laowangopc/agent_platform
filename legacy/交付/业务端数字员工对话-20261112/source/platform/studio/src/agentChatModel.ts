import type {Data} from './api';
export const chatToolNames:Record<string,string>={
 'bank.recommend.prepare':'查询资料与规则判断','semantic.shacl.validate':'检查合规条件','strategy.rank':'计算推荐顺序','recommendation.deliver':'整理结果与依据',
 'knowledge.search':'检索知识资料','semantic.query':'查询业务关系','ontology.query':'查询业务规则','document.draft':'制作文档'
};
export const chatEventNames:Record<string,string>={started:'开始处理',context:'整理本次资料',plan:'确定处理步骤','tool-started':'开始调用工具','tool-completed':'工具返回结果','skill-completed':'技能执行完成','skill-step-started':'开始处理步骤','skill-step-completed':'处理步骤完成',completed:'本轮处理完成',failed:'本轮处理失败',paused:'已暂停',resumed:'继续处理'};
export function chatOutcome(run:Data){
 if(run.status==='FAILED')return {label:'处理失败',tone:'error'};
 if(['CREATED','RUNNING','APPROVED'].includes(run.status))return {label:'正在处理',tone:'processing'};
 const state=run.decision?.state;
 if(state==='NEED_INPUT')return {label:'等待补充',tone:'warning'};
 if(state==='NEED_DATA'||run.status==='PARTIAL')return {label:'部分完成',tone:'warning'};
 if(state==='NO_MATCH')return {label:'暂无符合结果',tone:'default'};
 return {label:run.status==='COMPLETED'?'已完成':run.status==='CANCELLED'?'已停止':'已记录',tone:run.status==='COMPLETED'?'success':'default'};
}
export function appendChatEvents(old:Data[],next:Data[]){const seen=new Set(old.map(e=>e.seq));return [...old,...next.filter(e=>!seen.has(e.seq))].slice(-300);}
export function processLabel(event:Data){return chatToolNames[event.data?.capabilityId]||chatEventNames[event.type]||'执行记录';}
export function ruleCountLabel(counts:Data){return [['TRUE','通过'],['FALSE','不通过'],['UNKNOWN','未知']].filter(([k])=>counts[k]!==undefined).map(([k,label])=>`${counts[k]} 项${label}`).join(' · ');}
