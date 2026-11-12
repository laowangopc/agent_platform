# 通用本体与 Agent 平台功能清单

2026-11-09 本体推理补充：新增固定快照上的结论依据、矛盾解释、组合条件及数据属性查询、概念目录、独立原运行与证据下载、只读 `semantic.reason` 工具和“推理与依据”页面。第154项“未实现”是旧盘点口径；当前概念可满足性及分类已有实际接口。解释为经过充分性复核的最小依据集合，不是逐步证明树。接口与限制见 `ONTOLOGY-REASONING.md`，实际部署与测试以 `server/本体推理与解释-接入交接-20261109.md` 及本批最终回执为准。

2026-11-02：PRJ-202611-001 当前契约源码开发与盘点已闭合，准备冻结后集中测试。本轮新增实现一律待测，下文历史通过数不能用于当前源码验收。最新阶段及实际结果在研发项目 development/DEVELOPMENT_GOAL.md 和同批证据中记录。

报告链新增 HTML5/CSS 资源解析及三处 iframe 预览 CSP，保留排版、静态图形、DOCTYPE 和历史成果原件；新渲染摘要绑定保护后的 HTML。此项为源码补齐，资源拒绝、PDF、历史报告浏览与业务流程均须在同批源码集中验证。

本文是当前源码的实现盘点，不是未来开发计划，也不把底座 API 误写成业务入口。状态以源码、`STATUS.md`、`CONTRACT.md`、`CONTRACT-EXTENSIONS.md` 和现有证据目录为准。**“已有”表示当前参考实现中存在代码路径及所述范围的主要边界；不表示所有交互、外部依赖或客户生产验收已经完成。**表内“待集中测试”保留开发冻结时的验证记录；最终测试结论以同批交付说明及源码外集中证据为准，不能由某一专项通过推定整行所有场景已验证。

本次最终集中验证：Core 89、Semantic 8、Worker 121、真实 HTTP 141 项通过；Harness 专项 36 项通过/2 项跳过，双角色浏览器 20 项通过/1 项跳过。集中运行期间源码未变化，之后仅修正文档边界。缺少第二真实身份、确定性链不能验证真实模型记忆效果等跳过原因保留。历史 INCOMPLETE、夹具失败、并行触发 ENGINE_BUSY 及浏览器定位失败均保留，不能替代或混算为本次结果。这些结果仅证明本机合成样例的已测范围，不代表客户验收。

状态词：`已有`、`部分`、`未实现`。测试证据列中的“集中待测”不是 PASS。

源码入口按下列目录解析：Java Core 类位于 `core/src/main/java/io/uap/core/`；语义类位于 `semantic/src/main/java/ai/uap/semantic/`；Python Worker 模块位于 `worker/uap_worker/`；React 组件位于 `studio/src/`。表中类名后的方法或接口是定位入口，不表示该文件单独实现整条业务链。

## 一、业务人员入口

业务操作通过 `/api/business/*` 和受控 `/api/harness/*`，另使用身份 `/api/me` 与受权成果 `/api/artifacts/*` 接口；由服务端绑定租户、用户、已发布包、Agent、快照和权限。业务人员无需操作领域包版本、快照 ID、模型 URL、建设配置 JSON 或建设导航；显式请求的证据下载保留结构化溯源内容，并继续校验成果权限。

