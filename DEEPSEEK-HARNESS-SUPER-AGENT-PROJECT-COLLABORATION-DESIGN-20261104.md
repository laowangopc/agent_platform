# DeepSeek Harness + Super-agent 项目级协作融合方案

> 后续实施记录（2026-11-04）：本文件保留原 Draft 设计基线。用户随后授权开发并整套发布，当前实际上线与差异见 [完整平台上线交接](server/完整平台上线与项目协作-20261104.md)。四段真实模型 Team 技术验证已完成；实际 npm 包与本方案 Git 源快照同版本但接口不同，使用 experimental Team/spawn_teammate。平台采用受控文件交付的一写多读方式，尚未接入真实 Git/worktree/CI/PR。普通依赖在执行成功后自动放行，业务验收单列，不要求所有常规任务先人工验收；待确认问题集中答复后生成带固定答案的新尝试。原文“本轮未部署”等描述只适用于设计时点，不能作为当前部署状态。

版本：Draft 1.0  
日期：2026-11-04（北京时间）  
模式：Create，依据用户提供的技术方案与当前平台源码/运行范围形成可验证的接入设计。  
状态：**方案稿；本轮未安装、未改代码、未部署 DSH 或 Super-agent，未运行 Agent Team。**

## 1. 结论

方案可融入。保留“Super-agent 跨任务路由 + DSH 任务内协作”的两层执行设计，平台既有治理在外部提供准入与验收；这是三类责任主体，不增加第三个调度器或第三个工作台：

1. **平台继续管理业务事实与项目治理**：项目、用户/租户权限、需求和接口契约版本、依赖门禁、模型凭据、运行与产物、业务验收。
2. **Super-agent 管跨任务路由**：把已经获准的项目事项转为 Ticket/Mandate/Assignment，选择执行后端、接收后续输入、汇总待人处理项。
3. **每个 Assignment 的 DSH Worker Team 管任务内协作**：Lead 组织本任务的 teammate，使用 Team 任务板并汇总该任务的交付。

项目级依赖沿用平台现有的工作流/持久作业能力作确定性准入；满足条件后才产生 Super-agent 派工事件。这里不另建通用调度器。Super-agent 不负责重新解释权限，DSH Agent Team 也不决定其他项目任务是否就绪。

当前源码中已有项目 Registry、租户与包级权限、Temporal 工作流、耐久执行作业、单 Agent LangGraph Harness 和双工作台，但 **本项目当前云端 124.221.210.78 部署范围仍是 UAP Agent API 与两个 TEST_ONLY 业务实例，完整 Core/Studio/Semantic 未部署**。Registry 中存在 projectId 不代表项目成员、任务、仓库和凭据的隔离已实现；项目级授权须在新适配路径中补齐。源码能力不能写成线上已可用。云端该机现场核验 PATH 中未发现 Node 或 pnpm；本项目尚未登记 DSH/Super-agent 执行后端。这不排除其他业务容器自带运行时，也不授权读取或复用那些运行环境。

## 2. 输入方案的事实校正

本节以 2026-11-04 实际获取并固定的上游提交为版本核验基线；Harness 提交日期为11月3日，Super-agent 提交日期为10月31日，不把提交日期写成抓取日期。快照、提交号与文件 SHA-256 见 `D:/CodexRuntime/yitong-universal-agent-platform/dsh-superagent-integration-20261104/UPSTREAM-SOURCES.json`。

