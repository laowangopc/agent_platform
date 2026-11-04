# Core 扩展接口与真实支持边界

本轮新增独立 Agent/Skill、businessApp、Session/Turn/记忆协议见 [Harness契约](docs/HARNESS-CONTRACT.md)；Flyway新增 V11/V12。本文的“未执行”描述保留为该批开发记录，当前验收按同源码摘要的集中结果判定。

本文补充 CONTRACT.md 和 worker/CONTRACT-EXTENSIONS.md。当前处于集中开发阶段：Core 代码已编译过，以下扩展未进行集中集成、回归或服务验收。旧版 16 个 mock 集成测试不验证这些新接口。示例和文档生成不等于测试。

## 身份、权限与密钥

公共 API 使用 bearer token。生产模式要求可信 issuer、tenant_id、sub、roles 和 UAP_JWT_AUDIENCE（默认 uap-core）；用户 token 不能授予 SERVICE。内部 /api/internal/** 只接受常量时间比较通过的 X-UAP-Service-Token。请求体中的 tenant/roles 不决定身份。

UAP_SECRET_KEY 是独立的 Base64 编码 32 字节密钥，连接 secrets 使用 AES-256-GCM、随机 nonce 和 tenant:connectionId AAD 加密。密钥不得由服务 token 或开发 bearer token 派生；连接配置不能内嵌 headers、dsn 或凭据 URL。连接凭据仅在内部服务通道解密，不返回 Studio、报告、Temporal 历史或能力清单。

ADMIN 可通过 PUT /api/policies 或 /api/governance/policies/{subject} 写入 {subject?,expectedRevision:0或当前版本,policy}。policy.enabled 为必填布尔值；支持 roles、deniedActions、packageIds、objectTypes、objectIds:{Type:[id]}、automaticCapabilities:[toolId]。roles 仅收窄当前 token/执行保存的身份角色，不扩权。当前策略在每次访问和 Worker 节点/工具回调复核；策略撤销会使旧快照读取失败，而不是重新过滤旧证据。SSE 每轮检查当前策略并在 JWT 到期后关闭。可选 OPA 不可用时拒绝访问。

自动写入需要底层能力 approvalPolicy=automatic、显式 tenant+subject 范围以及当前 ADMIN 管理策略 automaticCapabilities 中的准确 toolId。授权回调为该次能力调用返回可信 automaticGrantVerified；Worker 不将它沿用到其他工具。人审写入使用已持久化批准，不能由用户输入自行声明。

2026-11-02 授权补充：内部持久任务身份使用平台成员标识重新读取当前目录角色和启用状态，再执行操作角色判断，不能只沿用创建任务时的 roles。批准/取消回调也采用当前目录授权，旧管理员角色不能继续取消他人任务。无平台身份关联的外部身份不从上游角色声明获得平台权限；显式本地开发旧身份仍保留已有受控路径。本地 OIDC 的 HTTP 例外按解析后的实际 loopback 主机校验，不接受 localhost 名称前缀伪装、地址内凭据、查询或片段。

## 领域包与发布

POST /api/packages 导入草稿。PUT /api/packages/{id}/versions/{version} 使用 {package,expectedDigest} 做草稿 CAS；已发布版本不可修改。旧 skills 数组导入模式也必须提供 expectedDigest。SKILL.md 模式 POST /api/skills/import 使用 {packageId,version,source,allowedToolIds?}，返回解析后的 {skill}，不会隐式保存；调用方合入草稿后通过 PUT 保存。

公开 JSON Schema 由 contracts/generate_schemas.py 生成。支持映射、固定包依赖、动态能力绑定、Skill Markdown/Schema/依赖、Agent 预算与专家协作、对象策略和工作流参数。Schema 文件本身不替代服务端校验。

validate/publish 检查结构、对象谓词兼容性、Skill 依赖引用与循环、包依赖精确 version+SHA256 和递归循环、实际 JSON Schema 合法性、能力注册与 effect、动态连接 revision、Agent/Workflow 引用、语义一致性与黄金用例。远程 JSON Schema 引用和改变 base URI 的 $id 被拒绝。Skill.dependencies 是同包 Skill ID，当前不解析跨包 Skill 导入；package.dependencies 固定依赖，不隐式合并包内容。

服务端能力集合由 Worker 内置能力、管理员注册表和已验证的 capabilityBindings 组成。capabilityBindings:[{id,connectionId,connectionRevision,effect:read|write,toolName?}] 不得覆盖内置/管理员能力。连接变化需要更新绑定并发布新包版本。发布时原子保存 capabilityManifest；后续校验、部署和运行核对注册配置 digest，不能借再次 validate 更新旧发布版本的能力含义。validate-definitions 只核对定义/授权，不证明外部连接实际可用。

字段 propertyId 可选，默认 name，生成 urn:uap:<packageId>:<propertyId>。同一谓词不能同时是对象与数据属性，数据类型声明不能互相冲突；关系目标按各对象类 SHACL 约束。

## 对象策略与并发

对象 CRUD 仅允许已发布包。更新/删除使用 expectedVersion（业务对象 revision），与包 version 分开。写入与快照捕获共用包行锁；投影 outbox 与对象修改同事务提交。

objectTypes[].policy 仅支持以下声明，未知项拒绝：

~~~json
{"readRoles":["ADMIN","OPERATOR"],"createRoles":["OPERATOR"],"updateRoles":["OPERATOR"],"deleteRoles":["ADMIN"],"fieldRules":{"amount":{"min":0,"max":1000000},"name":{"minLength":1,"maxLength":200},"status":{"enum":["draft","approved"]}},"stateMachine":{"field":"status","initial":"draft","transitions":[{"from":"draft","to":"approved","roles":["REVIEWER"]}]}}
~~~

字段规则支持 min/max、minLength/maxLength、enum；状态字段须为必填、非关系 string。未声明的角色规则沿用平台权限，空数组拒绝所有角色，ADMIN 不绕过显式对象规则。策略应用于 CRUD、映射和表格提交；外部系统动作另由连接器/动作策略执行，不能把本地状态修改当作外部事务。

2026-11-02 开发补充（尚未集中验证）：对象读取附带 redactedFields 与 readOnlyFields。更新仍使用 CAS 和替换语义；省略当前用户不可读或不可写的既有字段时，在同一行锁内保留其旧值，显式提交的值仍经过字段写权限与业务约束。可读可写字段的省略仍表示替换移除，不能把本规则当通用 PATCH。业务运行器返回计算后的 readable/writable，不向不可读字段返回默认值或枚举等完整定义；业务策略仅投影操作角色。

业务表单通过内部受服务身份保护的 POST /contracts/validate-business-input 执行完整本地 Draft 2020-12 校验与标准格式校验，禁止远程引用与 base URI 改写，十进制 JSON 解析不先转浮点。当前会话提交保持固定包版本，不随应用升级漂移。业务任务详情返回最多 500 条安全处理记录与当前状态，较早记录保留归档；不暴露原始审计详情、其他操作者标识或内部错误正文。

业务动作在捕获首次快照后，把业务提交标识摘要、请求意图摘要、原提交人和原任务同事务保存。相同意图重试复用原任务及其快照，不创建新审批或再次执行；异参、异人或不同版本复用同标识拒绝。并发提交由唯一约束裁决，失败事务不留下已占用标识。UNKNOWN_EFFECT 原任务仅可查看，不因重试自动续跑。V23 为新增绑定表，不回填或重写历史任务；旧任务仍通过原任务入口审批、执行或对账。原低层 Action 固定快照幂等契约保持不变。

人工节点批准使用同一完整本地 Schema/格式校验；布尔 true/false Schema 保留 JSON Schema 原有语义，不把 false 当作未配置。业务应用输入定义仍为 Schema 对象。可选嵌套表单在用户未填写时保持缺省，布尔输入明确区分未选择与否。

页面绑定补充：组件显式 query 替换页面 query，binding.filter 同时应用；绑定另一对象类型时，不继承原类型的筛选、列或分组字段。关系图按当前查询匹配的源对象及其直接关联目标展示，不把未匹配对象当作当前结果。字段被隐去或未提供时，不作为 null 值匹配页面筛选。上述 UI 投影不代替服务端对象权限。

页面发布由 Core 额外验证组件白名单、引用、字段类型、查询值、列、角色、布局和数值边界，不能仅凭前端或 Schema 文件认定可运行。默认数据页省略对象类型时固定使用包中首个对象；业务运行描述显式投影该绑定，不随当前可见对象集合漂移。自定义表单字段使用本页选中的对象；跨对象表格、图表、关系和全量统计使用各自绑定。跨对象“当前选中记录”统计因未定义跨类型选择关系而拒绝发布。

业务描述不返回当前用户不可读字段的固定筛选值，不返回无权对象标识条件或无权对象的动作/流程摘要。被角色/查询权限过滤成空的自定义布局仍保留 customLayout 标记，不能退化成默认全对象页面。业务和建设预览共享受权数据读取；统计未就绪、无权或未选择对象时不显示为零，真正的空集合计数为零。数据刷新失败与已成功提交的业务回执分开说明。

## 连接、映射与表格

GET/POST /api/connections；PUT/DELETE /api/connections/{id} 使用 expectedRevision；POST /{id}/discover；POST /{id}/call {operation:read|discover,name?,arguments:{}}。直接连接调用只读；实际写入通过已发布 action 和持久化 run。个人连接只允许所有者执行，共享连接由 ADMIN 管理；主机和文件根目录仍须满足 Worker 管理员 allowlist。

POST /api/mappings/preview|sync {packageId,version,mappingId,inputs?}。包中映射为 {id,connectionId,objectType,idField,fields:{targetField:sourceColumn},sourcePath?,operation?,mode:upsert|replace}。预览返回 rows、objects、errors 和 sourceWatermark。同步拒绝任何行错误或不完整类型权限，最多 10000 行。

映射记录每个对象的来源映射、连接版本、syncId、sourceDigest 和最后对象 revision。不能覆盖手工对象或其他来源对象；手工编辑会解除来源归属。replace 只软删除当前映射拥有、完整来源结果中已缺失且 revision 未变的对象。replace 必须由适配器返回 complete=true，且不能使用逐请求过滤输入；截断或分页结果不允许作为完整替换依据。CSV/SQL 越界失败而非静默截断。来源不能证明完整时使用 upsert。

映射对象修改、来源同步和不可变快照 capture 同事务；语义 finalize 在提交后执行，失败留下可恢复快照，不回滚已经提交的业务对象。

结构化文件导入独立使用 POST multipart /api/tables/parse（file、packageId、version、sheet?），POST /api/tables/{id}/preview {objectType,idField,fields:{targetField:sourceColumn},mode:create|upsert}，POST /api/tables/{id}/commit {expectedDigest}。预览数据服务端保存并绑定对象 revision；commit 不接受客户端替换源行。仅 CSV/XLSX，20 MB、10000 行；表格公式不执行。具体解析/提交边界见实现与集中验证结果。

导入预览对外只返回当前可读字段，服务端仍保存完整合并记录供 CAS 提交；公开摘要另绑定不公开的随机预览因子，不能把受限旧字段的确定性摘要当作可猜测值接口。重新预览更换绑定因子并使旧摘要失效，历史预览提交校验保持兼容。映射预览/同步要求完整目标类型及字段读取权限；原始 rows 受连接本身的当前授权控制，不以目标字段投影替代源系统授权。


## 快照及恢复

POST /api/snapshots {packageId,version}，GET /api/snapshots/{id}。快照 digest 绑定包、对象、Turtle、sourceSyncs 和 sourceOwnership，来源列表保留最近 100 次同步，明细 source_syncs 不删除。

POST /api/snapshots/{id}/retry 仅允许 OPERATOR/BUILDER 和当前授权的 PENDING/FAILED 快照。使用已保存 Turtle、已发布包 shapes 和原 snapshotId，校验持久化输入 digest，重新调用 semantic；不重读源系统，不重复对象写入。Semantic 同 id+输入 digest 幂等，不同输入拒绝。READY/INVALID 不允许重试改写；失败重试不会覆盖已就绪状态。

## Agent、动作与工作流

POST /api/runs {packageId,version,snapshotId,agentId,prompt?,inputs?,mode:deterministic|model}。POST /api/actions/execute 对应 actionId，另需 idempotencyKey（16..200字符），可选 expectedPackageVersion 与 target:{type,id,expectedRevision}。包版本和对象 revision 独立；Core 检查本地目标 revision，外部适配器必须在源系统事务中执行真正 CAS。

模型模式只读取与分析，不因Agent中配置了写Skill而要求整run批准；写Skill及依赖它的Skill会从模型可选集合移除。固定参数的业务写入通过单独Action或Workflow批准。

未批准动作返回 WAITING_APPROVAL。POST /api/runs/{id}/approve {expectedRevision,decision:approve|reject} 后 POST /resume 执行；批准绑定完整请求、包和快照摘要，参数变化导致失效。底层能力要求人审时，即使 action.requiresApproval=false 也进入 WAITING_APPROVAL。automatic 不是对所有写工具的笼统豁免。

action.policy 当前仅支持 preconditions:[{id,expression}]，通过实际 FEEL 服务验证。false、unknown、缺失输入均拒绝写入；未知策略项拒绝。幂等由运行与 Worker journal 处理；补偿需要显式工作流，不提供任意 compensation 配置执行。

外部超时或未确认效果为 UNKNOWN_EFFECT；不得自动重试，也不把失败描述为业务成功。cancel 终止后续授权/安全边界，不宣称撤销已发生的外部效果。

POST /api/workflows/start {packageId,version,snapshotId,workflowId,inputs?,prompt?,mode?} 使用实际 Temporal。Core 保存执行句柄，通过 GET /api/runs/{id} 刷新 durable state，不使用进程内替代执行器。支持 start/end、rule、skill、agent、action、human、condition、parallel、wait、batch；顺序节点一个 next，condition 明确 expression/onTrue/onFalse，parallel 明确1..16分支和join，batch 明确body/join/maxItems/next。循环要求maxIterations且每节点可到达end，maxNodeExecutions=1..2000。

工作流 approval 使用 {nodeId:pendingInvocationId,expectedRevision:opaqueDigest,decision}，pendingApprovals 为按 invocation ID 索引的映射；与普通 Agent run 数字 revision 不同。完整契约见 worker/CONTRACT-EXTENSIONS.md。

## 短任务恢复与回执保留

POST /api/runs/{id}/recover {expectedRevision} 仅允许所有者或当前ADMIN，以及当前OPERATOR/BUILDER角色。支持agent/action短任务；Temporal工作流不通过此接口重放。

收到确认COMPLETED的Action回执后，Core先把actionReceipt和执行上下文独立提交，再生成HTML。模板失败或报告服务中断保留真实回执、reportGenerationFailed及错误，不能把报告失败解释为业务写入未发生。

报告支持 `report.resultSchema` 局部 JSON Schema 对象。Worker 对完整业务结果执行默认结构与自定义结构的共同校验，默认要求 summary、facts、decisions、citations、limitations、modelUsed；不能只校验模型 narrative。Core 的 Action、回执报告恢复、模板预览和报告修订都传递该定义。预览可使用尚未保存的 resultSchema，业务执行与修订使用已发布包中的定义。渲染必须返回有效的 templateDigest、resultSchemaDigest、resultDigest；Core 核对模板摘要并写入成果证据，保留 packageDigest、snapshotId、snapshotDigest。Workflow 最终成果也绑定 Core 持久化的包与快照。

报告修订仍使用原完整业务结果，附加变量不能覆盖事实、规则、引用或模型标识；展示注释不改变原业务结论。映射 source 中的 timeZone、watermarkField 属于说明字段，当前不代表已实现增量同步或时区转换。

新增 `CoreExtensionsIntegrationTest` 专项回归源码，覆盖表格来源摘要、服务端预览与幂等提交、对象 CAS 和整批回滚、预览后的撤权、不可变能力 manifest、连接版本固定、只读恢复、回执报告恢复、未知写效应拒绝重放、快照投影重试及报告结构和摘要绑定。按用户要求，这批测试只编译、暂不执行；外部引擎响应为明确标注的模拟夹具，不能据此声称真实服务或生产验收通过。

恢复分三类：已保存确认Action回执只重新渲染不可变输入，不调用外部动作；明确只读的短任务会终止旧run的后续授权，并创建带recoveredFrom的新run，重新读取及分析，因此新结果可能不同；可能写入但没有确认回执的中断RUNNING转为UNKNOWN_EFFECT，禁止重放，必须核对源系统和Worker journal。FAILED/UNKNOWN_EFFECT中含写能力且无确认回执时拒绝恢复。RECOVERING中断可再次请求恢复。取消的任务仅在已保存确认写回执时允许补报告，取消的读取不自动恢复。

此接口不提供后台自动调度，也不证明Exactly-once业务事务；在Worker已写入但Core尚未保存回执的窗口，仍须人工/源系统对账。权限、包版本和快照在恢复前重新检查，CAS阻止旧页面并发恢复。

## 知识与报告

POST multipart /api/knowledge/documents（file、packageId?、scope:personal|shared）；共享知识需 ADMIN。GET /api/knowledge/documents，POST /api/knowledge/search {query,datasetIds?,topK?,minScore?}。实际依赖 embedding gateway、PostgreSQL pgvector 与 S3；配置缺失显式失败，没有伪向量。当前向量检索不宣称 keyword/hybrid 或 ANN 索引完成。

POST /api/artifacts/preview {packageId,version,template,data}；GET/POST /api/artifacts/{id}/revisions；GET /api/artifacts/{id}、/evidence、/pdf 支持 revision=N。新增修订使用 {expectedRevision,template?,data?,editorialNote?,note?}。data 不能覆盖已计算事实、规则、summary、citations 或保留上下文；模板 scope 包含顶层结果、result、objects、inputs、title、context、evidence/evidenceDigest。

修订是展示编辑，不重新计算业务结论。editorialNote 被转义并可见追加，证据记录作者、父摘要、模板/数据摘要与 recomputedBusinessConclusions=false；自定义模板仍可改变展示，因此不能把修订解释为新的业务评估。

## 项目、环境与部署

GET/POST /api/projects、/api/environments、/api/registry/assets；PUT 对应 /{id} 使用 expectedRevision。创建提供 id/name；environment 必须 projectId；registry asset 必须 assetType，可绑定 packageId/version。

GET /api/environments/{id}/deployments 返回当前部署；GET /api/environments/{id}/deployment-history 返回历史，按 created_at DESC,id DESC，snake_case 字段含 package_id、package_version、package_digest、revision、subject_id、created_at，并按当前包权限过滤。

POST /api/environments/{id}/deploy|rollback {packageId,version,expectedRevision:0或当前版本}。rollback 目标必须是同环境曾部署过的精确已发布 digest。接口写入环境包版本指针和历史，不执行容器滚动部署，也不撤销业务数据；不能称为数据库降级。

## 数据迁移、备份与验证边界

Flyway V1 初始表、V2 资产/策略/执行表、V3 映射来源归属、V10 表格导入。空库执行V1起；已有非空库按V1 baseline后执行新增迁移。SQL init已关闭。迁移文件未在本轮执行验收；历史库须先备份。

数据库恢复采用备份恢复到独立目标并核对 schema/应用版本，不能直接删除Flyway记录或把环境指针回退当作数据库回退。部署备份/恢复工具由 scripts/backup.sh、scripts/rollback.sh 封装；其实际运行资格以部署工具文档及集中验证证据为准，本文件不证明备份已成功。

三份默认包保持金融 Enterprise/Loan/Guarantee/Exposure、制造 Order/Material/Inventory/Equipment/AdjustmentWorkOrder、人力 Position/Person/Skill/Qualification，各20条黄金用例、总计60条。默认Agent只进行读取/规则/报告闭环。制造写动作位于 examples/optional/manufacturing-write.patch.json，需配置真实HTTP/SQLite连接和实际业务协议后合入新版本，缺失配置必须发布失败；当前MCP写入不支持。样例均为合成数据，不是客户数据或生产验收。

本轮交付的验证仅为文件生成和编译；集成测试、集中回归、Flyway执行、真实连接、知识索引、Temporal恢复、PDF运行、生产JWT/OPA与业务验收均待后续集中验证，不引用旧测试作为通过证据。


## JSON-LD exchange v1

Optional `DomainPackage.jsonLdContexts[]` locks local contexts by id/version/digest/content. Assembly merges these resources with conflict rejection. Existing JSON APIs and Turtle/TriG engine protocols remain in force. See [JSON-LD exchange](docs/JSONLD-EXCHANGE.md), `LockedJsonLdContext`, `JsonLdImportInput`, `JsonLdImportCommit` and `JsonLdExchangeResult` schemas. Standard `application/ld+json` documents and provenance envelopes have separate endpoints. Imports are server-staged, authorized, validated and CAS-committed to platform objects/outbox; no external action or live provenance can be asserted by the file. New snapshots mark exact scalar persistence with `numericEncoding: decimal-v1`; historical snapshots/packages retain their original encodings and hashes.

## 2026-11-02 报告资源源码补齐（待集中验证）

Worker 使用 HTML5 树及 CSS token 解析检查生成报告，拒绝外部/文件资源、srcset 外链、CSS 转义 URL、字符串图片源和动态资源引用，保留内联排版、表格、静态 SVG 和内嵌 PNG。新生成 HTML 写入固定资源 CSP，摘要绑定实际输出字节；保留合法 DOCTYPE。Core 的原有 HTML 响应 CSP、iframe sandbox 和 PDF 禁脚本/网络拒绝继续有效。Studio 在模板预览、建设端成果和业务端报告的 srcDoc 中同样加入固定 CSP，以覆盖 fetch 后响应头不随文本传递的问题。

历史报告的存储字节、摘要与证据不重写；旧原件下载仍是原件，浏览保护不证明任意离线旧文件安全。新增依赖保持原锁定版本，仅增加 html5lib 1.1、tinycss2 1.5.1、webencodings 0.6.1。新增回归定义尚未执行，不能据源码或编译宣称报告运行验收通过。