| # | 功能 | 状态 | 源码入口 | 测试证据边界 |
|---:|---|---|---|---|
| 1 | 业务应用目录 | 已有 | `studio/src/BusinessPortal.tsx`；`core/.../BusinessApplicationService.java` | 业务新入口集中待测；后端安全链路见 HTTP 摘要 |
| 2 | 已发布版本自动选择 | 已有 | `BusinessApplicationService.latestPackage` | 代码与既有 HTTP 范围；不同版本切换集中待测 |
| 3 | 应用隐藏/启用控制 | 已有 | `businessApp` 配置；`BusinessApplicationService.apps/app` | 静态与后端校验；业务 UI 集中待测 |
| 4 | 应用 readiness（Agent、数据、引用） | 已有 | `BusinessApplicationService.app` | 错误码路径存在；缺数据页面集中待测 |
| 5 | 业务应用名称和说明 | 已有 | `PackageWorkbench.tsx`；`BusinessPortal.tsx` | 构建通过；业务显示集中待测 |
| 6 | 业务问题文本输入 | 已有 | `BusinessPortal.tsx`；`BusinessApplicationService.task` | 输入边界有后端校验；浏览器集中待测 |
| 7 | Schema 驱动普通表单 | 已有 | `BusinessForm.tsx` | 编译通过；字段交互集中待测 |
| 8 | 文本/日期/数字字段 | 已有 | `BusinessForm.tsx` | 静态覆盖；浏览器集中待测 |
| 9 | 布尔/枚举/文本列表字段 | 已有 | `BusinessForm.tsx` | 静态覆盖；浏览器集中待测 |
| 10 | 嵌套对象字段 | 已有 | `BusinessForm.tsx` | 静态覆盖；浏览器集中待测 |
| 11 | 必填、长度、数值范围校验 | 已有 | `BusinessForm.validateBusinessInputs`；`BusinessApplicationService.validateInputs`；`worker/schemas.py` | 2026-11-02 新增完整服务端 Draft 2020-12、日期及精确十进制校验；嵌套对象/数组跨端交互集中待测，新增用例未执行 |
| 12 | 不支持字段的明确提示 | 已有 | `BusinessForm.unsupportedFields` | 编译通过；业务页面集中待测 |
| 13 | 我的任务列表 | 已有 | `BusinessPortal.tsx`；`BusinessApplicationService.tasks` | 后端按 subject 过滤；新 UI 集中待测 |
| 14 | 任务详情与状态中文化 | 已有 | `BusinessPortal.tsx` | 状态映射有代码；集中待测 |
| 15 | 任务历史和处理进度 | 已有 | `BusinessPortal.tsx`；`BusinessApplicationService.getTask` | 2026-11-02 新增已授权详情安全历史（最近 500 条、当前状态与归档提示）；不返回审计详情，本轮集中待测 |
| 16 | 待我审核列表 | 已有 | `BusinessPortal.tsx`；`BusinessApplicationService.tasks(scope=approvals)` | 后端角色检查存在；双账号浏览器集中待测 |
| 17 | 审核批准/拒绝 | 已有 | `BusinessPortal.tsx`；`RunService.approve` | 受控写链已有证据；业务入口新流程集中待测 |
| 18 | 批准后继续处理 | 已有 | `BusinessPortal.tsx`；`BusinessApplicationService.resume` | 后端接口存在；业务页面集中待测 |
| 19 | 外部效果未知的待对账提示 | 已有 | `BusinessPortal.tsx`；`RunService` | 受控写链覆盖未知效果边界；新页面集中待测 |
| 20 | 我的成果列表 | 已有 | `BusinessPortal.tsx` | 业务目录新入口集中待测 |
| 21 | HTML 报告内嵌查看 | 已有 | `BusinessPortal.tsx` | 浏览器/PDF 旧入口有证据；新入口集中待测 |
| 22 | PDF 下载 | 已有 | `BusinessPortal.tsx`；`AssetController` | 既有 PDF 证据；业务入口集中待测 |
| 23 | 业务助手会话入口 | 已有 | `BusinessPortal.tsx`；`HarnessSessions.tsx` | 新入口集中待测 |
| 24 | 业务端隐藏技术绑定和原始 JSON | 已有 | `HarnessSessions.tsx`；`BusinessPortal.tsx` | 代码有条件渲染；浏览器权限集中待测 |
| 25 | 业务端隔离建设管理和原始报告编辑 | 已有 | `App.tsx`；`BusinessPortal.tsx`；`BusinessApplication.tsx` | 业务端有受控运行页面和报告展示/下载；不开放建设 JSON、导入和模板编辑；集中待测 |

业务端的“打开应用”现在通过 `BusinessApplication.tsx` 挂载受控运行器，复用 `Objects.tsx` 的列表、详情、表单、看板、图表和关系图渲染，但所有读写改走 `/api/business/apps/{id}/...` facade，并携带服务端返回的 `appVersion`。业务端不开放包/快照/规则/工具 JSON、表格导入或模板编辑。连接发现、映射同步、快照创建等建设能力仍由建设端组件或服务端流程调用。