| 附件中的假设 | 固定上游快照所见 | 接入含义 |
|---|---|---|
| `dsh-experimental-tool-agent-team` 与 `spawn_teammate` | 快照下 Team 分为 `@deepseek-ai/dsh-agent-team` 和 `@deepseek-ai/dsh-tool-agent-team`；通过 `subagent`/`subagent_fork` 建立成员；成员地址是 Session ID | 按锁定版本的 package manifest 与 API 接入，不按旧说明编写工具调用 |
| 给每个 Worker 挂载 Team 后即会协作 | 新 Session 默认 Team 关闭；必须在 Worker 根 Session 首次模型步骤前明确开启并确认保存成功 | Team mode 需由受控 Executor 初始化，不能只依靠 preset 文案 |
| Team 任务板可处理项目间依赖与冲突 | Team 依赖仅是**单棵 subagent 树内**的 task board 依赖；文件范围是重叠提示，不会锁文件或阻止写入；成员共用 checkout，不提供 worktree 或隔离 | 项目依赖使用平台门禁；Team board 仅分解单任务；仓库写入由 UAP 隔离执行环境和 CI 控制 |
| 默认 8 个成员代表平台总并发 8 | `maxActiveSubagents=8` 是每棵 subagent tree 的成员上限，不涵盖跨项目/跨 Worker 的全局并发、token 或资源额度 | 另用现有平台全局队列、额度与资源限额；8 不是全平台容量承诺 |
| Super-agent Router 可直接监听当前平台事项 | 原型自带 GitHub Source、可选 Feishu Source，按 Ticket/Assignment/Executor ports 组织；本身定位单个 GitHub 仓库的主动编码代理 | 增加 UAP PlatformSource 和 UAP Executor；一期不启用原型内独立 GitHub/Feishu 接入及其管理 UI |
| 将 DSH DeepSeek 地址直接改为 UAP 的 Agent API | DSH DeepSeek 适配器使用 Messages 协议；当前 UAP 文本服务端点使用 Chat Completions，`/api/open/v1/agent/chat` 是业务 Agent 请求接口，不是 LLM API | 不得把 Agent API 当模型网关。需要内部兼容网关/DSH adapter，使 DSH 请求仍落到平台模型资产、凭据、预算与审计 |
| Executor 是可直接替换的现成部署插件 | core/ports.ts 定义 start/deliver/stop，但 src/app/runtime.ts 直接构造 DshExecutor，后者还依赖既有 Sessions、权限和事件 | 接入点存在，不等于已有热插拔机制；需保留小范围版本化组装补丁，或复用原 Engine 的受控 host composition，不能声称仅改配置即可 |
| 每个 Assignment 默认获得新 Worker Session | 原型使用 worker-<ticketId>；一个 Ticket 可有多次 Assignment，并可能沿同一 Worker Session 继续 | 明确会话恢复与新尝试的区别；本方案独立尝试新建根 Session，属于 Executor/Sessions 适配，不是默认行为 |
| 人工决策已自动合成一张清单 | Attention 可记录和转发问题，当前 notices 会即时转发问题；不保证项目级合并、去重、持久回复分派 | 建立平台待确认项投影和批量回复映射；不默认开启每条外部通知，也不延迟任务取消/权限异常 |

锁定候选的上游元数据也需进一步核对：Harness 源快照为 `@deepseek-ai/dsh-root 0.2.2-alpha.3`，Super-agent 原型为 `0.1.0`，其 package 声明的 DSH peer 范围为 `^0.2.1-alpha.2`，package manager 为 pnpm 11.7。Harness 与原型的 Node/peer 依赖并非可直接假定匹配；选定组合前必须在隔离构建中验证 lockfile、peer 解析、typecheck、测试和真实插件启动。本机候选快照的详情见 `upstream/harness/package.json`、`upstream/harness/packages/team/agent-team/package.json`、`upstream/superagent/package.json`。

Super-agent README 明确把它称为研究原型、非生产产品；生产使用需要审核与适配。它还通过工作目录的 shell 权限工作，单独的 command blocklist 并非安全边界。Harness 本体也是 alpha 运行时。初期应复用其 Engine/Source/Executor 机制和生命周期模型，不把原始 profile、广权限 preset 或默认 Web UI直接部署到共用业务服务器。

## 3. 当前平台可复用边界

| 当前源码/组件 | 可复用职责 | 尚不能宣称 |
|---|---|---|
| Core Registry `/api/projects`、`/api/environments` 与租户治理 | 复用项目/环境标识、身份、角色、项目范围权限及版本 CAS | 尚无项目级协作任务和跨任务 Assignment 数据模型 |
| Core HarnessService | 复用持久化对话 Session、固定 package/version/snapshot、幂等 clientTurnId、Run 关联、pause/resume/cancel | 当前 Session 由单一 package Agent 驱动；不是一个多 Agent Team |
| Worker LangGraph Harness | 复用模型/工具预算、授权复核、检查点、运行轨迹和单 Agent 节点 | 代码显式拒绝带 `collaboration.agents` 的多 Agent 合作定义 |
| Core/Worker Workflow 与 Temporal | 复用经过校验的条件、parallel/join、wait、人审、durable job 与活动重试 | 还没有和 Super-agent Ticket / DSH Session 的正式适配及状态映射 |
| Model Registry / Worker Model Gateway | 复用模型版本、密钥保管、租户绑定、预算和 Chat Completions 调用记录 | 尚无供 DSH 使用的内部、工具调用兼容模型网关 |
| Studio 与业务工作台源码 | 在建设工作台配置策略和能力，在业务工作台显示项目、状态、待办和成果 | 当前 124.221.210.78 部署的是 API 子集，没有部署完整 Core/Studio/Semantic UI |

当前线上部署与受保护业务服务边界以 `server/SHARED-HOST-DEPLOYMENT.json` 为准。部署新的 DSH 运行时需作为独立平台资源评估；不得因该方案而升级/重启既有业务服务。宿主 PATH 的 Node/pnpm 现场证据见 `D:/CodexRuntime/yitong-universal-agent-platform/dsh-superagent-integration-20261104/EVIDENCE.json`；安装包/容器镜像来源、版本与发行验证尚未完成。历史192.168.0.76上的旧 DSH 文件不作为当前云端安装证明，不再探测旧机。

## 4. 目标职责与数据权威

