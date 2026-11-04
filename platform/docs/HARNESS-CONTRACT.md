# Agent / Skill 与 Harness 实现契约

本轮在平台协议之下采用 LangGraph 1.2.17 OSS。以下是已编写实现及集中验收入口；实际结果以同版本源码摘要的集中验证记录为准。当前仍是单节点参考实现，不代表全部产品功能或客户试点资格已通过。

## 双角色与资产

默认入口 `#/business`：业务应用、智能助理、我的任务、待审核、成果。`ADMIN/BUILDER` 可切到 `#/studio`；服务端仍逐接口授权，前端路由不是权限边界。业务请求不接收租户、可信角色、快照或执行模式，服务端选择已发布应用及授权 READY 数据；应用缺省执行模式为 deterministic。模型模式必须由建设人员配置真实网关并通过独立业务评测。

`/api/agent-assets` 管理 agent/skill，状态是 DRAFT → REVIEW → RELEASED → DEPRECATED → RETIRED；拒绝审核返回草稿。独立版本使用 owner/CAS；发布后定义不可改。评测读取持久 run 的实际输出，按明确断言计算，不接受调用方自报 passed。requiredMode、minimumCases 是发布策略的一部分；改定义或策略不能沿用旧评测。审核要求不同操作者。评测是技术质量门禁，不代表业务批准。

资产来源绑定候选已发布包的精确 ID/version/digest，且 definition 必须一致。Agent 引用的 Skill、专家及 capabilityBindings 递归绑定 dependencyDigest。导出 definition 与 reference 后显式装配新 DomainPackage；`assetReferences` 包含 assetId/kind/version/definitionId/digest/dependencyDigest。弃用阻止新增装配，旧固定包可读与执行；退役阻止新执行和后续工具授权，历史 inspect 不因此被删除，仍需当前数据权限。

## Session / Turn / Runtime

- `GET/POST /api/harness/sessions`；创建输入 packageId/version/agentId，snapshotId 可省略。Session 固定包摘要及快照，新数据和应用升级不自动漂移旧会话。
- `GET /{id}`；最近 500 条消息按时间返回，`olderMessagesArchived` 说明更早消息仍在数据库归档。
- `POST /{id}/turns`：prompt、inputs、expectedRevision、clientTurnId。同标识同业务参数复用原 run，异参冲突。仅 OPEN 接收新轮，CAS 阻止并发覆盖。
- `GET /{id}/events?after=N`：按序分页事件；`GET /{id}/runtime`：真实 checkpoint、nextNodes、contextPacking、预算、尝试用量及 lease 状态。事件轮询不等于 token streaming。
- `POST /{id}/pause|resume|cancel|close`：expectedRevision。暂停在下一安全节点生效；在途只读调用可结束。恢复沿用同 run/checkpoint；活跃 lease 阻止重入。关闭不可重新打开；取消不宣称撤销外部效果。

Session 与 run 绑定同事务持久化；绑定期间控制明确冲突。迟到 HTTP 完成只能更新仍由相同 active run 持有的忙碌会话，不能覆盖已取消或新一轮状态。Harness run 拒绝通用 cancel/recover 旁路，使用 Session 控制接口。

Worker 内部 `/harness/execute|inspect|events|control` 只接受服务身份并回查 Core。引擎 thread_id 由 tenant+subject+run 摘要产生，checkpoint 不决定可信身份。每个模型/工具节点前重新授权，撤权会阻断后续执行。

## 上下文与长期记忆

contextPolicy：maxCharacters=4000..80000、recentTurns=1..20、memoryEnabled 默认 false。模型上下文保留规则、有效输入、Agent 指令、Schema；对来源对象做关键词相关性选择，对历史/工具做带摘要的截断预览。超出必要上下文显式失败。记录纳入/省略对象数、原始摘要、字符限额和 `semanticSummaryGenerated=false`。

原始对象、消息和工具结果保留，不以压缩文本重算金额或规则。当前是抽取与截断，不具备 LLM 语义摘要、精准 tokenizer 或向量记忆召回。确定性执行不调用模型，因而没有模型上下文装配记录，不能将 memory CRUD 通过推定为模型行为验证。

个人笔记：`GET/POST /{id}/memories`，`PUT /{id}/memories/{memory}`，`DELETE /{id}/memories/{memory}?expectedRevision=N`。仅显式用户输入、同用户同应用范围，支持 CAS、更正、软删除和过期。类型固定 `user_note_not_verified_fact`，不会自动进入本体或成为审批依据。删除影响后续装配，不重写历史执行证据；历史留存和客户删除策略需独立配置。