## 二、平台建设端与领域应用

| # | 功能 | 状态 | 源码入口 | 测试证据边界 |
|---:|---|---|---|---|
| 26 | 建设工作台导航 | 已有 | `studio/src/App.tsx` | 原 Studio 有浏览器证据；新增双入口集中待测 |
| 27 | ADMIN/BUILDER 建设入口 | 已有 | `App.tsx`；`Identity`/`SecurityConfiguration` | 服务端授权优先；普通账号实测集中待测 |
| 28 | 领域应用包草稿导入 | 已有 | `PackageWorkbench.tsx`；`PlatformService` | Core/HTTP 有范围；新 UI 集中待测 |
| 29 | 领域应用包导出 | 已有 | `App.tsx`、`packagePayload` | 代码存在；下载集中待测 |
| 30 | 草稿 CAS 保存 | 已有 | `PlatformService.updateDraft`；`PackageWorkbench.tsx` | 契约和既有测试范围；浏览器集中待测 |
| 31 | 版本验证 | 已有 | `PlatformService.validatePackage` | 既有集中验证覆盖定义验证 |
| 32 | 不可变发布 | 已有 | `PlatformService.publish` | 既有集中验证范围；跨前端流程集中待测 |
| 33 | 发布版本回滚/新草稿 | 已有 | `PlatformService.rollback`、`PackageVersions.tsx` | 代码存在；集中待测 |
| 34 | 包依赖和循环校验 | 已有 | `PlatformService`；`CONTRACT-EXTENSIONS.md` | 静态/HTTP 范围；大包边界集中待测 |
| 35 | 业务入口配置 | 已有 | `PackageWorkbench.tsx` `businessApp` 页签 | 本轮新增，集中待测 |
| 36 | 页面组件配置 | 已有 | `PageBuilder.tsx`；`PackageWorkbench.tsx` | 原构建器路径有代码；业务页面集中待测 |
| 37 | 页面与对象/查询/动作绑定 | 已有 | `PageDefinitionValidator.java`、`pageRuntime.ts`、`usePageData.ts`、`PageStatistic.tsx`、`BusinessApplication.tsx` | 2026-11-02 补齐发布引用校验、跨对象统计、查询过滤、角色投影与空布局边界；仅编译，业务链集中待测 |
| 38 | 页面组件插件边界 | 部分 | `Application.tsx`；`PageBuilder.tsx` | 任意服务端代码未开放；插件 SDK 尚不完整 |
| 39 | 领域包黄金用例定义 | 已有 | `PackageWorkbench.tsx`；`tests` schema | 规则验证路径有代码；20 条领域用例之外的客户数据未验收 |
| 40 | 包引用影响查询 | 已有 | `AssetLifecycle.tsx`；`AgentAssetService.usage` | 本轮新增，集中待测 |

## 三、Agent / Skill 生命周期