| 对象 | 唯一主要负责人 | 权威数据 |
|---|---|---|
| Project 与成员/权限 | UAP Core | tenantId、projectId、角色、数据范围 |
| ProjectTask 与依赖/验收条件 | UAP Core/Workflow | taskId、任务类型、依赖节点、需求/契约版本、输入摘要、验收规则 |
| Ticket、Mandate、Decision、Assignment 生命周期 | Super-agent Engine | Ticket、接纳依据、派工尝试、待人问题、Executor 报告 |
| Worker 根 Session 与 Team teammate Session | DSH Harness | rootSessionId、memberSessionId、parentSessionId、团队任务板、模型/工具对话 |
| 执行与文件 | UAP Run/Artifact | runId、模型和工具节点、原件 artifactId、sha256、bytes |
| 代码结果 | Git 平台 | repository、branch/worktree、base commit、commit SHA、PR 与 CI 回执 |
| 最终业务验收 | UAP 权限中的指定 reviewer / owner | 测试证据、验收决定、签署或批准引用；Agent 自述不是批准 |

**状态投影不等于多份权威状态。**UAP 页面可汇总各层状态，但不复制并自行改写 Super-agent 的 Ticket 内部状态，也不把 DSH Team board 的“全部完成”改为平台验收通过。投影更新使用 sourceEventId、expectedRevision 和幂等键；冲突重新读权威源，不覆盖新版本。

推荐关联键：

- `projectId → projectTaskId → ticketId → assignmentId → activationId → runId`
- `assignmentId → rootSessionId → memberSessionId / parentSessionId`
- `taskId + attemptNo` 唯一定位一次尝试；Ticket 与 Run ID 不复用。
- 每次派工固定 `inputDigest`、需求修订、接口契约版本、base commit、角色/Team preset digest、模型/工具策略版本。
- 原始 Session 内容和资料继续保存在各自责任存储；跨系统仅传授权过、最小化、有版本的数据快照或引用。

一个 Assignment 可以在多个 turn/activation 中接收后续输入，因此映射需要支持多个 runId：首次激活生成 primaryRunId，之后每次新增、已授权的执行激活生成新的 Run，同一次激活的轮询/重连不新建 Run。终态 Run 不重新变为运行中；Assignment/Ticket/Team 会话历史仍可持续查询。恢复一个未完成 activation 时复用原 runId，显式重试新 Assignment 时建立新 activation/run。Session ID 是运行时地址，不直接作为平台登录身份；平台授权以租户、项目与 Assignment 关联复核。

## 5. 两层协作流

方案以平台的 ProjectTask/Workflow 为依赖闸门，以 Super-agent Ticket/Assignment 作为项目级派工，以每个 DSH Worker Team 为任务内的执行树。可按以下顺序实现：

1. 用户在业务工作台创建/选择项目任务或接受已评审的项目计划。平台固定项目授权、需求修订、仓库、基线 commit、输入文件 SHA256、交付格式和验收规则。
2. Core 校验 ProjectTask 契约、用户权限和依赖 DAG；缺依赖时标记 `WAITING_DEPENDENCY`，不创建 DSH Session、不发出模型调用、不靠 Router 重复追问。
3. 依赖满足后，Core 在同一事务写入 `PROJECT_TASK_READY` outbox 事件。Super-agent PlatformSource 拉取/确认事件，以 `tenantId + projectId + taskId + inputDigest` 幂等，不重复创建 Ticket。
4. PlatformPolicy 根据当前租户、项目、任务类型、资源额度及允许来源做确定性准入。平台用户明确创建的任务采用显式规则，不再让模型二次猜意图。只有 GitHub/IM 等外部自由文本入口需要模型分类；被推断的任务先成为待审候选，未持有足够授权时不得执行有写入效果的动作。
5. Super-agent Engine 建立 Assignment，UAP Executor 幂等预留 activation/Run，创建该 Assignment 的专属 DSH Worker 根 Session。原型默认的 worker-<ticketId> 命名与 Worker preset 选择需要配套适配；不可只替换会话字符串而漏掉 ticketOfSession、Sessions 选择器、事件归属和停止逻辑。同一个未完成 Assignment 的恢复沿用原根 Session；显式重新派工用新根 Session，并引用旧证据。先建立工作区与权限/额度快照，再启动首个模型 turn。Team mode 未确认保存成功或前置准备失败时，不执行首轮模型请求。
6. DSH Worker Lead 根据任务模板建立少量有边界的 teammate，例如分析、开发、检查；通过标准 `subagent`/`subagent_fork`、`list_agents`、`send_message`、`wait_agent` 和 Team 任务板协作。teammate 角色名可重复，但实际归属以 Session ID 和 parentSessionId 判断。
7. DSH 的模型调用经 UAP 内部模型网关按固定 modelRef 计量、鉴权、记录。获准工具通过 UAP Executor/Capability API 执行并在每个调用前重新鉴权；DSH 不能直接读模型密钥、平台数据库凭据或其他项目文件。
8. DSH 成员状态/调用事件经 Super-agent Executor 回写相应 Run 事件，附 runId、taskId、assignmentId、root/memberSessionId、tool callId/spanId 和输入/输出摘要。报告原件作为普通 UAP Artifact 登记。
9. Lead 汇总后只把 Ticket 报为 ready/blocked/failed/waiting；平台执行相应测试/CI 和验收门禁。只有满足固定验收规则或指定人员审核通过后，ProjectTask 才变为 `ACCEPTED`。模型“已完成”、Team board 完成和 Ticket ready 不是一回事。
10. 人工补充作为同一 Ticket 的后续输入，关联原 taskId/assignment/activation；当前执行的原始输入快照不变。补充若改变需求、契约或授权，先生成新 revision/inputDigest，并在安全边界结束或挂起旧 Assignment 后重新准入，不能直接调用 deliver 偷换其固定上下文。
11. 取消由平台控制面验证权限后调用 Super-agent stop 和 DSH 全树 stop/cancel，收敛成员、后台作业和工作区 leases。超时/未知外部效果标为 UNKNOWN，查明原 Assignment 状态前不自动新建同类外部调用。

