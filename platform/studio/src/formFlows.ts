export interface FlowGroup {key:string;label:string;fields:string[];oneOf?:string[];}
export interface FormFlow {groups:FlowGroup[];required:string[];contentGroup:string;}
const group=(key:string,label:string,fields:string[],oneOf?:string[]):FlowGroup=>({key,label,fields,oneOf});
export const formFlows={
 resource:{required:['资源类别','资源编号','名称','版本','来源定义'],contentGroup:'content',groups:[group('basic','基本信息',['资源类别','资源编号','名称','版本']),group('content','工作内容',['从已发布应用导入','来源定义','工作设置']),group('quality','完成标准',['发布前检查'])]},
 connection:{required:['连接编号','连接名称','连接类型','授权范围'],contentGroup:'config',groups:[group('basic','基本信息',['连接编号','连接名称','连接类型']),group('config','连接配置',['连接配置']),group('access','访问设置',['授权范围','服务端凭据'])]},
 schedule:{required:['日程名称','应用与版本','数据版本','业务助手','执行频率','时区','间隔分钟数','每天执行时间'],contentGroup:'task',groups:[group('basic','选择应用',['日程名称','应用与版本','说明']),group('data','选择数据',['数据版本','业务助手']),group('timing','执行安排',['执行频率','时区','间隔分钟数','每天执行时间']),group('task','处理内容',['处理事项','业务参数','日程高级参数'])]},
 ontology:{required:['业务概念与规则编号','版本','名称'],contentGroup:'definition',groups:[group('basic','基本信息',['业务概念与规则编号','版本','名称']),group('definition','规则内容',['业务概念与规则定义'])]},
 domain:{required:['资源编号','中文名称','版本'],contentGroup:'definition',groups:[group('basic','基本信息',['资源编号','中文名称','版本']),group('definition','业务配置',[])]},
 change:{required:['业务应用','事项模板','对象类别','业务对象','源系统对象编号','源系统记录版本','业务原因'],contentGroup:'content',groups:[group('basic','选择事项',['业务应用','事项模板']),group('target','确认对象',['对象类别','业务对象','源系统对象编号','源系统记录版本']),group('reason','说明依据',['业务原因','已核验材料']),group('content','填写内容',[])]},
 changeTemplate:{required:['模板编号','版本','模板名称'],contentGroup:'definition',groups:[group('basic','基本信息',['模板编号','版本','模板名称']),group('definition','模板内容',['模板可工作设置'])]},
 material:{required:['业务应用','材料所在数据版本','材料类别'],contentGroup:'source',groups:[group('basic','材料归属',['业务应用','材料所在数据版本','材料类别']),group('source','材料来源',['原始文档','材料对象编号','材料对应的源业务对象编号'],['原始文档','材料对象编号']),group('note','核验说明',['有效期','核验说明'])]},
 session:{required:['业务应用','已发布应用','数字员工'],contentGroup:'settings',groups:[group('basic','选择应用',['业务应用','已发布应用','数字员工','事项名称']),group('settings','会话设置',['启用我保存的记忆笔记','上下文字符上限','保留最近对话条数'])]},
 context:{required:['上下文编号','版本'],contentGroup:'definition',groups:[group('basic','基本信息',['上下文编号','版本']),group('definition','字段含义',['字段含义（高级配置）','数据交换 上下文字段含义'])]},
 user:{required:[],contentGroup:'access',groups:[group('basic','用户资料',['平台用户编号','显示名称','邮箱']),group('access','权限与身份',['平台角色','账户状态','登录身份发行方','登录账号编号'])]},
 report:{required:[],contentGroup:'content',groups:[group('content','修订内容',['修订注释','模板附加变量']),group('note','修改说明',['修改说明'])]},
 policy:{required:['账号编号'],contentGroup:'policy',groups:[group('basic','选择账号',['账号编号']),group('policy','访问范围',['策略定义'])]},
 metric:{required:['指标编号','版本','指标名称','数据版本','业务对象','计算方式'],contentGroup:'explanation',groups:[group('basic','基本信息',['指标编号','版本','指标名称']),group('calculation','计算范围',['数据版本','业务对象','计算方式','计算字段','允许的分组维度']),group('explanation','业务说明',['业务说明','口径来源'])]},
} satisfies Record<string,FormFlow>;
export type FormFlowId=keyof typeof formFlows;
export function cleanFieldName(name:string){return name.replace(/（可选）|\(可选\)/g,'');}
export function missingFormValue(value:unknown):boolean{return value===undefined||value===null||typeof value==='string'&&!value.trim()||Array.isArray(value)&&value.length===0;}
export function requiredFieldIssue(name:string,value:unknown):string|undefined{
 if(missingFormValue(value))return '请填写'+name+'。';
 if(['资源编号','连接编号','业务概念与规则编号','模板编号','上下文编号'].includes(name)&&!/^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$/.test(String(value)))return name+'须以字母或数字开头，使用字母、数字、点、下划线或连接符。';
 if(name==='版本'&&!/^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$/.test(String(value)))return '版本请使用三段数字，如 1.0.0。';
 return undefined;
}
export function flowGroupFor(profile:FormFlow,label:string){return profile.groups.find(g=>g.fields.includes(cleanFieldName(label)))?.key??profile.contentGroup;}