| # | 功能 | 状态 | 源码入口 | 测试证据边界 |
|---:|---|---|---|---|
| 41 | Agent 独立资产登记 | 已有 | `AgentAssetService.create`；`AssetLifecycle.tsx` | 后端生命周期专项源码存在；本轮 UI 集中待测 |
| 42 | Skill 独立资产登记 | 已有 | `AgentAssetService.create`；`AssetLifecycle.tsx` | 同上，未以本轮 UI 编译代替验收 |
| 43 | 资产版本和内容摘要 | 已有 | `AgentAssetService` | 生命周期测试源码/HTTP 范围；新增绑定集中待测 |
| 44 | Agent 输入/输出和指令定义 | 已有 | `AssetLifecycle.tsx` JSON 编辑器；Agent schema | 结构校验有代码；行为集中待测 |
| 45 | Skill Schema/工具/依赖定义 | 已有 | `AssetLifecycle.tsx`；`definitions.py` | Worker 定义测试范围；UI 集中待测 |
| 46 | 从领域包导入 Skill/Agent | 已有 | `AssetLifecycle.tsx`；`AgentAssetService.candidate` | 后端精确 source 校验；UI 集中待测 |
| 47 | 导入 `SKILL.md` | 已有 | `PlatformController` `/api/skills/import`；`worker/uap_worker/skills.py` | 代码与契约存在；真实导入服务集中待测 |
| 48 | 草稿编辑与 expectedRevision | 已有 | `AssetLifecycle.tsx`；`AgentAssetService.update` | CAS 逻辑有代码；UI 集中待测 |
| 49 | 候选包显式重新绑定 | 已有 | `AssetLifecycle.tsx`“绑定候选包”；`AgentAssetService.update` | 本轮新增，集中待测 |
| 50 | 精确 dependencyDigest 保存 | 已有 | `AgentAssetService.candidate/export` | 代码核对通过；集中运行待测 |
| 51 | 真实任务输出断言评测 | 已有 | `AgentAssetService.evaluate`；`AssetLifecycle.tsx` | 只接受绑定任务；生命周期专项待集中运行 |
| 52 | deterministic/model 评测策略 | 已有 | `AgentAssetService` policy | 结构校验有代码；模型真实质量未验证 |
| 53 | 提交审核门禁 | 已有 | `AgentAssetService.transition` | 服务端禁止无最新通过评测；集中待测 |
| 54 | 异人审核 | 已有 | `AgentAssetService.transition`；`AssetLifecycle.tsx` | 服务端禁止自审；双身份集中待测 |
| 55 | 发布后不可修改 | 已有 | `AgentAssetService.update/transition` | 代码存在；集中待测 |
| 56 | 弃用和退役原因 | 已有 | `AssetLifecycle.tsx`；`AgentAssetService` | 新 UI 集中待测 |
| 57 | 依赖引用影响显示 | 已有 | `AgentAssetService.usage` | API/UI 代码存在；集中待测 |
| 58 | Agent/Skill 装配到应用 | 已有 | `AssetLifecycle.tsx`；领域包 `assetReferences` | `reference` 含 digest 原样保留；集中待测 |
| 59 | 装配已发布包另存新版本 | 已有 | `AssetLifecycle.tsx` | 代码存在；集中待测 |
| 60 | 评测不等同模型质量或业务批准 | 已有 | `AssetLifecycle.tsx`、状态文案 | 这是治理边界；没有模型质量 PASS 证据 |

## 四、Harness：上下文、Runtime、Loop、记忆