## 6. 示例任务图与“测试”边界

建议第一条真实代码链只覆盖用户提供的实际 Web 仓库：

| ProjectTask | Worker 内 Team 示例 | 启动条件 | 结果要求 |
|---|---|---|---|
| 需求 | 需求分析、用户故事、验收标准 teammate | 有当前项目需求输入 | PRD/故事/AC 带来源与修订 |
| 接口/架构设计 | 架构、API、UI/UX teammate | 需求任务到达约定状态 | 固定 API/schema/界面契约版本 |
| Web | 文档、开发、开发侧测试 teammate | 相关设计契约已发布 | 独立 branch/worktree、源码、构建与冒烟结果 |
| Mobile | 文档、开发、开发侧测试 teammate | 移动端需求/契约已确认，且存在授权代码库 | 缺少代码库/目标客户端时保持未创建或 BLOCKED |
| PAD | 文档、开发、开发侧测试 teammate | PAD 需求/契约已确认，且存在授权代码库 | 不因示例里提及就虚构该端已存在 |
| 独立系统测试 | 单元、集成、性能验证 teammate | 实际目标构建/commit 均就绪，环境和测试标准已固定 | 跨模块/端验收证据；结果由指定验收人判定 |

```text
需求 -> 接口/架构设计 -> Web ─┐
                         Mobile ├-> 独立系统测试 -> 人工/规则验收
                         PAD ───┘
```

Web/Mobile/PAD Worker 内的测试 teammate 是开发侧检查（语法、组件、API contract、构建、冒烟）；独立系统测试 Task 绑定确定的 commits/build artifacts 和测试基线，负责独立的集成/跨端/E2E/性能验证。两个层次使用不同 projectTaskId、assignmentId 和 runId。性能阈值未定义时保留 TBD，不能让模型临时选一个值后宣称达标。

## 7. 接口与模型/工具适配

首期使用一套平台协作后端 host 复用 Super-agent Engine 与其 Effect/Outbox，不照搬原型整套管理界面，也不建立第二份模型/用户库。按 tenantId + projectId + repositoryBindingId 隔离 Engine 状态命名空间；原型单仓库约束不能直接扩成全平台跨仓路由。需要跨仓项目时，由平台 ProjectTask 固定 repositoryBinding，事件按绑定送往对应 Engine，同一个幂等 event 只投递一次。SourceRegistry、Sessions 和 Runtime 中的组装扩展是明确待开发工作。

项目协作实体应落在 Core 的扩展模块，当前 integration_mvp 公共 Agent API 继续兼容；不在轻量 SQLite Store 中另建一套与 Core 同名的项目/权限权威。双工作台接入前需完成相应 Core/身份/任务服务部署和接口验收，不能通过新增网页菜单冒充底座已上线。

需要三类受控 preset：Router 仅有候选路由、查询及派工工具，移除默认 Router 的原始 shell/写入能力；Worker Lead 按 TaskTemplate 选择团队配置；成员按 RolePreset 获得更小的模型/工具范围。上游 Worker 子成员默认使用 standard preset；只在 Lead 上挂 Team 包，不能证明成员继承了目标职责和安全策略。必须验证自定义成员 preset 选择、Team 树归属、sessionPersistence、subagent provider 和消息/等待工具完整加载。默认先使用可继续的本地 spawn/fork 成员，不能把外部一次性 subagent 当作可持续 Team 成员。

以下是**新增的内网适配契约建议**，不表示当前已实现端点：

