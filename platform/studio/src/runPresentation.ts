import type {Data} from './api';

const kindLabels:Record<string,string>={collaboration:'项目协作',agent:'数字员工',action:'业务动作',workflow:'业务流程',harness:'会话运行'};
const clean=(value:unknown)=>String(value??'').replace(/\s+/g,' ').trim();

export function runSummary(run:Data):string{
 const result=run.result&&typeof run.result==='object'?run.result:{};
 return clean(run.summary||result.summary||run.error?.message||'');
}

function firstClause(value:string){return value.split(/[：:。；;\n]/)[0].trim();}
function collaborationTitle(summary:string){
 const clause=firstClause(summary);
 if(!clause)return '协作任务';
 return clause.replace(/^已完成/,'').replace(/^已交付/,'').replace(/^模型最终输出未符合产物协议/,'模型输出未符合产物协议')||'协作任务';
}

export function runDisplayTitle(run:Data,packages:Data[]=[]):string{
 const explicit=clean(run.title||run.name);if(explicit)return explicit;
 const summary=runSummary(run),kind=String(run.kind||'').toLowerCase();
 if(kind==='collaboration')return '项目协作 · '+collaborationTitle(summary);
 if(kindLabels[kind])return kindLabels[kind]+' · '+(clean(run.agentName||run.actionName||run.workflowName||run.agentId||run.actionId||run.workflowId)||'未指定目标');
 const pkg=packages.find(item=>item.id===run.packageId);
 if(pkg?.name)return pkg.name;
 if(run.mode==='model')return '模型任务';
 if(run.mode==='deterministic')return '规则任务';
 return '平台运行任务';
}

export function runDisplaySubtitle(run:Data,packages:Data[]=[]):string{
 const summary=runSummary(run),title=runDisplayTitle(run,packages);
 if(summary&&summary!==title)return summary;
 return '运行编号 · '+String(run.id||'').slice(0,12);
}

export function runKindLabel(run:Data):string{return kindLabels[String(run.kind||'').toLowerCase()]||'平台运行';}
