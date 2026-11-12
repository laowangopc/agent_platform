/** UI metadata only. Examples never become defaults, permissions or runtime claims. */
import type {JsonKind,JsonObject} from './jsonEditorModel';
import {contractGuides} from './contractGuides';
export interface FieldGuide {
 key:string;label:string;kind:JsonKind;help:string;example?:any;required?:boolean;advanced?:boolean;
 options?:{value:any;label:string}[];minimum?:number;maximum?:number;integer?:boolean;
 profile?:string;itemKind?:JsonKind;secret?:boolean;defaultHint?:string;defaultValue?:any;
 preserveComplex?:boolean;
 valueEditor?:boolean;
}
export interface FormGuide {title:string;purpose:string;fields:FieldGuide[];extensible?:boolean;advancedTitle?:string}
const field=(key:string,label:string,kind:JsonKind,help:string,example?:any,rest:Partial<FieldGuide>={}):FieldGuide=>({key,label,kind,help,example,...rest});
const text=(key:string,label:string,help:string,example?:string,rest:Partial<FieldGuide>={})=>field(key,label,'string',help,example,rest);
const list=(key:string,label:string,help:string,example:any[]=[],rest:Partial<FieldGuide>={})=>field(key,label,'array',help,example,{itemKind:'string',...rest});
const object=(key:string,label:string,help:string,profile?:string,advanced=false)=>field(key,label,'object',help,undefined,{profile,advanced,preserveComplex:profile==='json-schema'});
const count=(key:string,label:string,help:string,example:number,maximum:number,advanced=false,minimum=1)=>field(key,label,'number',help,example,{minimum,maximum,integer:true,advanced});
const identity=[text('id','编号','后续配置通过此编号引用，使用英文、数字和连接符。','review-agent',{required:true}),text('name','名称','填写在列表中容易识别的业务名称。','需求整理助手')];
const schemaFields=[text('type','信息类型','通常使用对象，由字段清单定义业务输入。','object',{preserveComplex:true,options:[{value:'object',label:'对象'},{value:'array',label:'列表'},{value:'string',label:'文本'},{value:'boolean',label:'是 / 否'},{value:'number',label:'数字'},{value:'integer',label:'整数'}]}),object('properties','字段清单','每个字段包含类型、中文标题和示例。'),list('required','必填字段编号','只填写字段清单中实际存在的编号。',['customerId'],{advanced:true}),field('additionalProperties','允许额外字段','boolean','关闭时拒绝未声明的字段。',false,{advanced:true,preserveComplex:true})];
const http=[text('url','服务接口地址','填写完整接口地址；不包含账号、密钥或查询参数。','https://service.example/api/customers'),list('allowedHosts','允许访问的主机','只填写域名或 IP；还须在服务器许可范围内。',['service.example']),text('method','请求方法','按对接接口约定选择。','GET',{options:[{value:'GET',label:'查询'},{value:'POST',label:'提交'},{value:'PUT',label:'更新'},{value:'PATCH',label:'局部更新'},{value:'DELETE',label:'删除'}]}),count('timeoutSeconds','超时（秒）','一次接口调用的等待上限。',15,60,true),object('inputSchema','输入结构','声明本接口允许接收的字段。','json-schema',true),object('outputSchema','输出结构','声明响应结构，用于发现不兼容变化。','json-schema',true),object('secretHeaders','凭据环境变量引用','请求头名映射到服务器环境变量名；不要填写密钥值。',undefined,true),list('requestFields','允许发送的字段','限制可发往源系统的参数字段。',['customerId'],{advanced:true})];
const sql=[text('sql','参数化查询','使用固定 SQL 和租户参数，不能拼接用户输入。','SELECT * FROM customers WHERE tenant_id = %(_tenant)s'),list('allowedHosts','允许访问的主机','只填写数据库主机；服务器会再次检查许可范围。',['db.internal.example']),count('maxRows','最大返回行数','限制一次查询返回的数据量。',1000,10000,true),text('dsnEnv','服务器 DSN 变量','可选；使用管理员配置的环境变量名称。','CUSTOMER_DB_DSN',{advanced:true}),object('inputSchema','输入结构','声明查询参数的类型。','json-schema',true),object('outputSchema','输出结构','声明查询结果的结构。','json-schema',true)];
export const formGuides:Record<string,FormGuide>={
 ...contractGuides,
 'agent-definition':{title:'数字员工定义',purpose:'说明要完成的工作，并选择本应用中已配置的工作技能。',fields:[...identity,text('instructions','角色与任务说明','写清目标、处理方法、产出和信息不足时的处理方式。','整理用户需求，先确认使用角色和业务流程，再输出需求摘要与待确认问题。'),list('skillIds','可用工作技能编号','引用当前应用中的工作技能；指引加载与工具执行分别留证。',['requirements-analysis']),object('budget','执行预算','一般沿用运行默认值，需要时限制步骤、用量和时限。','agent-budget',true),object('collaboration','专家协作','仅引用同包中的其他数字员工，不会新增权限。','agent-collaboration',true)]},
 'skill-definition':{title:'工作技能 定义',purpose:'说明完成方法、输入输出和允许使用的工具。',fields:[...identity,text('instructions','作业方法','写明步骤、判断条件及完成标准。','读取需求，列出用户故事、验收条件和缺失信息。'),list('toolIds','工具编号','引用已登记且获授权的工具。',['knowledge.search']),object('inputSchema','输入结构','定义调用工作技能时需要的字段。','json-schema',true),object('outputSchema','输出结构','定义工作技能应返回的字段。','json-schema',true),list('dependencies','关联配置工作技能','当前包内需要先提供的其他工作技能编号。',[],{advanced:true}),text('version','工作技能版本','需要固定工作技能引用时使用三段数字版本。','1.0.0',{advanced:true}),text('description','用途说明','描述什么任务适合使用此工作技能。','将需求对话整理为可验收的需求清单。',{advanced:true}),object('skillSpec','可执行步骤','需要步骤编排时在处理步骤编辑器配置。','sop-definition',true)]},
 'agent-budget':{title:'执行预算',purpose:'可沿用运行默认值；下面的范围与 Worker 发布校验一致。',fields:[count('maxSteps','最大步骤数','一次任务可执行的推理步骤上限。',8,12),count('maxToolCalls','最大工具调用次数','限制一次任务中的实际工具调用。',12,32),count('timeoutSeconds','超时（秒）','任务运行时限，超过后保留已完成记录。',120,180),count('maxTokens','最大文字用量数','一次任务的模型用量上限，最终受服务器限制。',8192,100000,true)]},
 'agent-collaboration':{title:'专家协作',purpose:'没有协作需求时保持未配置。',fields:[list('agents','协作数字员工编号','仅选择本包其他数字员工，不能引用自己。',['architecture-reviewer']),count('maxDepth','最大协作深度','限制嵌套委派层数。',2,3,true,0)]},
 'evaluation-policy':{title:'发布前检查',purpose:'选择与实际执行方式一致的评测依据。',fields:[text('requiredMode','必需评测模式','模型效果需要真实模型任务，确定性用例不能代替。','deterministic',{options:[{value:'deterministic',label:'确定性工具与规则'},{value:'model',label:'真实模型任务'}]}),count('minimumCases','最少用例数','至少需要多少条真实已完成任务通过断言。',1,100)]},
 'connection-http':{title:'HTTP 连接',purpose:'填写目标接口和主机，凭据在独立区域维护。保存本身不访问外部服务。',fields:[...http,text('openapiUrl','接口规范地址','可选，用于发现已提供的 OpenAPI 接口。','https://service.example/openapi.json',{advanced:true})]},
 'connection-mcp':{title:'MCP 连接',purpose:'使用已授权的 MCP 服务地址；保存本身不调用工具。',fields:[http[0],http[1],text('toolName','固定工具名称','可选；关联需要调用的服务端工具。','search_customers'),field('acceptSchemaDrift','接受契约变化','boolean','仅在核对服务端契约后调整。',false,{advanced:true})]},
 'connection-postgresql':{title:'PostgreSQL 连接',purpose:'查询配置与数据库凭据分别维护，租户范围由平台注入。',fields:sql},
 'connection-mysql':{title:'MySQL 连接',purpose:'查询配置与数据库凭据分别维护，租户范围由平台注入。',fields:sql},
 'connection-sqlite':{title:'SQLite 连接',purpose:'使用平台运行服务器许可目录中的数据库。',fields:[text('root','许可根目录','填写运行服务器上已经批准的绝对目录。','/srv/uap-data'),text('database','数据库相对路径','相对于许可根目录，不能越界。','customers.sqlite'),text('sql','参数化查询','只读查询须包含租户参数。','SELECT * FROM customers WHERE tenant_id = :_tenant'),count('maxRows','最大返回行数','限制一次读取量。',1000,10000,true)]},
 'connection-csv':{title:'CSV 连接',purpose:'读取运行服务器上已批准目录中的数据文件。',fields:[text('root','许可根目录','填写运行服务器上已批准的绝对目录。','/srv/uap-data'),text('path','文件相对路径','相对于许可根目录；本机路径不能代表服务器已有文件。','imports/customers.csv'),text('tenantColumn','租户列名','填写 CSV 中用于隔离租户的实际列名。','tenant_id'),object('filters','固定筛选条件','只读取满足这些字段值的记录。',undefined,true),count('maxRows','最大返回行数','限制一次读取量。',1000,10000,true)]},
 'secrets-http':{title:'HTTP 凭据',purpose:'仅填写本次新增或替换的凭据；已保存内容不回显。',fields:[object('headers','认证请求头','按服务约定填写，例如 Authorization 对应 Bearer 后接访问令牌。','secret-headers') ]},
 'secrets-database':{title:'数据库凭据',purpose:'由服务端加密保存；不写入连接配置或示例。',fields:[text('dsn','数据库连接串','使用对应数据库的连接串；输入值以密码控件显示。','postgresql://user:<password>@db.internal.example:5432/business',{secret:true})]},
 'secret-headers':{title:'认证请求头',purpose:'字段名按服务约定；示例不是实际凭据。',extensible:true,fields:[text('Authorization','Authorization','常见格式为 Bearer 后加一个空格及访问令牌。','Bearer <访问令牌>',{secret:true})]},
 'json-schema':{title:'数据结构',purpose:'填写中文标题、字段说明和业务示例，调用方将据此生成填写引导。',extensible:true,fields:schemaFields},
 'package-options':{advancedTitle:'安装设置',title:'应用更多设置',purpose:'仅在需要发布到业务工作台或固定安装协议时调整；对象和工作技能在制作应用逐项配置。',fields:[text('version','应用版本','发布版本固定保留，修改时创建新的草稿版本。','0.1.0',{required:true}),object('businessApp','业务入口','控制业务人员看到的名称、说明和示例问题。','business-app'),text('protocolVersion','组合配置协议','普通应用可沿用原协议；行业组合配置按既有接入规范选择。','1.0',{advanced:true,options:[{value:'1.0',label:'原有包协议 1.0'},{value:'2.0',label:'领域组合配置协议 2.0'}]}),text('packageKind','包用途','协议 2.0 时须明确行业公共包或业务应用包。','application',{advanced:true,options:[{value:'application',label:'业务应用包'},{value:'industry',label:'行业公共包'}]})]},
 'business-app':{advancedTitle:'运行设置',title:'业务入口',purpose:'面向业务人员的名称、说明和示例，不需填写技术运行记录。',fields:[text('name','业务应用名称','业务工作台显示的应用名称，留空沿用应用名称。','客户资料核对'),text('description','业务说明','说明应用能处理的事项及交付结果。','核对客户资料，输出缺失材料和风险提示。'),list('samplePrompts','示例业务问题','用于帮助业务人员发起工作；每项一个完整问题。',['整理本次客户资料，列出还需补充的材料。']),text('agentId','默认数字员工编号','引用本应用内已配置的数字员工。','customer-reviewer',{advanced:true}),text('mode','执行策略','模型模式使用平台内配置的模型。','deterministic',{advanced:true,options:[{value:'deterministic',label:'确定性工具与规则'},{value:'model',label:'模型驱动数字员工'}]}),field('enabled','启用业务应用','boolean','开启后仍需按原流程发布并授权。',true,{advanced:true}),field('hidden','隐藏目录入口','boolean','只影响展示，不能替代授权。',false,{advanced:true}),object('inputSchema','业务输入结构','业务字段及示例由建设人员维护。','json-schema',true)]},
 'design-system':{title:'设计规范',purpose:'维护作品须遵循的视觉规则；来源、许可和验证记录继续保留。',fields:[text('name','规范名称','用可识别的品牌或设计方向命名。','企业清晰蓝'),text('description','适用说明','写明适用作品和需要遵循的表达要求。','适合数据密集的业务工作台，突出操作层级与状态。'),object('tokens','视觉变量','颜色、字体、间距等取值需与实际模板兼容。','design-tokens'),text('density','布局密度','按当前规范填写，实际效果需通过预览核对。','comfortable',{advanced:true}),list('components','适用组件','记录此规范覆盖的组件类别。',['button','table','form'],{advanced:true}),object('states','交互状态','定义焦点、错误、禁用等状态的视觉规则。',undefined,true),object('accessibility','可访问要求','键盘操作、对比度和减少动效要求。',undefined,true)]},
 'design-tokens':{title:'视觉变量',purpose:'示例仅作格式参考，修改后通过模板预览核对实际效果。',extensible:true,fields:[text('accent','强调色','填写 CSS 颜色值。','#245ee7'),text('background','页面背景','填写 CSS 颜色值。','#f5f8fa'),text('ink','正文颜色','确保与背景有足够对比度。','#202a32'),text('font-body','正文字体','填写 CSS font-family，未安装字体不会自动下载。','"Microsoft YaHei", sans-serif',{advanced:true}),text('gap','基础间距','填写带单位的长度。','20px',{advanced:true}),text('radius','圆角','填写带单位的长度。','8px',{advanced:true})]},
 'creative-skill':{title:'创作 工作技能',purpose:'维护作业方法及完成标准，工具是否执行以处理记录为准。',fields:[text('name','工作技能 名称','按它能完成的工作命名。','网页交互检查'),text('description','适用说明','说明使用场景和产出。','检查页面筛选、表单校验和详情交互。'),text('instructions','作业方法','说明步骤、工具、判断条件和完成标准。','打开页面，执行筛选与表单校验，保留截图及检查结果。'),object('inputSchema','输入结构','说明此工作技能需要哪些任务信息。','json-schema',true),object('outputSchema','输出结构','说明需要交付的结果字段。','json-schema',true),object('execution','工具与执行约定','填写当前插件实际支持的运行时、工具和权限；不会因文字声明自动安装。','creative-execution',true)]},
 'design-template':{title:'通用模板',purpose:'维护可加工的底稿和适用范围，源码与实际预览继续通过原机制交付。',fields:[text('name','模板名称','说明底稿的布局和适用任务。','客户资料台账'),text('description','适用说明','写明可改区域、保留结构及使用场景。','用于客户资料查询与详情展示，允许调整业务字段和示例数据。'),text('layout','布局类型','沿用当前处理程序支持的模板类别。','ledger',{options:[{value:'ledger',label:'台账与列表'},{value:'form-detail',label:'表单与详情'},{value:'kanban',label:'看板'}]}),text('body','HTML 底稿','维护模板页面结构，实际执行仍需源码检查与浏览器验证。','<main><h1>客户资料</h1></main>',{advanced:true}),text('css','样式底稿','沿用模板的 文字用量 约定，不自动套用任意设计规范。','main { padding: var(--gap); }',{advanced:true}),text('script','交互脚本','仅修改当前模板允许的交互；保存不执行脚本。','document.querySelector("h1").textContent = "客户资料";',{advanced:true}),list('mutableRegions','可修改区域','采用模板实际声明的区域名。',['business-content'],{advanced:true}),list('components','使用组件','记录模板的组成。',['table','dialog'],{advanced:true})]},
 'plugin-workflow':{title:'任务能力',purpose:'维护任务说明和已有执行契约，工作流调用与权限仍由平台验证。',fields:[text('name','任务能力名称','使用者能理解的工作名称。','Web Demo 制作'),text('description','适用说明','说明输入、工作步骤和交付成果。','从文本需求生成静态源码，检查交互并保存归档证据。'),list('stages','任务步骤','填写此处理程序实际支持的步骤编号，不能凭名称增加执行能力。',['requirements.parse','design.contract','source.generate'],{advanced:true}),object('defaults','默认资源引用','引用已发布资源的精确版本。','plugin-defaults',true),object('resourceLimits','运行预算','已有处理程序预算，不能超过服务器上限。','plugin-limits',true),object('qualityContract','检查约定','说明实际检查项和需要保留的证据。','quality-contract',true)]},
};