| 方向 | 建议能力 | 核心要求 |
|---|---|---|
| Core → Super-agent Source | 发布可领取的 ProjectTask 事件 | transactional outbox、schemaVersion、eventId、tenant/project/task/revision/inputDigest、最小输入引用 |
| Super-agent Source → Core | ACK / 状态查询 | ACK 幂等；按事件 revision 确认；重放不会重复启动 |
| Super-agent Executor → Core | 创建/链接 Assignment + Run；上报进度/ready/blocked/failed/canceled；登记 artifacts | 服务身份限定到 project/task；CAS revision；runId 必须由平台生成；不可绕过 Model/Tool policy |
| Worker → UAP Model Gateway | OpenAI-compatible Chat Completions (tool calls + optional SSE) | service auth/assignment binding；模型由 UAP 固定；拒绝任意 model/baseURL/key；记录 usage、错误与 span |
| Worker → UAP Capability Broker | 调用任务允许的 Agent/Skill/只读 API/受控写动作 | assignment snapshot allowlist、对象/版本范围、调用预算及实时 reauthorization |

**协议差异是硬接入点**：DeepSeek Harness 的原生 adapter 走 Messages wire format，而 UAP 现有内部模型路径是 OpenAI Chat Completions。推荐首期在 DSH worker preset 使用 Harness `llm-pi-ai` 的 `openai-completions` 路由，baseURL 指向 UAP 内部 Model Gateway；它通过仅供 DSH 的服务凭据鉴权。UAP 内部网关强制采用 Assignment 的模型版本和租户预算，再用已有平台托管凭据请求供应商。绝不能把业务 `/api/open/v1/agent/chat` 当成模型端点。

内部模型网关必须往返保持 tool_call id/name/arguments、assistant/tool 消息次序、JSON-mode 约束、finish reason、usage/超时/取消语义。若最终选择 Harness DeepSeek Messages adapter，则需另做严格 Messages↔Chat Completions 转换；没有翻译/stream/tool-call 验收前不得切流。Service token 只赋予模型网关调用权，不等于业务权限或 Git 写权限；按 Assignment 限定 projectId、taskId、modelRef、预算和到期时间。

Router、Lead、teammate 及压缩/辅助模型调用都须走同一平台授权与计量入口；不能只治理 Worker 正文调用，却让 Router 或 compaction 使用环境中的供应商 Key。原有 model_gateway.py 是 Worker 内部函数，结构化单次调用不等于已经具备对外兼容网关。网关须新增承载多轮工具消息/SSE的服务协议，不能把现有 JSON-only 包装直接转发给 DSH。

平台 Skill 不是任意可执行 DSH 插件：指引可以作为固定版本、带摘要的上下文加载；可执行 Skill/API 必须通过平台 Capability Broker 调用。RolePreset 将模型、工具白名单、工作区策略和输入/输出契约组合，不把本机已安装技能、npm 包存在或 loaded 指引当作工具实际执行。

Source 的接收身份、仓库/线程归属与签名应由受信连接器产生，不能接受模型或 question 自报的管理员/人类身份。原型 GitHub/Feishu 回帖功能先关闭，平台内形成事项和结果即可；对外回复/创建PR遵从用户另行明确的授权范围。自由文本中给出的 callback URL、下载地址、文件路径不成为执行权限。

## 8. 访问、安全与仓库边界

| 领域 | 必须执行 |
|---|---|
| 组织与项目 | 以 Core 当前 Identity/tenant/project 权限为唯一授权源；每个 Source、Executor、Model、Tool、Artifact 回调都复核任务状态与项目权限 |
| DSH Team | 一个 Assignment 一个 root Team；记录 Team mode selection。子成员只认 Session ID/树关系，不以“测试智能体”等展示名当权限身份 |
| 模型 | 每任务固定模型/预算版本；Key 只在平台凭据库；DSH 得到短期服务授权；网关目标、模型 id、budget 超界拒绝 |
| 工作区 | 每 ProjectTask/Assignment 独立 git worktree/branch，固定基线 commit；禁止挂载 /opt/yitong-uap 的业务数据、宿主 Docker socket、SSH key、共享 secret 目录 |
| 工具 | 默认文件/API 读取最小授权；写入工具在 UAP Capability/RBAC/Harness rule 拒绝或进入审批，不能因 Shell 权限直接放开 |
| 同仓库 teammate | 首期采用一个写者 + 只读分析/复核成员。对写工具/受控执行器由平台按真实 Session/Assignment 关联强制鉴权，只读成员不挂载可写文件或任意 shell 工具。同进程共享 Team 没有天然的每成员 OS 账户；若保留任意 shell，模型能绕开 writeScopes，不能声称硬只读或文件锁已生效。需要多个任意 shell 写者时，必须另做独立工作区/进程沙箱与补丁合并验证 |
| 网络/资源 | DSH Node runtime 独立进程/受限容器；模型只允许访问内网 UAP gateway，repo/包管理/CI 目标按 allowlist；CPU/内存/并发/子 Agent/Token 额度集中到平台配置 |
| Git 发布 | 不允许 Worker 直接写默认/受保护分支；任务分支提交、CI、检查状态与人工/仓库保护规则决定合入；Super-agent 提示词不能代替 branch protection |
| 证据/保留 | 每一份外发报告、源码包、测试结果提供 artifactId/runId/sha256/bytes/inputDigest/baseCommit；缺证据或 DSH 状态未确认不能显示验收通过 |