| # | 功能 | 状态 | 源码入口 | 测试证据边界 |
|---:|---|---|---|---|
| 61 | 会话创建并绑定包/Agent/快照 | 已有 | `HarnessService.create`；`HarnessSessions.tsx` | Harness API/Worker 测试范围；双角色 UI 集中待测 |
| 62 | 会话所有者隔离 | 已有 | `HarnessService`；`harness/store.py` | 服务端 subject 检查；跨身份集中待测 |
| 63 | 多轮消息 | 已有 | `HarnessService.turn`；`HarnessSessions.tsx` | Harness 测试源码有边界；真实浏览器集中待测 |
| 64 | clientTurnId 幂等 | 已有 | `HarnessService.turn` | 契约/代码存在；集中待测 |
| 65 | revision CAS 防旧会话覆盖 | 已有 | `HarnessService`；前端轮询 revision | 代码存在；集中待测 |
| 66 | 事件增量游标 | 已有 | `HarnessController.events`；`harness/store.py` | Worker Harness 测试范围；UI 集中待测 |
| 67 | Runtime 状态检查 | 已有 | `HarnessController.runtime`；`HarnessService.inspect` | API 代码存在；集中待测 |
| 68 | 上下文字符预算 | 已有 | `harness/context.py`；`HarnessSessions.tsx` | `test_harness.py` 有边界；真实模型未连接 |
| 69 | 相关性选择业务对象 | 已有 | `harness/context.py` | 代码和上下文报告；集中待测 |
| 70 | 最近对话保留 | 已有 | `harness/context.py` | 静态/Worker 范围；集中待测 |
| 71 | 省略对象保留 digest 引用 | 已有 | `harness/context.py` | Worker 测试范围；集中待测 |
| 72 | 抽取式裁剪标记 | 已有 | `harness/context.py` | 代码明确 `semanticSummaryGenerated=false`；不代表语义摘要 |
| 73 | Agent loop 的模型/工具/技能预算 | 已有 | `worker/uap_worker/harness/graph.py`；`execution.py` | Worker 测试范围；真实模型质量未验收 |
| 74 | 工具调用前预算扣除 | 已有 | `harness/store.py`；`graph.py` | 代码有 journal 逻辑；多 Worker 并发集中待测 |
| 75 | checkpoint/持久节点事件 | 已有 | `harness/graph.py`；`harness/store.py` | 单 Worker/SQLite 范围；生产分布式未证明 |
| 76 | 安全暂停边界 | 已有 | `HarnessService.control`；`harness/store.py` | 状态机代码存在；浏览器和并发集中待测 |
| 77 | 恢复/取消/关闭会话 | 已有 | `HarnessController`；`HarnessSessions.tsx` | API 代码和测试范围；新 UI 集中待测 |
| 78 | 主动记忆笔记 CRUD | 已有 | `HarnessService.save/update/deleteMemory`；`HarnessSessions.tsx` | 本轮新增 UI 集中待测 |
| 79 | 记忆笔记过期时间 | 已有 | `HarnessService`；`HarnessSessions.tsx` | 代码存在；集中待测 |
| 80 | 记忆标为非权威用户笔记 | 已有 | `harness/context.py`；业务文案 | 代码边界明确；集中待测 |
| 81 | 单 Agent Harness 协作边界 | 部分 | `harness/graph.py` 明确拒绝 collaboration agents | 旧 Agent executor 有专家协作；Harness 跨 checkpoint 专家协作未实现 |
| 82 | PostgreSQL checkpoint 适配 | 部分 | `harness/graph.py` `UAP_HARNESS_POSTGRES_DSN` | 适配代码存在；真实 PostgreSQL 未连接验证，不等于 journal 也已分布式化 |
| 83 | 精确 tokenizer 计费 | 未实现 | `harness/context.py`、`execution.py` | 当前为字符/保守估算；无 tokenizer 精确 usage 契约 |
| 84 | 模型语义压缩 | 未实现 | `harness/context.py` | 当前显式禁止宣称生成语义摘要 |
| 85 | token streaming | 未实现 | `HarnessController`/`HarnessSessions.tsx` | 事件流不是模型 token 流；没有 token streaming API |

## 五、语义、本体与数据接入

| # | 功能 | 状态 | 源码入口 | 测试证据边界 |
|---:|---|---|---|---|
| 86 | 对象类型和字段定义 | 已有 | `PackageWorkbench.tsx`；`PlatformService` | 原浏览器/HTTP 范围；新业务链集中待测 |
| 87 | 关系定义与投影 | 已有 | `Objects.tsx`；`PlatformService` | 既有 Core 范围 |
| 88 | RDF/OWL 本体编辑输入 | 已有 | `PackageWorkbench.tsx`；`Semantic.tsx` | Semantic 集中摘要有 8 项；复杂客户本体未验收 |
| 89 | SHACL Core 校验 | 已有 | `EngineWorker.java` | Semantic 范围；可执行/未知 SHACL 扩展明确拒绝 |
| 90 | OWL 2 DL 一致性/实例蕴含 | 已有 | `EngineWorker.java`、OWLAPI/HermiT 适配 | 有一致性、正/负蕴含与未知区分；不等于所有 OWLAPI 操作均已公开 |
| 91 | SPARQL 查询 | 已有 | `PlatformController` `/api/semantic/query`；`Semantic.tsx` | Semantic/HTTP 范围 |
| 92 | 开放世界未知与计算失败区分 | 已有 | `EngineWorker.java`；报告结果结构 | 代码边界有定义；跨业务展示集中待测 |
| 93 | 不可变完整快照 | 已有 | `PlatformService.createSnapshot`；`SnapshotStore` | 既有真实 HTTP/数据库链范围 |
| 94 | 快照重试且不重读源系统 | 已有 | `PlatformService.retrySnapshot` | Core 集中范围；真实外部源未连接 |
| 95 | PostgreSQL/MySQL 连接器 | 部分 | `AssetService`、`worker/connections.py` | 接口和适配器存在；真实部署持久化未实测 |
| 96 | HTTP/OpenAPI 连接器 | 部分 | `worker/openapi.py`；`AssetController` | 代码存在；外部系统验收未完成 |
| 97 | CSV/XLSX 解析、预览、提交 | 已有 | `TabularImportService`；`TabularImport.tsx` | 集中摘要含表格范围；客户文件未验收 |
| 98 | 映射预览和同步 | 已有 | `AssetService.mapping`；`Connections.tsx` | 真实数据库链有映射/快照证据 |
| 99 | source watermark/来源摘要 | 已有 | `AssetService`、`TabularImportService` | 既有证据覆盖部分；跨源一致性不承诺 |
| 100 | replace 撤回规则 | 已有 | `AssetService.mapping` | 代码/专项测试源码；真实连接器全覆盖待测 |
| 101 | MCP Streamable HTTP JSON/SSE 接入 | 部分 | `worker/mcp.py`；`PlatformController` `/api/mcp` | 协议代码存在；外部 MCP 未实测 |
| 102 | MCP 工具 Schema 漂移检查 | 已有 | `worker/mcp.py` | 代码范围；外部服务集中待测 |
| 103 | MCP 业务写能力 | 未实现 | `PlatformController` MCP 工具列表 | 当前平台 MCP 工具为查询类；写入仍走 Action/Workflow |
| 104 | 文档 PDF/DOCX/HTML/Markdown 提取 | 已有 | `worker/documents.py`；`Knowledge.tsx` | 依赖接口存在；真实 Embedding/S3 未验收 |
| 105 | 向量检索/pgvector | 部分 | `worker/knowledge.py`；`AssetService.search` | 缺服务显式失败；真实 pgvector 未实测，未宣称 hybrid/ANN |

