/** Stable route keys remain independent of the task-oriented presentation. */
export interface WorkspaceGroup {id:string;label:string;description:string;routes:readonly string[]}
export interface WorkspaceEntry {id:string;label:string;description?:string}

export const studioGroups:readonly WorkspaceGroup[]=[
 {id:'start',label:'工作概览',description:'继续当前工作',routes:['overview']},
 {id:'capabilities',label:'员工与素材',description:'设置数字员工和工作素材，再测试使用',routes:['assets','design-assets','harness','execution']},
 {id:'data',label:'连接数据',description:'连接来源，统一语义与口径',routes:['connections','ontologies','semantic-mappings','objects','semantic','knowledge','metrics']},
 {id:'build',label:'制作应用',description:'定义业务，组合配置并试运行',routes:['packages','domain-profiles','workbench','assemblies','strategies','application']},
 {id:'deliver',label:'运行交付',description:'组织任务，跟进并核验成果',routes:['collaboration','analytics','schedules','runs']},
 {id:'govern',label:'平台管理',description:'处理变更、权限与运行问题',routes:['changes','governance','system']}
];
export const businessGroups:readonly WorkspaceGroup[]=[
 {id:'start',label:'发起工作',description:'选择应用或助手开展工作',routes:['apps','assistant','collaboration','analytics']},
 {id:'follow',label:'跟进事项',description:'查看进度，处理变更与对账',routes:['tasks','changes','reconciliation']},
 {id:'results',label:'审核与成果',description:'核对依据，再查看交付',routes:['approvals','evidence','reports']}
];
/** An account holding only BUSINESS_USER uses these business routes (项目协作, 自助查询 and 业务页面 read-only; 变更与工单 and 待对账 for their own requests, reviewed by someone else); Core (BusinessUserSurface) answers 403 for the rest, so they are hidden rather than shown and refused. */
export const businessUserRoutes=new Set(['apps','assistant','collaboration','analytics','tasks','changes','reconciliation','reports']);
const staffRoles=['ADMIN','BUILDER','OPERATOR','REVIEWER','READER'];
export function businessUserOnly(roles:readonly string[]){return roles.includes('BUSINESS_USER')&&!roles.some(role=>staffRoles.includes(role));}
export function businessRouteAllowed(id:string,roles:readonly string[]){return !businessUserOnly(roles)||businessUserRoutes.has(id);}
export const reviewerStudioRoutes=new Set(['ontologies','assets','execution','system','domain-profiles','semantic-mappings','strategies']);
/** OPERATOR (业务人员) activates and rolls back strategies; it sees no other construction route. */
export const operatorStudioRoutes=new Set(['strategies']);
/** Route access is the union of what each held role allows; maintainers see every route. */
export function studioRouteAllowed(id:string,access:{canMaintain:boolean;roles:readonly string[]}){
 return access.canMaintain||(access.roles.includes('REVIEWER')&&reviewerStudioRoutes.has(id))||(access.roles.includes('OPERATOR')&&operatorStudioRoutes.has(id));
}

/** Filter permissions first; search must never reveal an inaccessible route. */
export function visibleWorkspaceGroups(groups:readonly WorkspaceGroup[],entries:readonly WorkspaceEntry[],query=''){
 const term=query.trim().toLocaleLowerCase('zh-CN'),byId=new Map(entries.map(entry=>[entry.id,entry]));
 return groups.map(group=>({...group,entries:group.routes.flatMap(id=>{
  const entry=byId.get(id);if(!entry)return [];
  const matches=!term||[group.label,entry.id,entry.label,entry.description].some(value=>String(value??'').toLocaleLowerCase('zh-CN').includes(term));
  return matches?[entry]:[];
 })})).filter(group=>group.entries.length>0);
}

export const packageEditorSections:readonly WorkspaceGroup[]=[
 {id:'model',label:'业务资料',description:'先设置需要处理的资料和字段，再补充检查要求。',routes:['objects','relationships','ontology']},
 {id:'data',label:'资料与检查',description:'连接字段映射，定义规则与计算。',routes:['mappings','rules']},
 {id:'execution',label:'安排工作',description:'选择工作技能、数字员工和处理顺序。',routes:['skills','agents','actions','workflows']},
 {id:'experience',label:'页面与报告',description:'配置业务入口、应用页面和交付报告。',routes:['businessApp','pages','report']},
 {id:'release',label:'检查与发布',description:'检查验收用例、关联配置和安组合配置置。',routes:['tests','metadata','source']}
];

export function sectionForRoute(groups:readonly WorkspaceGroup[],id:string){return groups.find(group=>group.routes.includes(id));}

export function businessTaskDetailStart(task:{status?:string;artifactId?:string}|undefined){
 if(task?.status==='WAITING_APPROVAL')return 'approval';
 return task?.artifactId?'result':'progress';
}