## 9. 数据模型与状态

平台新增的最小关系建议：

- `ProjectTask`: `tenantId, projectId, taskId, taskType, taskRevision, status, dependencyIds, workflowVersion, inputSnapshotRef, inputDigest, acceptanceContractRef`。
- `TaskTicketLink`: `taskId, ticketId, mandateRef, ticketRevision`；平台只存引用/读模型，Ticket 全量由 Super-agent Engine 管理。
- `TaskAssignmentLink`: `taskId, assignmentId, attemptNo, runId, executorVersion, rootSessionId, workspaceId, branch, baseCommit, status, lease`。
- `TeamMemberLink`: `assignmentId, memberSessionId, parentSessionId, rolePresetId, state, lastEventSeq`。
- `CollaborationOutbox/Inbox`: `eventId/idempotencyKey, aggregateId, expectedRevision, payloadDigest, deliveredAt, attempts`。保存必要受控字段，密钥和完整不可信事件体不复制进任务 JSON。

ProjectTask 建议状态：`DRAFT → WAITING_DEPENDENCY → READY → ROUTING → QUEUED → RUNNING → AWAITING_REVIEW → ACCEPTED`；异常支路 `WAITING_INPUT / BLOCKED / PARTIAL / FAILED / UNKNOWN / CANCELED`。状态改变必须包含来源事件、版本和审计主体。

| 状态维度 | 示例 | 判定权 |
|---|---|---|
| 执行 | 平台归一化结果：CREATED/RUNNING/SUCCEEDED/PARTIAL/FAILED/UNKNOWN/CANCELED | 从 Super-agent pending/running/ended、Report 与 DSH 实际事件映射；不是声明上游存在同名状态 |
| 交付 | NOT_GENERATED/GENERATED/VERIFIED/DOWNLOAD_FAILED | UAP Artifact Service 的实际字节、摘要与归属校验 |
| 验收 | NOT_REVIEWED/PASS/PARTIAL/FAIL/WAIVED | 固定 AcceptanceContract 或指定 reviewer |

`ACCEPTED` 不从 Ticket `ready`、Team board complete、Commit 或模型回答自动生成。Waive/override 需要相应角色、理由和独立审计记录。

Core 历史的 COMPLETED/CANCELLED 与现有 Open API 的 SUCCEEDED/CANCELED 使用显式映射，不回写历史原记录。当前 reportFiles 协议可继续作为兼容出口，但新 DSH 工件要先经过平台按类型校验、归属登记、摘要封存和下载授权；不通过伪造同名 runId 或直接把另一存储的路径塞入 reportFiles 来“复用”。

这里的 ticketRevision 是平台读模型的 projectionRevision，不宣称上游 Ticket 类型已经提供同名 CAS 字段。上游 Team task 的 expectedRevision、平台 Core 的 expectedRevision 和 Ticket 的事件/updatedAt 要分别保存；投影游标不能代替任何一层的写权限。

### 9.1 单一生命周期责任

每个 Assignment 固定 runtimeKind、runtimeVersion、presetDigest、policyRevision。本方案新增 runtimeKind=dsh-team；现有 langgraph-single 继续处理已支持的只读单 Agent 会话。Executor adapter 只建立运行关联、鉴权与事件/命令传输，不在 LangGraph 节点里再次启动一套 Team 循环；Temporal 只控制项目依赖/持久派工，不执行 Team 内成员调度。禁止两套引擎同时续跑或取消同一 runtime lease。

### 9.2 并发与恢复差异

- 原型 maxWorkers 是自身 Worker slots，不是整个租户的预算；人工跟进/状态请求可用额外 slot，交给人之后部分 shell job 可能不再占 slot。平台全局资源计数仍须覆盖 Root、成员、恢复激活和后台作业，不能拿 maxWorkers × 8 当硬容量上限。
- DSH 默认模型重试与 Super-agent 的 transient 重启可能叠加。试点先关闭或显式收紧适配器的自动推理重试，记录每次 attempt 和 quota 预留；工具副作用不因模型超时或进程重启重发。完整重试策略仍待兼容测试。
- Team 中断不会自动释放任务 owner；持久化失败可能是“已可见但刷盘未确认”。恢复先核对 Team task revision、源日志、原 Session 和 Assignment fence，不用清空任务板/创建新团队制造恢复成功。
- 暂停新任务、暂停当前执行、停止等待及取消全树分别设计。当前 Super-agent 全局 processing pause 不能自动等价为每个 Worker 的安全暂停；若 DSH 后端没有对应安全边界，就返回“不支持暂停”或 pause-requested，不能伪报 PAUSED。

## 9A. 融入双工作台