## 六、动作、流程、应用与成果

| # | 功能 | 状态 | 源码入口 | 测试证据边界 |
|---:|---|---|---|---|
| 106 | CapabilitySpec 能力注册 | 已有 | `RegistryService`；`CapabilityResolver` | 既有 HTTP/Worker 范围 |
| 107 | 读写 effect 声明 | 已有 | `worker/capabilities.py`；`contracts/CapabilitySpec.schema.json` | 契约/测试范围 |
| 108 | 动作前置条件 FEEL | 已有 | `RunService`；`action_policy.py` | 真实受控写链覆盖；客户 FEEL 复杂表达式待测 |
| 109 | 人工审批动作 | 已有 | `RunService.approve/resume`；`Tasks.tsx` | 27 项受控写链证据；职责分离仍需多身份验收 |
| 110 | automatic 授权能力 | 已有 | `ExecutionAuthorizationService`；`GovernanceService` | 单身份证据不能代替职责分离 |
| 111 | 幂等键和重复请求 | 已有 | `worker/capabilities.py`；`RunService` | 受控写链有幂等/冲突证据 |
| 112 | UNKNOWN_EFFECT 禁止盲目重放 | 已有 | `RunService`；`Tasks.tsx` | 受控写链和状态代码覆盖 |
| 113 | Temporal 持久工作流 | 已有 | `worker/temporal.py`；`workflow_engine.py`；`RunService` | Temporal 恢复证据存在；服务端重启未验证 |
| 114 | 条件/并行/等待/批处理节点 | 已有 | `WorkflowValidator`；`workflow_engine.py` | 代码/测试范围；复杂客户流程待测 |
| 115 | 工作流节点审批 | 已有 | `Tasks.tsx`；`RunService` | 代码存在；多身份集中待测 |
| 116 | 表单页面 | 已有 | `PageBuilder.tsx`；`BusinessApplication.tsx`；`Objects.tsx` | 业务端挂载受控表单和对象 CRUD；字段/权限集中待测 |
| 117 | 列表/详情/看板页面 | 已有 | `Objects.tsx`；`Application.tsx`；`BusinessApplication.tsx` | 业务 facade 已接通；新页面和权限集中待测 |
| 118 | 图表/关系图页面 | 已有 | `Objects.tsx` React Flow；`BusinessApplication.tsx` | 业务运行器已复用组件；集中待测 |
| 119 | 任务页面与报告页面组件 | 已有 | `Application.tsx`；`PageBuilder.tsx`；`BusinessApplication.tsx` | 页面可导航到业务任务/成果；新 facade 集中待测 |
| 120 | 对象 CRUD、状态和字段权限 | 已有 | `PlatformService`；`Objects.tsx` | Core 既有范围；跨角色页面检查待测 |
| 121 | outbox 更新语义投影 | 已有 | `OutboxProjector`；`PlatformService` | Core/HTTP 代码和专项测试源码 |
| 122 | HTML 报告 Schema 校验 | 已有 | `RunService`；`rendering.py` | PDF/报告证据；真实模板兼容性待测 |
| 123 | 受限模板渲染 | 已有 | `worker/rendering.py`；`AssetService` | 既有报告范围 |
| 124 | 报告与包/快照/证据绑定 | 已有 | `RunService.reportScope`；`AssetService` | 数据链/PDF 有证据 |
| 125 | 报告人工修订版本 | 已有 | `AssetService.revise`；`Tasks.tsx` | 代码存在；业务入口不开放修订，建设端集中待测 |
| 126 | HTML/PDF/证据下载 | 已有 | `AssetController`；`Tasks.tsx` | PDF 有浏览器证据；权限矩阵集中待测 |
| 127 | 报告数字与正文一致性校验 | 部分 | `resultSchema`、报告绑定摘要 | Schema/摘要有代码；不存在通用数值语义证明器 |