// Verified executor/facade defaults, deliberately separate from illustrative examples.
const actualDefaults:Record<string,Record<string,any>>={
 'agent-budget':{maxSteps:6,maxToolCalls:16,maxTokens:20000,timeoutSeconds:90},
 'agent-collaboration':{agents:[],maxDepth:2},
 'evaluation-policy':{requiredMode:'deterministic',minimumCases:1},
 'connection-http':{method:'GET',timeoutSeconds:15},
 'connection-mcp':{acceptSchemaDrift:false},
 'connection-postgresql':{maxRows:1000},'connection-mysql':{maxRows:1000},
 'connection-sqlite':{maxRows:1000},'connection-csv':{maxRows:1000,filters:{}},
 'business-app':{mode:'deterministic',enabled:true,hidden:false,samplePrompts:[]},
 'json-schema':{additionalProperties:true},'package-options':{protocolVersion:'1.0'},
};
for(const [profile,values] of Object.entries(actualDefaults))for(const f of formGuides[profile].fields)if(Object.hasOwn(values,f.key))f.defaultValue=values[f.key];

export const labelGuides:Record<string,{help:string;example?:string}>={
 '标识':{help:'供其他配置引用，使用英文、数字及连接符；名称可用中文。',example:'customer-review'},
 '名称':{help:'使用能反映用途的业务名称。',example:'客户资料核对'},
 '版本':{help:'使用三段数字，已发布版本内容固定保留。',example:'1.0.0'},
 '说明':{help:'说明适用场景、要完成的工作和交付结果。',example:'核对客户资料，输出缺失材料清单。'},
 '角色与任务说明':{help:'写明目标、处理步骤、输出和信息不足时的做法。',example:'先核对客户资料，再列出缺项；没有依据时标明待确认，不推测结论。'},
 '方法说明':{help:'说明输入、处理方法、工具和完成标准。',example:'读取需求 → 拆分用户故事 → 编写可验证的验收条件。'},
 '任务要求':{help:'说明本次目标、已有材料和期望结果。',example:'整理本次客户需求，输出需求清单、验收条件及待确认问题。'},
 '业务说明':{help:'面向使用者说明应用能处理的事项。',example:'根据客户资料整理缺失材料，并保留来源依据。'},
 '正文':{help:'填写实际内容；示例只说明格式。',example:'本项能力用于整理需求，交付结构化需求清单。'},
 '连接标识':{help:'填写已保存连接的稳定编号。',example:'customer-data'},
 '服务端能力标识':{help:'引用平台已登记且获准使用的工具。',example:'knowledge.search'},
 '稳定逻辑能力标识':{help:'填写在能力目录中登记的稳定编号。',example:'customer.lookup'},
 '结果记录路径':{help:'填写接口响应中实际指向记录列表的路径。',example:'result.rows'},
 '源记录标识字段':{help:'填写源记录中可稳定区分一条记录的字段。',example:'customerId'},
 '计算结果名称':{help:'供后续规则引用，不能使用保留变量名。',example:'totalAmount'},
 '计算条件':{help:'使用已关联的输入变量编写表达式；未知值不会默认通过。',example:'amount >= 1000'},
 '判断条件':{help:'条件成立、失败和未知应分别处理。',example:'input.amount > 0'},
 '报告标题':{help:'填写成果页面上展示的标题。',example:'客户资料核对报告'},
 '示例业务问题':{help:'每项一个完整请求，帮助使用者开始工作。',example:'核对本次客户资料并列出缺失材料。'},
 '输出断言':{help:'针对真实已完成任务的结果字段定义检查条件。',example:'result.summary 字段必须存在'},
 '审核说明':{help:'写明核对了什么、依据和处理意见。',example:'已核对字段与接口契约，剩余缺项为……'},
 '修改说明':{help:'说明本次修改的原因及影响。',example:'补充资料来源说明，不改变原业务结论。'},
 '业务原因':{help:'填写本次事项的实际触发原因及依据。',example:'客户提交了新版材料，需要重新核对有效期。'},
 '相对路径':{help:'相对于当前包根目录，不能包含越界路径。',example:'ontology/customer.ttl'},
 '官方来源地址':{help:'填写可定位原始依据的完整地址。',example:'https://standards.example/specification'},
 '许可证或权利说明':{help:'记录实际许可及使用范围，不用推测替代。',example:'MIT；保留原版权与许可声明。'},
 '维护责任人':{help:'填写实际负责核对和维护此定义的人员或团队。',example:'客户服务产品组'},
 '责任团队':{help:'记录维护责任，配置不会自动授予工具权限。',example:'平台研发组'},
};
const alias:Record<string,string>={'资产标识':'编号','本体包标识':'编号','模板标识':'编号','组件标识':'编号','中文名称':'名称','领域名称':'名称','模板名称':'名称','安装名称':'名称','事项名称':'名称','日程名称':'名称','任务说明':'任务要求','处理事项':'任务要求','步骤名称':'名称','业务应用名称':'名称','评测名称':'名称','变更原因':'业务原因','操作原因':'业务原因','核验说明':'审核说明','审核意见':'审核说明','修订注释':'修改说明'};
export function labelGuide(name:string):{help:string;example?:string}|undefined {
 const explicit=labelGuides[name]??labelGuides[alias[name]];if(explicit)return explicit;
 if(/(?:URI|IRI)/.test(name))return {help:'填写完整业务含义编号，需与业务规则中的概念或属性一致。',example:'urn:example:Customer'};
 if(/(?:说明|依据|原因|意见)$/.test(name))return {help:'填写实际内容和适用依据，未知项保持待确认。',example:'来源：需求记录；适用范围：客户资料核对；待确认：资料有效期。'};
 if(/(?:名称|标题)$/.test(name))return labelGuides['名称'];
 if(/(?:标识|编号)$/.test(name))return {help:'填写对应对象已有的准确编号；用于接口引用的编号不能使用名称代替。',example:'customer-review'};
 return undefined;
}
export function resolveGuide(label:string,value:JsonObject,explicit?:string):FormGuide|undefined {
 if(explicit)return formGuides[explicit];
 if(label==='执行预算'||'maxSteps' in value||'maxToolCalls' in value&&'maxTokens' in value)return formGuides['agent-budget'];
 if(label.includes('评测策略')||'requiredMode' in value)return formGuides['evaluation-policy'];
 if(label==='专家协作')return formGuides['agent-collaboration'];
 if(label.includes('字段说明')||label.includes('输入结构')||label.includes('输出结构')||value.type==='object'&&value.properties)return formGuides['json-schema'];
 return undefined;
}
export function guideIssue(value:JsonObject,guide:FormGuide):string|undefined {
 for(const f of guide.fields){const v=value[f.key];if(f.valueEditor)continue;if(f.required&&(v===undefined||v===null||v===''))return '请填写'+f.label+'。';if(v===undefined)continue;
  const actual=v===null?'null':Array.isArray(v)?'array':typeof v;
  if(f.preserveComplex&&actual!==f.kind)continue;
  if(actual!==f.kind)return f.label+'应填写'+({string:'文本',number:'数字',boolean:'是或否',array:'列表',object:'对象',null:'空值'}[f.kind])+'。';
  if(f.options&&(Array.isArray(v)?v.some(item=>!f.options!.some(o=>o.value===item)):!f.options.some(o=>o.value===v)))return '请为'+f.label+'选择支持的选项。';
  if(typeof v==='number'&&(f.integer&&!Number.isInteger(v)||f.minimum!==undefined&&v<f.minimum||f.maximum!==undefined&&v>f.maximum))return f.label+'超出允许范围。';
  if(f.itemKind&&Array.isArray(v)&&v.some(x=>(Array.isArray(x)?'array':typeof x)!==f.itemKind))return f.label+'的列表项类型不正确。';
  if(f.profile&&typeof v==='object'){if(Array.isArray(v)){for(const item of v){if(!item||typeof item!=='object'||Array.isArray(item))return f.label+'需要对象条目。';const nested=guideIssue(item,formGuides[f.profile]);if(nested)return nested;}}else{const nested=guideIssue(v,formGuides[f.profile]);if(nested)return nested;}}
 }return undefined;
}
export function partitionBusinessFields(schema:JsonObject):{basic:[string,any][];advanced:[string,any][]} {
 const rows=Object.entries(schema.properties||{}),required=new Set(schema.required||[]),basic:[string,any][]=[],advanced:[string,any][]=[];
 for(const row of rows){const [key,f]=row as [string,JsonObject];if(required.has(key)||f['x-ui-level']==='basic')basic.push(row);else if(f['x-ui-level']==='advanced'||basic.length>=6)advanced.push(row);else basic.push(row);}
 return {basic,advanced};
}
export function businessExample(field:JsonObject):string|undefined {
 const value=field.examples?.[0];return value!==undefined?(typeof value==='object'?JSON.stringify(value):String(value)):field.format==='date'?'2026-11-06':field.type==='integer'?'3':field.type==='number'?'1000.5':undefined;
}