| 工作台 | 增补页面/区域 | 用户看到的内容 |
|---|---|---|
| 建设工作台 | 项目协作模板与执行后端 | 任务类型、依赖/验收契约、角色 preset、Team 模式、模型/工具范围、仓库绑定、预算、事件来源与原始执行树 |
| 业务工作台 | 项目事项与待确认项 | 任务依赖、负责人/数字员工、进度、产物、执行/交付/验收三个结果，补充输入、取消、获准接管及按后端能力开放的暂停/恢复 |

不增加 Super-agent 第三个独立用户工作台。平台聚合 Attention，仅当缺关键业务输入、冲突或授权变化确实影响执行时请求人决定。不同项目的决策清单按当前权限分别查询/聚合；批量回复逐条关联 attentionId/taskRevision，已过期问题不应用旧答案。普通覆盖率、冒烟步骤沿项目默认规范，不因使用团队而新增逐阶段审批；取消、越权和外部效果未知等事件立即显示。

## 10. 分阶段接入与退出

| 阶段 | 内容 | 完成条件 |
|---|---|---|
| 0. 可重复兼容试验 | 固定 Harness/Super-agent Git commit；锁 Node/pnpm 运行时及包树；确认 dsh-superagent peer 范围与选定 Harness Team 包组合可构建/加载 | clean install、typecheck、upstream tests、plugins loaded、Team mode scoped |
| 1. 本地 TEST_ONLY 适配 | Core Task/Workflow outbox → PlatformSource → Super-agent Ticket/Assignment → 自定义 Executor → DSH Team → UAP Run/Artifact；不调用真实业务数据，模型以 TEST_ONLY 先验证协议 | 事件重放幂等、依赖阻断、Session/Run 映射、成员轨迹与清理全部通过 |
| 2. 单仓隔离试点 | 用真实模型验证需求→接口设计→Web 候选→独立系统测试；源仓只读，候选代码只写一次性隔离 worktree，不向 GitHub 发布 | 一个 Assignment 一个 root Team/worktree；tool/model scope、CI 和材料摘要可复核 |
| 3. 有限写入试点 | 仅任务 branch 写入，必要的生成和构建权限逐项开；不自动合并默认分支 | commit/PR 与 run/artifacts 对齐；拒绝跨项目、跨路径与过期授权 |
| 4. 扩展项目/客户端 | 在 Mobile/PAD 仓库和验收输入真实存在后，复制有版本的模板；启用项目级并发/资源额度 | 跨任务 DAG、等待人审、故障恢复、性能容量和项目隔离专项通过 |

退出/回滚：平台可暂停 Source 产生新 Trigger，停止创建新 Assignment；保存当前 Core Outbox 和 Ticket/Session 关联；已运行 Worker 可继续只读完成或由授权人员逐一取消。不能直接关掉 DSH 进程并把失联任务标成功。回滚版本要保留对话、票据、成员会话和模型工具调用的状态映射，不回滚或重放业务外部写入。

## 11. 验收用例

| ID | 验收 | 预期 |
|---|---|---|
| COL-01 | 用户建立重复 eventId、相同 taskId revision | 仅创建一个 Task/Ticket/Assignment，重复投递返回原关联 |
| COL-02 | Web 依赖接口设计状态未通过，尝试触发 Worker | 留在 WAITING_DEPENDENCY；无 DSH Session、无模型请求 |
| COL-03 | 两个任务都存在同名“测试”teammate | 不同 assignment/rootSession/memberSession；不能互相查看消息、文件和工具 |
| COL-04 | Agent Team mode 保存失败或 Team package 未安装 | Worker 不执行首个 turn；返回明确配置失败 |
| COL-05 | 模型网关输入任意 model/baseURL、无 scope service token、过期 assignment | 拒绝且零供应商调用 |
| COL-06 | 一次工具 round-trip 和 SSE | Tool call id、参数、结果、最终 stop/usage 与 run span 对齐，无 Agent API 误当 LLM |
| COL-07 | 只读 teammate 尝试用文件或 shell 写入；两个写者请求重叠路径 | 只读工具执行被拒；不提供能绕过 Broker 的原始 shell；冲突写请求被确定性约束，不能只显示 Team advisory warning。未满足这些条件的沙箱组合不开放硬隔离声明 |
| COL-08 | 测试 Worker 返回 ready，QA contract 失败 | Task 为 PARTIAL/REJECTED，不变成 ACCEPTED；保留失败证据 |
| COL-09 | Router/Worker/DSH 服务在发送后崩溃并重启 | 读取 outbox/inbox、assignment lease 和 Session checkpoint；相同 activation 复用原 Run，终态 Run 不重新运行；未知外部效果为 UNKNOWN，不重复动作 |
| COL-10 | 另一个 tenant 请求该项目 task/session/artifact | 返回 403/404；无其他 tenant 标识/文件信息泄露 |
| COL-11 | 人工输入变更 API schema 后续发给 running assignment | 原 assignment 输入摘要不变；新变更生成新 revision 和重新评估的依赖状态 |
| COL-12 | 用户取消任务时 Team 内含运行中的 subagent/background job | 取消收敛到父与所有子 Session；停止回执不完整即 UNKNOWN 并留人工对账入口 |