## Loop、预算与持久化

真正 StateGraph：plan → tool（每个工具一次同步 checkpoint）→ plan → respond。模型输出结构化选择，工具输入/输出执行 Schema；完成后校验完整 result/resultSchema 并生成绑定事实、规则与来源的 HTML。失败后从上一个成功节点继续，已经提交的只读工具结果不重跑；节点内中断的在途读取可能重发。

步数、工具、tokens、时间均有限制。journal 在调用前持久计数尝试，失败/恢复不能重置工具或模型尝试次数；模型失败或进程丢失时保守保留 token 预留。网关返回有效 `usage.total_tokens` 时使用提供方总量；缺失时使用包含结构化 Schema 的保守请求估算。每次调用先估算完整输入并把可用余量分配给输出上限；计量用于运行预算，不是精准计费。外部调用成功/失败耗时都会累计；进程硬崩溃的未结算耗时不能精确恢复，仍由持久尝试数、token 预留与每次调用截止时间限制。journal 与 checkpoint 分步提交，可能保守多计一次尝试，不宣称预算事务与节点 exactly-once。

新 Harness 只读。写 Skill 不进入模型白名单；确定性 Harness 遇写能力拒绝。外部写使用原固定参数 Action/Temporal 流程并经当前策略授权；写入效果未知须对账，不能盲目重放。

SQLite checkpoint：`UAP_WORKER_DATA/harness-checkpoints.sqlite3`；journal/事件/完整工具证据：`harness-journal.sqlite3`。两者都是敏感业务数据，依靠运行目录 ACL/卷权限，不能当公共下载目录。备份须同时覆盖 Core、Worker 与 Semantic；一致恢复需要停写或受支持的数据库备份方式，不能只复制打开的 SQLite 主文件。

可选 `UAP_HARNESS_POSTGRES_DSN` 使用锁定的 postgres-checkpoints extra；服务端注入，不出现在模型/前端。数据库必须先按部署账号建立。即使 checkpoint 采用 PostgreSQL，journal/lease 当前仍在本机 SQLite，**未具备分布式多 Worker 协调与高可用**。默认不启用 LangSmith tracing；本机和镜像显式 false，不能借依赖自动接外部观测服务。

## 当前边界与集中验收

新 checkpointed Harness 暂不支持 collaboration.agents，显式报 HARNESS_COLLABORATION_UNSUPPORTED；原专家执行器仍可运行但没有新 Harness 的逐工具持久恢复。Temporal 拥有业务长期状态，新 Harness 拥有会话 Agent 内部循环，两者不能冒称已完全统一嵌套恢复。

尚缺：统一 OpenTelemetry/可观测后台适配、token 实时流、完整在线反馈→评测集、灰度路由、自动语义记忆、跨 checkpoint 专家团队、分布式 journal、真实模型质量、生产身份与完整离线/备份恢复验收。

专项：`core/.../HarnessSessionTest.java`、`AgentAssetLifecycleTest.java`，`worker/tests/test_harness.py`；前者 remote mock 只验证控制面，后者合成工具/模型夹具验证真实 LangGraph 引擎，不能当真实模型质量。真实链入口 `local/verify_harness.py`；浏览器入口 `studio/scripts/dual_role_browser_acceptance.py`。集中结果及失败保留源码外；没有第二真实用户令牌时真实跨用户脚本明确 SKIP，不能用开发 ADMIN 身份伪装成普通业务账号。

## 业务应用运行补充

`GET /api/business/apps/{id}/runtime` 仅返回发布页面、授权可读对象字段及动作/流程业务摘要，不返回本体公理、规则表达式、工具标识、后端配置或凭据。对象CRUD、动作与流程接口使用业务路径，客户端内部绑定 `appVersion`；发布变化时拒绝旧页面继续写入，要求刷新。对象 `expectedVersion` 是对象修订号，与应用版本分开。业务动作仅接收已发布的 inputSchema 表单，未定义表单时不接受自由参数；服务端选择包、READY快照及模式，并继续经过现有权限、审批、幂等和回执。对象动作要求目标修订与授权快照一致，修改对象后数据尚未重新验证时拒绝执行。数据同步/新快照仍由建设端维护，不虚构外部实时一致状态。

业务报告提供HTML/PDF和证据下载，以及修订版本选择；证据下载属于用户显式请求的溯源内容，仍校验原任务与快照权限。业务通用页面使用受控组件，不执行任意服务端代码。
