import type {FieldGuide,FormGuide} from './formGuidance';
const t=(key:string,label:string,required=false,advanced=false):FieldGuide=>({key,label,kind:'string',help:'填写本次实际采用的'+label+'。',required,advanced});
const n=(key:string,label:string,minimum=0,advanced=false):FieldGuide=>({key,label,kind:'number',help:'按实际执行要求设置'+label+'。',minimum,advanced});
const b=(key:string,label:string,advanced=false):FieldGuide=>({key,label,kind:'boolean',help:'明确本次设置，未配置时沿用原有约定。',advanced});
const a=(key:string,label:string,profile?:string,advanced=false):FieldGuide=>({key,label,kind:'array',itemKind:profile?'object':'string',profile,help:'逐项维护'+label+'，保留原顺序。',advanced});
const o=(key:string,label:string,profile?:string,advanced=false):FieldGuide=>({key,label,kind:'object',profile,help:'维护'+label+'；仅填写本次需要的设置。',advanced,preserveComplex:true});
const s=(key:string,label:string,options:[string,string][],advanced=false):FieldGuide=>({...t(key,label,false,advanced),options:options.map(([value,label])=>({value,label}))});
const g=(title:string,fields:FieldGuide[],extra:Partial<FormGuide>={}):FormGuide=>({title,purpose:'按已提供的字段和执行约定填写'+title+'。',fields,...extra});
const roles=[['ADMIN','管理员'],['BUILDER','平台建设人员'],['OPERATOR','业务人员'],['REVIEWER','审核人员']] as [string,string][];
const choices=(key:string,label:string,values:[string,string][],advanced=false)=>({...a(key,label,undefined,advanced),options:values.map(([value,label])=>({value,label}))});
const schema=(key:string,label:string,advanced=false)=>o(key,label,'json-schema',advanced);
export const contractGuides:Record<string,FormGuide>={
 'page-query':g('页面筛选',[t('objectId','指定记录编号'),o('filter','字段筛选值')]),
 'page-binding':g('页面数据设置',[t('objectType','来源对象编号'),o('query','查询条件','page-query'),o('filter','额外字段筛选值'),a('columns','显示字段编号'),t('groupBy','分组字段'),t('valueField','数值字段'),s('aggregate','统计方式',[['sum','求和'],['avg','平均值'],['min','最小值'],['max','最大值'],['count','记录数']]),s('scope','统计范围',[['all','符合条件的记录'],['selected','选中记录']]),n('precision','小数位数'),n('pageSize','每页条数',1)]),
 'mapping-source':g('资料时间与来源',[t('timeZone','资料时区'),t('watermarkField','更新时间字段'),t('sourceSystem','来源系统'),t('description','来源说明')]),
 'mapping-field':g('字段取值',[t('path','来源字段路径'),t('expression','转换表达式'),t('type','目标类型'),t('unit','单位'),t('currency','币种')]),
 'sop-definition':g('工作步骤',[t('schemaVersion','步骤协议版本'),t('entryStepId','入口步骤编号'),a('steps','处理步骤','sop-step'),a('inputSemanticBindings','输入含义关联','semantic-binding',true),a('outputSemanticBindings','输出含义关联','semantic-binding',true)]),
 'sop-step':g('处理步骤',[t('id','步骤编号',true),s('type','步骤类型',[['tool','读取工具'],['rule','核对规则'],['skill','调用技能'],['bind','整理内容'],['validate','检查结构'],['condition','条件分支'],['assert','核验条件'],['return','交付结果']]),t('name','步骤名称'),t('toolId','工具编号'),t('ruleId','规则编号'),t('skillId','技能编号'),o('inputs','步骤输入'),o('values','输出取值'),schema('schema','检查结构',true),{key:'value',label:'处理内容',kind:'object',valueEditor:true,help:'选择输入引用或实际内容。'},t('expression','判断条件'),t('next','后续步骤编号'),t('onTrue','成立时的步骤'),t('onFalse','不成立时的步骤'),t('onUnknown','信息不足时的步骤')]),
 'semantic-binding':g('含义关联',[t('path','资料路径',true),t('conceptIri','业务概念编号'),t('propertyIri','业务属性编号'),t('unit','单位'),t('currency','币种')]),
 'assertion':g('结果检查项',[t('path','检查结果路径',true),s('operator','检查方式',[['exists','存在'],['eq','等于'],['contains','包含']]),{key:'expected',label:'期望内容',kind:'string',help:'按实际数据类型填写期望内容。',valueEditor:true}]),
 'golden-case':g('验收用例',[t('id','用例编号'),t('name','用例名称'),o('inputs','输入值'),o('expected','预期判断结果'),a('assertions','结果检查','assertion',true)]),
 'access-policy':g('用户访问范围',[{...b('enabled','允许访问'),required:true},choices('roles','保留角色',roles),a('packageIds','允许的应用编号'),a('objectTypes','允许的对象类型'),o('objectIds','各对象类型允许的记录编号'),a('deniedActions','禁止操作编号',undefined,true),a('automaticCapabilities','允许自动执行的能力',undefined,true),a('serviceDomainIds','允许的服务域',undefined,true),a('operationIds','允许的业务操作',undefined,true),a('deniedServiceDomainIds','禁止的服务域',undefined,true),a('deniedOperationIds','禁止的业务操作',undefined,true)],{purpose:'未配置范围沿用租户授权；明确的空列表表示不授予该范围。平台仍校验账号原有权限，不会因配置扩大授权。'}),
 'change-template':g('事项模板',[s('executionKind','处理方式',[['work_item','平台工单'],['external_update','外部资料更新']]),a('allowedPackageIds','适用应用编号'),t('packageId','默认应用编号'),t('packageVersion','应用版本'),a('fields','需填写的信息','change-field'),a('reviewStages','复核步骤','review-stage'),choices('allowSourceModes','允许的资料来源',[['mock','模拟资料'],['live','真实资料']],true),t('actionId','更新动作编号',false,true),t('effectQueryConnectionId','结果核对连接编号',false,true),n('effectQueryConnectionRevision','结果核对连接修订',1,true),t('sourceIdentityField','来源记录编号字段',false,true),t('sourceVersionField','来源版本字段',false,true)]),
 'change-field':g('事项填写项',[t('name','字段编号',true),t('label','显示名称'),s('type','内容类型',[['string','文本'],['date','日期'],['boolean','是或否'],['number','数字'],['integer','整数'],['object','分组'],['array','列表']]),b('required','必须填写'),schema('schema','填写规则',true),b('sensitive','受限资料',true),choices('readRoles','可查看角色',roles,true),a('requiredEvidenceKinds','需要的材料类别',undefined,true),a('requiredPaths','需要的资料路径',undefined,true)]),
 'review-stage':g('复核步骤',[t('id','步骤编号',true),choices('roles','复核角色',[['ADMIN','管理员'],['REVIEWER','审核人员']]),a('triggerFields','触发字段编号')]),
 'evidence-requirement':g('证据要求',[t('id','要求编号'),t('kind','材料类别'),t('description','核验要求'),a('requiredPaths','必要资料路径')]),
 'standard-mapping':g('标准操作对照',[t('standardId','标准编号',true),t('operationId','标准操作编号',true),t('source','对照依据')]),
 'ontology-definition':g('业务概念与规则',[t('asOf','适用日期'),a('files','规则文件','ontology-file'),o('projection','事实选取设置','ontology-projection'),o('source','来源说明','source-declaration'),o('queryContracts','版本化查询','ontology-queries'),o('validationPlan','数据检查设置','semantic-validation-plan')]),
 'ontology-file':g('规则文件',[t('path','包内路径',true),t('content','文件内容',true)]),
 'source-declaration':g('来源声明',[t('name','来源名称'),t('version','来源版本'),t('sourceUrl','来源地址'),t('license','许可说明'),t('description','适用说明'),t('reviewStatus','审阅状态')]),
 'ontology-projection':g('事实选取设置',[o('abox','参与推理的实例资料','abox-projection'),o('graphs','资料分组','ontology-graphs'),a('metadataTerms','仅作依据的概念编号'),o('evidenceModel','证据属性约定')]),
 'abox-projection':g('参与推理的实例资料',[{...t('version','设置版本',true),defaultValue:'1'},a('graphs','参与推理的数据分组'),b('includeDefaultGraph','使用文件中的默认分组')]),
 'ontology-graphs':g('资料分组',[t('schema','概念定义分组'),t('vocabulary','词汇分组'),t('candidates','候选事实分组'),t('provenance','来源依据分组')]),
 'ontology-queries':g('版本化查询',[a('queries','查询条目','ontology-query'),o('prefixes','查询名称前缀')]),
 'ontology-query':g('查询条目',[t('id','查询编号',true),t('file','查询文件名',true),t('question','要验证的问题'),s('comparison','如何比较预期',[['exact_set','精确集合'],['multiset','保留重复结果'],['ordered','按顺序比较'],['numeric_tolerance','允许数值误差'],['ask','是否匹配']]),a('expectedBindings','预期结果','cq-result-row'),b('expectedBoolean','预期是否匹配'),n('min_rows','至少返回行数'),n('max_rows','最多返回行数'),a('required_values','必须出现的完整值'),a('forbidden_values','不应出现的完整值'),o('tolerances','各数值字段允许误差',undefined,true)]),
 'cq-result-row':g('预期结果行',[],{extensible:true}),
 'semantic-validation-plan':g('数据检查设置',[{...t('version','检查设置版本',true),defaultValue:'1'},s('defaultView','默认检查依据',[['derived','推导后视图'],['asserted','原始断言']]),a('shapes','逐项约束设置','semantic-shape-plan')]),
 'semantic-shape-plan':g('约束检查',[t('shapeIri','约束完整编号',true),s('view','检查依据',[['derived','推导后视图'],['asserted','原始断言']]),a('expectedFocusNodes','应接受检查的对象完整编号'),n('minimumTargets','至少受检对象数'),b('allowEmpty','声明本范围没有适用对象',true),t('scopeReason','空范围的具体依据',false,true)]),
 'creative-execution':g('制作与工具',[t('runtime','执行方式'),t('adapter','执行适配器'),a('tools','工具编号'),a('permissions','所需权限'),a('dependencies','所需依赖'),t('description','执行说明')]),
 'plugin-defaults':g('默认制作资产',[o('designSystem','默认设计规范','asset-reference'),o('designTemplate','默认制作模板','asset-reference'),a('skills','默认工作技能','asset-reference')]),
 'asset-reference':g('固定资产版本',[t('id','资产编号',true),t('version','固定版本',true)]),
 'plugin-limits':g('制作预算',[n('maxRepairAttempts','最多修复次数'),n('timeoutSeconds','总时限秒数',1),n('maxFiles','最多文件数量',1),n('maxBytes','最多文件字节数',1)]),
 'quality-contract':g('交付检查',[b('requireBrowser','必须浏览器检查'),b('requireScreenshots','必须保存截图'),b('requireInteraction','必须检查交互'),a('checks','检查项目')]),
 'tool-pdf':g('文档内容',[t('title','文档标题',true),a('sections','内容章节','document-section')]),
 'document-section':g('内容章节',[t('heading','章节标题'),a('paragraphs','正文段落'),a('bullets','条目内容')]),
 'tool-ppt':g('演示文稿内容',[t('title','文稿标题',true),a('slides','幻灯片','presentation-slide')]),
 'presentation-slide':g('幻灯片',[t('title','页面标题',true),a('bullets','页面要点'),t('notes','讲解备注')]),
 'tool-replacements':g('底稿文字替换',[a('replacements','替换内容','text-replacement')]),
 'text-replacement':g('替换内容',[t('old','底稿原文',true),t('new','替换文字')]),
 'tool-image':g('图片制作',[t('prompt','图片要求',true),t('imageSize','图片尺寸')]),
 'tool-openspec':g('规格检查',[t('proposal','需求目标',true),a('requirements','验收要求'),t('tasks','待办事项')]),
 'tool-web-check':g('网页检查',[t('title','页面标题'),t('html','页面结构',true),t('css','页面样式')]),
 'tool-qingjian':g('工作台制作',[o('config','工作台内容','qingjian-config'),t('scene','场景名称'),t('shell','页面外框设置'),s('density','布局密度',[['comfortable','舒适'],['compact','紧凑']])]),
 'qingjian-config':g('工作台内容',[t('id','应用编号'),t('name','应用名称'),t('example','示例业务类别')]),
 'tool-table':g('数据表内容',[t('title','报表标题'),o('schema','数据字段','table-schema'),a('rows','数据记录','data-record'),a('aggregateFields','汇总字段编号')]),
 'table-schema':g('数据字段',[a('fields','字段清单','table-field')]),
 'table-field':g('数据表字段',[t('name','字段编号',true),t('title','显示名称'),s('type','内容类型',[['string','文本'],['number','数字'],['integer','整数'],['boolean','是或否'],['date','日期']]),o('constraints','检查规则','table-constraints')]),
 'table-constraints':g('数据检查规则',[b('required','必须填写'),b('unique','内容不能重复'),n('minimum','最小值',-Number.MAX_SAFE_INTEGER),n('maximum','最大值',-Number.MAX_SAFE_INTEGER)]),
 'data-record':g('数据记录',[],{extensible:true}),
 'tool-diagram':g('流程图内容',[t('title','流程标题'),a('lanes','参与角色','diagram-lane'),a('nodes','流程步骤','diagram-node'),a('edges','步骤连接','diagram-edge')]),
 'diagram-lane':g('参与角色',[t('id','角色编号',true),t('label','角色名称',true)]),
 'diagram-node':g('流程步骤',[t('id','步骤编号',true),t('label','步骤名称',true),t('lane','所属角色编号'),s('type','步骤类型',[['event','开始或结束'],['task','处理步骤'],['gateway','条件判断']])]),
 'diagram-edge':g('步骤连接',[t('id','连接编号'),t('from','上一步编号',true),t('to','下一步编号',true),t('label','连接说明')]),
};
export const toolGuides:Record<string,string>={'document.pdf.create':'tool-pdf','presentation.ppt-master.create':'tool-ppt','presentation.template.fill':'tool-replacements','diagram.drawio.create':'tool-diagram','template.qingjian.instantiate':'tool-qingjian','workflow.openspec.validate':'tool-openspec','media.image.generate':'tool-image','data.table.validate':'tool-table','spreadsheet.report.create':'tool-table','web.accessibility.check':'tool-web-check'};