## 12. 未定事项

以下未作为方案稿中的既定事实或生产配置：

1. 第一个可授权的代码仓库和 branch protection。
2. DSH Node runtime 的受管来源、锁定版本、独立 OS 账户/容器和日志保留策略。
3. DSH 服务到 UAP 内部 Model Gateway 的 short-lived 身份协议、Chat Completions SSE/工具调用 schema 与预算签名方式。
4. 各项目的任务类型/依赖模板、合入流程、验收 Contract 和 reviewer 授权。
5. 项目/租户层的全局执行/Token/CPU 额度及公平策略。
6. DSH Agent Team 的当前上游版本、插件包与 `dsh-superagent 0.1.0` 的兼容锁定结果；本次只验证 package metadata，不作 clean install/typecheck/runtime 结论。
7. 当前云端只部署 UAP API 子集；Core/Studio/Semantic 和 DSH 均未作为本轮线上运行时验收。
8. `Z:/屹通/项目/通用智能体平台/` 当前未挂载；正式归档待完成。

## 来源及证据

### 用户输入

- 用户附带的“基于 DeepSeek Harness + Super-agent 的项目级多任务多智能体协作”全文，读取路径 `C:/Users/Xiaoniba/.codex/attachments/0eb8b242-487a-430a-93a3-d83d53a3db70/Pasted text.txt`，SHA-256 和逐段来源映射见同目录机器回执。
- 本文纠正旧工具名与使用范围，不默默删除附件原方案的任务示例与测试分层意图。

### 当前平台

- `platform/core/src/main/java/io/uap/core/RegistryController.java` / `RegistryService.java`：项目/环境 Registry、租户权限和 CAS revision。
- `platform/core/src/main/java/io/uap/core/HarnessService.java` 与 `platform/core/src/main/resources/db/migration/V12__harness_sessions.sql`：持久化单 Agent Harness Session/turn，固定 package/version/snapshot，单 active_run_id。
- `platform/core/src/main/resources/db/migration/V16__durable_execution_jobs.sql`、`platform/worker/uap_worker/workflow_engine.py`：durable job、Temporal 状态/条件/并行分支/join/human/wait。
- `platform/worker/uap_worker/harness/graph.py`：检查点 Agent 图，并明确拒绝内置多 Agent collaboration。
- `platform/worker/uap_worker/model_gateway.py`、`workbench_models.py`：Chat Completions 与 tenant model binding。
- `platform/studio/src/App.tsx`：源码中存在建设/业务工作台和项目/权限页面。
- `server/SHARED-HOST-DEPLOYMENT.json`、`ui-refinement-20261104/FINAL-SERVICES.json`：当前部署范围和线上运行服务观察。当前部署未包含 Full Core/Studio/Semantic 或 DSH 运行时。

### 上游冻结版本

- Harness: `deepseek-ai/deepseek-harness` commit `8bd073392eef6f54e921a093b95076248eb08cbb`，committed 2026-11-03T07:27:29Z。
- Super-agent: `deepseek-ai/dsh-superagent-prototype` commit `8c32a9dc5d72c033816c6a8110b37f40cf94fba4`，committed 2026-10-31T12:06:31Z。
- 本机冻结源码、包树、逐文件 Git blob 与 SHA-256：`D:/CodexRuntime/yitong-universal-agent-platform/dsh-superagent-integration-20261104/UPSTREAM-SOURCES.json`。
- 固定提交原件：[Super-agent README](https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/README.md)、[Super-agent Execution](https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/docs/003-execution.md)、[Super-agent Ports](https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/src/core/ports.ts)、[Harness Agent Team](https://github.com/deepseek-ai/deepseek-harness/blob/8bd073392eef6f54e921a093b95076248eb08cbb/packages/team/agent-team/README.md)、[Harness Tool Agent Team](https://github.com/deepseek-ai/deepseek-harness/blob/8bd073392eef6f54e921a093b95076248eb08cbb/packages/team/tool-agent-team/README.md)、[Harness DeepSeek Messages](https://github.com/deepseek-ai/deepseek-harness/blob/8bd073392eef6f54e921a093b95076248eb08cbb/packages/llm/llm-deepseek/README.md)、[Harness OpenAI-compatible adapter](https://github.com/deepseek-ai/deepseek-harness/blob/8bd073392eef6f54e921a093b95076248eb08cbb/packages/llm/llm-pi-ai/README.md)。

模式/模块：Create + Process + PRD + Harness rules + Tool contracts。  
校验：回读附件、平台源码、云端运行范围与上游固定提交；确认本文标注 draft、适配差异及未部署状态。尚未执行代码改造、安装/部署上游运行时、clean install/typecheck 或生产验收。