## 七、治理、身份与运维

| # | 功能 | 状态 | 源码入口 | 测试证据边界 |
|---:|---|---|---|---|
| 128 | Bearer 身份注入 | 已有 | `SecurityConfiguration`；`Identity` | 静态/HTTP 范围；真实生产 JWT 未验收 |
| 129 | 租户隔离 | 已有 | `Identity`、各 Service SQL 条件 | 真实数据库链覆盖部分；多租户专项待测 |
| 130 | 对象范围策略 | 已有 | `GovernanceService`；`ObjectPolicies` | 代码/契约范围 |
| 131 | 撤权后的重新检查 | 已有 | `GovernanceService`；Worker authorization | 契约和部分测试范围；长任务专项待测 |
| 132 | Keycloak/OPA 接入配置 | 部分 | `deploy/keycloak`、`deploy/opa`、`SecurityConfiguration` | 配置和适配存在；生产部署未实测 |
| 133 | 审计事件和 SSE | 已有 | `EventStreamController`；审计服务 | 代码/HTTP 范围；大规模流未验收 |
| 134 | 密钥 AES-256-GCM 保管 | 已有 | `SecretVault`；`CONTRACT-EXTENSIONS.md` | 代码边界；真实密钥轮换未验收 |
| 135 | 服务端能力 manifest 摘要 | 已有 | `CapabilityResolver`；包发布流程 | 既有契约范围 |
| 136 | Docker Compose 单节点部署 | 已有 | `deploy/compose*.yaml`；`deploy/README.md` | 静态配置；未证明完整断网安装 |
| 137 | 离线镜像导出/导入 | 部分 | `scripts/offline-export.sh`、`offline-import.sh` | 脚本存在；完整离线实机未验证 |
| 138 | 备份、恢复、升级、回退脚本 | 部分 | `scripts/backup.sh`、`restore.sh`、`upgrade.sh`、`rollback.sh` | 脚本/静态检查；真实恢复未验收 |
| 139 | 健康检查和服务状态 | 已有 | `PlatformController.health/status`；`System.tsx` | HTTP 既有范围；真实部署容量未验收 |
| 140 | SBOM/许可证清单 | 已有 | `scripts/license-inventory.py`；依赖证据目录 | 清单证据存在；许可最终分发审查仍有 UNKNOWN |
| 141 | 默认关闭未配置外部遥测 | 部分 | `deploy` 配置；运行网关边界 | 配置意图存在；生产 egress/OTel 未实测 |
| 142 | 单节点本地运行 journal | 已有 | `harness/store.py`、Worker state | 单进程/SQLite 范围；多 Worker 未验证 |
| 143 | 多 Worker 共享执行 journal | 未实现 | 当前无分布式 journal 实现 | 仅记录为缺口，不从 SQLite WAL 推断集群能力 |
| 144 | 跨用户真实身份协作 | 未实现 | `Identity`、Agent expert executor | 现有专家委派不等于跨用户身份协作；Harness/跨用户真实身份协作未实现 |
| 145 | OTel trace/span 导出 | 未实现 | `docs/BEST-PRACTICES` 仅为协议建议 | SSE 审计事件不等同 OTel |
| 146 | 业务门户挂载受控对象/页面运行器 | 已有 | `BusinessApplication.tsx`；`BusinessPortal.tsx` | 本轮新增；只复用受控渲染组件，不开放建设端 JSON；集中待测 |
| 147 | 业务门户下载 HTML/证据 | 已有 | `BusinessPortal.tsx`；`AssetController` | 本轮新增按钮；服务端权限和浏览器集中待测 |
| 148 | 业务门户选择报告修订版本 | 已有 | `BusinessPortal.tsx`；`AssetController` | 本轮新增；修订权限/版本一致性集中待测 |
| 149 | 业务门户按对象发起受控动作/流程 | 已有 | `BusinessApplication.tsx`；`BusinessApplicationController.java` | 本轮新增 facade；动作审批、回执和并发集中待测 |
| 150 | 业务反馈进入评测数据集闭环 | 未实现 | 当前无业务反馈采集/转数据集入口 | 调研建议不等于实际产品功能 |
| 151 | DMN 决策模型执行 | 已有 | `DecisionEngine.java`；KIE DMN 适配 | Semantic 引擎和既有集中范围；客户决策模型需专项验收 |
| 152 | FEEL 表达式/阈值规则 | 已有 | `DecisionEngine.java`；规则定义和 Action 前置条件 | 三领域确定性黄金用例；不代表模型答案质量 |
| 153 | 完整类层次分类查询 API | 部分 | `EngineWorker.java` 物化有限命名实例类型 | 当前提供实例推导与查询；未提供通用 taxonomy 浏览/管理的完整产品 API |
| 154 | 显式概念可满足性查询 API | 未实现 | 当前 Core/Semantic 公共查询未开放通用概念 satisfiability 操作 | 引入 HermiT 不等于已暴露全部形式化推理能力 |

## 八、明确缺口与解释边界

以下能力不能从现有页面、事件或邻近组件推断为已完成：

1. **模型语义压缩**：当前 Harness 是可追踪的抽取式相关性选择和裁剪，`semanticSummaryGenerated=false`；没有模型生成摘要的证据链。
2. **精准 tokenizer**：预算使用字符长度和保守 token 估算，未绑定各模型 tokenizer，也没有精确 token 计费契约。
3. **OTel**：平台有自己的 trace/session/turn/run/step/span 字段和审计事件设计，尚未实现 OpenTelemetry exporter；审计 SSE 不是 OTel。
4. **token streaming**：有事件轮询/SSE 类审计通道，但没有模型 token 增量 API，也没有前端 token streaming 展示。
5. **跨 checkpoint 专家协作**：普通 Agent executor 有有界专家委派；checkpoint Harness 当前明确要求单 Agent，不能把两者合并宣称已支持。
6. **多 Worker journal**：Harness 的 SQLite WAL 适合当前单机参考实现；没有经过分布式 Worker 共享 journal、租约和故障恢复验收。
7. **跨用户真实身份**：服务端有租户和 subject 隔离；当前 Harness 会话是 owner 范围，不能把专家委派结果当作多个真实用户的协作身份。
8. **全离线与客户验收**：部署脚本、镜像清单和离线导入路径存在，但未完成全断网安装、恢复、客户源系统和模型的最终验收。

当前业务端已有请求表单、会话、任务/审核、受控通用对象页面、动作/流程发起、报告版本选择及 HTML/PDF/依据下载。新增对象操作使用应用发布版本校验和对象 revision 两层并发检查；权限仍以服务端策略为准。建设端提供本体、映射、动作和流程定义、报告模板及报告修订管理；业务端不开放这些配置能力。普通业务身份、真实外部回执和复杂页面交互仍须集中验证，代码接入不能代替这部分验收。

本清单不把编译、静态检查、源码测试编译或已有合成数据证据写成客户业务 PASS；集中测试应以实际运行证据、身份矩阵、失败路径和客户验收边界为准。
