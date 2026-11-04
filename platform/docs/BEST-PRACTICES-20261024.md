# 通用本体与 Agent 平台：开源调研与实践依据

调研日期：2026-10-24（Asia/Shanghai）。范围：公开官方文档、GitHub 仓库/发布/许可证及 PyPI 元数据；不使用营销榜单或搜索摘要替代正文。版本是本次读取时的快照，不表示长期最新或已经通过本平台业务验收。

本轮实际采用 **LangGraph OSS 作为可替换的 Agent 状态机与 checkpoint 引擎**，保留平台自己的身份、领域包、资产、Session、记忆、业务动作及证据协议。Temporal 继续持有业务长流程状态。没有将 Dify、Letta、Mem0、Deep Agents、Langfuse 或 Phoenix 的完整后台捆绑进主干。

## 1. 两类用户与产品边界

| 用户 | 主要入口 | 需要完成的工作 | 配置责任 |
| --- | --- | --- | --- |
| 业务人员 | 已发布应用目录、业务助手、表单/对象、任务/审批、报告 | 提问、补充资料、处理业务事项、确认授权、查看结果与依据、反馈 | 平台自动绑定授权应用、版本、Agent、数据范围和上下文；业务人员不手填快照 ID、JSON、模型 URL 或令牌 |
| 平台建设人员 | 本体/映射/规则、Agent/Skill、流程/页面、评测/发布、运行/治理 | 建模、接入、复用能力、调试、评测、发布、停用、追查故障 | 管理工具边界、模型、资源预算、版本兼容、记忆策略、发布门禁和权限 |

这一区分来自平台职责与授权模型，并非声称某个开源产品天然满足全部业务要求。Dify 的应用配置与发布交互、Langfuse 的调试/评测工作流可作为体验参考；本平台仍需独立实现业务对象、权限、证据、审批与本体语义。

## 2. 官方产品快照与取舍

| 产品 | 本次实际核验的版本/来源 | 适合借鉴或采用的部分 | 本次取舍 |
| --- | --- | --- | --- |
| LangGraph | [1.2.17 发布](https://github.com/langchain-ai/langgraph/releases/tag/1.2.17)，[官方 PyPI](https://pypi.org/project/langgraph/1.2.17/)，MIT | 显式状态、节点循环、thread checkpoint、持久中断/恢复、事件流 | **采用 OSS 库**；不依赖 LangSmith 云或商业 Agent Server，平台类型不暴露 LangGraph 内部 StateSnapshot |
| Deep Agents | [0.7.32 发布](https://github.com/langchain-ai/deepagents/releases/tag/deepagents%3D%3D0.7.32)，MIT | [上下文工程](https://docs.langchain.com/oss/python/deepagents/context-engineering)：渐进加载、文件卸载、摘要、子 Agent 上下文隔离；[后端](https://docs.langchain.com/oss/python/deepagents/backends)可替换 | 借鉴机制；默认不引入完整包及其 Anthropic/Google 等模型依赖，不向业务应用开放通用 Shell/文件系统工具 |
| Pydantic AI | [v2.61.0 发布](https://github.com/pydantic/pydantic-ai/releases/tag/v2.61.0)，MIT | 类型化输入输出、依赖注入、结构化输出及[持久执行适配](https://ai.pydantic.dev/durable_execution/overview/) | 参考；现有 JSON Schema 与模型网关继续复用，避免同时维护两个 Agent 主循环 |
| OpenAI Agents SDK | [v0.24.0 发布](https://github.com/openai/openai-agents-python/releases/tag/v0.24.0)，MIT | [Session](https://openai.github.io/openai-agents-python/sessions/) 抽象、历史合并、SQLite/SQLAlchemy 适配、上下文与会话存储分离 | 参考协议，不要求客户绑定 OpenAI 服务；未安装该 SDK |
| Letta | 旧 [letta](https://github.com/letta-ai/letta) README 已指向当前 [letta-code](https://github.com/letta-ai/letta-code)；当前 [v0.34.21](https://github.com/letta-ai/letta-code/releases/tag/v0.34.21) | 长期身份、经验/记忆、会话与状态管理 | 只借鉴；旧 0.16.8 是历史服务版本，不能拿它代表当前架构。代码许可 Apache-2.0，品牌资产明确排除在许可外 |
| Mem0 | [当前仓库](https://github.com/mem0ai/mem0)、[Python 2.2.1](https://pypi.org/project/mem0ai/2.2.1/)，Apache-2.0 | 用户/Agent 范围记忆检索、时间与实体信息、来源保留 | 参考/可选适配，未安装。当前 main README 描述 v3 ADD-only 抽取及语义/BM25/实体多信号召回；Python 发布、TS 发布及 main 文档必须分别看待，不推断锁定 SDK 已有全部 main 特性 |
| Langfuse | [v4.69.0](https://github.com/langfuse/langfuse/releases/tag/v4.69.0)，[评测文档](https://langfuse.com/docs/evaluation/overview) | trace → 数据集 → 实验 → 自动/人工评分 → 发布门禁 → 线上反馈 | 可选观测/评测适配，未捆绑后台；主体 MIT，`ee/` 及特定 ee 子目录另有商业许可 |
| Phoenix | [v20.26.0](https://github.com/Arize-ai/phoenix/releases/tag/arize-phoenix-v20.26.0)，[当前 LICENSE](https://github.com/Arize-ai/phoenix/blob/main/LICENSE) | 观测与离线评测思路 | 本次主干不引入。当前仓库为 ELv2，限制以其重大功能向第三方提供托管服务；不能按旧资料泛称 Apache-2.0 |
| Dify | [1.18.0](https://github.com/langgenius/dify/releases/tag/1.18.0)，[当前 LICENSE](https://github.com/langgenius/dify/blob/main/LICENSE) | 应用搭建、调试/发布入口、工具连接和业务使用体验 | 不复制受限代码。当前是附加条件的 Apache 派生许可：多租户服务及前端 LOGO/版权要求需单独核验，不等于普通 Apache-2.0 |

上述“参考”表示读取并采纳设计原则，不表示复制了对应代码、启用了对应后台或完成了适配验收。许可证判断只针对本次实际文件；完整分发审核仍需覆盖锁定依赖、二进制、镜像、模型和使用方式。

## 3. Agent / Skill 生命周期实践

1. **独立身份与不可变版本**：资产 ID、版本、内容摘要、所有者、输入输出、工具权限、依赖、测试集、来源分开记录。领域应用包锁定精确资产版本和摘要，发布后不重新解析成“最新”。
2. **定义、评测、部署、运行分离**：定义保存成功不是评测通过；领域包规则用例不是 Agent 行为评测；版本发布不是环境部署；部署成功不是客户业务批准。
3. **基于策略的发布**：验证 Schema、依赖、权限、业务不变量和评测证据；审批是否需要人工由平台策略决定。审批绑定精确摘要和评测结果，不能批准后再改指令或工具。
4. **有引用的弃用**：弃用阻止新增引用，已固定的运行保留历史解释；退休阻止新执行，并说明对正在运行任务的处理策略。不能直接删除被领域包或任务引用的版本。
5. **按版本运营**：成功率、答案正确率、工具调用、权限拒绝、成本、延迟、人工介入率、数据不足分别统计。业务用户反馈进入评测数据集，不自动改写已发布指令。
6. **依赖影响可查询**：Skill 改版前列出引用它的 Agent、应用和流程，明确迁移目标；独立回滚更换新任务版本选择，不撤销历史外部业务写入。

依据：Langfuse [Evaluation overview](https://langfuse.com/docs/evaluation/overview) 明确把线上 trace、数据集、实验、自动/人工评分组成持续反馈环；LangGraph [checkpoint](https://docs.langchain.com/oss/python/langgraph/checkpointers) 说明运行状态和恢复历史须持久化。这里的生命周期状态机与资产协议由本平台自主定义。

## 4. Harness 的状态和上下文边界

| 概念 | 应持久保存的内容 | 不应混入的内容 |
| --- | --- | --- |
| 可信执行上下文 | 租户、用户、代理授权、应用/包/资产摘要、快照、能力范围 | 用户或模型自行声明的可信身份、原始凭据 |
| Session / Turn | 会话所有者、业务事项、用户消息、可见结果、每轮版本引用 | MCP 协议 session、浏览器登录 session 冒充业务会话 |
| Agent 状态 | 当前节点、已完成工具结果、预算、停止原因、checkpoint 引用 | 仅保存最终报告便宣称可逐步恢复 |
| 长期记忆 | 明确范围、类型、来源、时间、置信级别、过期/撤销/更正规则 | 未审核模型建议自动当成事实；跨租户共享；绕过撤权读取 |
| 外部化内容 | 大型工具结果/文档原件、摘要、访问受控引用和摘要校验 | 任意路径读取、凭据文件、无权限的宿主文件系统 |

LangGraph [Persistence](https://docs.langchain.com/oss/python/langgraph/persistence) 明确：checkpointer 保存 thread 内短期状态；Store 保存跨 thread 的应用数据。两者不是同一层。`InMemorySaver` 在进程重启后丢状态；本地开发可用 SQLite，生产参考用 PostgreSQL。平台应以自己的 `tenant + subject + session + turn` 映射引擎 `thread_id`，防止不同用户复用同一个恢复游标。

LangChain [Context engineering](https://docs.langchain.com/oss/python/langchain/context-engineering) 区分单次模型可见的 transient context、工具可访问状态、生命周期 hook 产生的 persistent context。应用中应分别组装：系统约束、Agent 指令、授权能力、当前任务、会话摘要、相关历史、检索证据、当前工具结果；不能每轮把所有对象、知识和历史全部塞给模型。

Deep Agents 当前文档描述大型工具结果卸载，以及接近模型窗口时摘要/裁剪；其示例阈值不是本平台容量承诺。平台应保存原文与引用，记录裁剪清单和摘要来源。**截断、抽取式摘要、LLM 生成摘要必须在证据中区分**；精确 tokenizer、保守字符估算、模型实际 usage 也须分别标注。压缩后若关键业务数据不足，应返回数据不足，不凭摘要重算金额或规则。

长期记忆允许个人偏好、任务经验等明确类型；业务事实仍以授权对象与快照为准。采用 Letta/Mem0 的设计思路不代表默认允许模型自改规则、权限或发布资产。当前 Mem0 main 的 ADD-only 机制也不能替代平台自己的更正、撤权与删除契约。

## 5. Runtime、Loop 和恢复实践

- **采用一个主 Agent 状态机**：`prepare/context → model/plan → tool → observe/checkpoint → model/finish → render`。模型输出、工具输入输出均使用 Schema 校验；模型只选已授权能力。
- **逐步持久化**：LangGraph [Checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers) 中 `durability="sync"` 在进入下一步前写 checkpoint；`async` 有进程崩溃窗口，`exit` 不适合宣称进程中断后的步级恢复。不同耐久模式必须写明。
- **恢复会重新执行节点**：官方 [Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts) 指出恢复从中断节点开头执行，中断前副作用必须幂等；保留相同 `thread_id`，不可借换 ID 偷偷重放。不要把 interrupt 包在会吞掉它的异常处理里。
- **节点与外部业务效果分离**：先固定动作参数和授权，再调用动作执行器。读工具可按策略重试；写工具效果未知进入对账，不能因 LangGraph/Temporal 可以 replay 就自动重放外部写入。
- **预算覆盖恢复与委派**：总步数、工具数、tokens、时间、委派深度、并发和最大重试次数是运行状态的一部分；恢复不能重新获得无限预算。模型输出保留预算、停止原因、原始 usage 和估算方法。
- **显式暂停/取消**：暂停在可证明安全的节点边界生效；取消不宣称杀死所有在途外部调用或回滚已发生效果。恢复前重新检查身份和授权，租户、包/资产摘要和快照必须一致。
- **运行环境隔离**：每次运行有独立工作空间、允许访问的文件/网络/工具和资源配额；工具容器沙箱和整个 Agent Runtime 隔离应分别描述。默认不给任意代码、包安装或通用 Shell 权限。
- **Temporal 持有业务长流程**：审批、定时、等待、并行、补偿与跨天任务继续由 Temporal 承载。推荐在流程节点中用 LangGraph 管理 Agent 内部循环、由 Temporal 管理业务节点与回执。当前新会话 Harness 已采用 LangGraph；现有业务工作流的 Agent 节点仍走原执行器，尚未完成统一的嵌套恢复，不能把推荐分工当作已交付能力。

OpenAI Agents SDK [Sessions](https://openai.github.io/openai-agents-python/sessions/) 同样把会话历史自动加载/追加、纠正与持久后端作为独立抽象。Pydantic AI [Durable execution](https://ai.pydantic.dev/durable_execution/overview/) 提供 Temporal 等适配，支持“选择一个明确边界的运行引擎，外部协议保持自主”的路线，而非同时嵌入多个完整 Agent 服务。

## 6. 评测与可观测实践

| 评测层 | 最低断言 | 结果的适用范围 |
| --- | --- | --- |
| 定义/契约 | Schema、引用、依赖、权限、预算、兼容性 | 仅定义合法，不证明模型行为正确 |
| Skill | 给定输入 → 真实执行或标明模拟的工具结果、输出 Schema、错误边界 | 精确版本能力行为 |
| Agent | 任务答案、证据完整、能力选择、禁止行为、无依据结论、恢复/停止 | 必须标明模型/路由、数据集版本、实际执行或模拟 |
| 应用业务链 | 数据接入 → 本体/规则 → Agent/审批 → 外部回执 → 报告 | 业务链正确性；样例与客户验收分开 |
| 线上运营 | 成功率、正确率、反馈、成本、延迟、人工接管、异常/越权 | 作为回归数据来源，不能直接代替离线发布门禁 |

按 Langfuse [Evaluation](https://langfuse.com/docs/evaluation/overview) 组织 `dataset + experiment + evaluators + scores + version`。确定性断言优先；LLM judge 的分数需校准人工标注，不把另一个模型的“通过”当业务规则。测试集、用例和评测记录都须绑定资产 digest，防止拿旧版本分数发布新版本。

观测协议采用平台自己的 `traceId/sessionId/turnId/runId/stepId/spanId`，逐步记录开始/完成/失败、工具名称与参数摘要、证据引用、token/用量、耗时和停止原因，外部导出默认关闭。运行事件与最终报告分开保存；SSE 审计流不自动等同于模型 token 流或 OTel span。后续可通过 OpenTelemetry/受控导出适配 Langfuse，不能默认向外发送客户数据。

## 7. 本轮实际引入的依赖与许可边界

| 依赖 | 精确版本 | 本次状态 |
| --- | --- | --- |
| langgraph | 1.2.17 | 默认依赖；安装并通过 import/API 签名检查 |
| langgraph-checkpoint | 4.3.0 | 传递依赖；MIT；安装并核验 |
| langgraph-checkpoint-sqlite | 3.1.2 | 默认本地 checkpointer；安装并核验 |
| langgraph-checkpoint-postgres | 3.2.0 | `postgres-checkpoints` 可选 extra；已安装供接口兼容检查，未连接真实 PostgreSQL |

`worker/pyproject.toml` 精确声明上述直接依赖；`uv.lock` 锁定传递依赖；`requirements.lock` 按全部 groups/extras 带哈希导出，保留原 dev/pdf 组。现有任务 venv 增量安装 29 个发行包，没有重建环境、升级或卸载原有包；适用于当前 Windows/Python 的 88 个锁定 requirements 与实际版本一致。新增兼容 wheel 的锁定尺寸合计约 4.29 MB，未下载模型、容器或完整开源仓库。

安装文件实际 SHA256 与上游 wheel 的锁定 SHA256 分开记录：1212 个安装文件已计算摘要，36 份许可/NOTICE 已复制到研究证据。uv 没有保留可独立回读的原始 wheel 归档，因此不能将锁文件中的 wheel 摘要称为本地下载实物核验。LangSmith 是 LangGraph 的传递 SDK 依赖，安装本身不启用外部追踪；运行环境应明确关闭 tracing 并禁止未配置的外网出口。

新增依赖并非全部 MIT，例如 PostgreSQL 可选 extra 的 `psycopg-pool` 当前声明 LGPL-3.0-only，`orjson` 当前声明 MPL-2.0 AND (Apache-2.0 OR MIT)。部署和分发应遵守实际锁定许可/NOTICE，不能只引用 LangGraph 的 MIT 许可。独立进程也不免除分发义务。

## 8. 证据与验证边界

完整证据保存在源码外 `../../evidence/research-20261024/harness/`，不混入用户源码 ZIP。主要文件：

- `github-official-direct.json`：9 个产品的官方 release、commit、license 路径与摘要；每个 LICENSE 原文单独保存。
- `current-memory-products.json`：Letta 当前迁移仓库/版本与 Mem0 Python 包信息。
- `official-documents-direct.json`、`additional-official-docs.json`：官方文档 URL、最终重定向、HTTP 状态和获取内容摘要；正文另存 UTF-8 文本。
- `langgraph-compatibility.json`：PyPI 当前版本、Python/依赖要求、许可和发布文件元数据。
- `dependency-install-manifest.json`、`lock-install-readback.json`：实际安装版本、1212 个安装文件 SHA256、36 份许可、锁定源 URL/hash 与 API 签名。
- `github-metadata.json`、`official-documents.json`：继承的本机代理导致的最初连接拒绝，保留失败；随后禁默认代理直接读取成功，不据最初错误宣称站点必须登录或站点不可达。

本报告证明公开资料读取、版本/许可快照、依赖安装与 import/API 兼容检查。**没有据此宣称完成真实模型业务评测、PostgreSQL checkpoint、跨进程恢复、外部副作用、客户系统、离线容器安装或生产部署验收。** 本平台新增功能的实现和集中验收应以对应源码、测试结果和真实服务证据为准。

## 9. 本体、数据、长期流程与治理的全栈实践

以下官方正文在同次调研中已保存到 `platform-stack-official-docs.json` 对应文件；最初 Jena TDB2 专用 URL 返回404，失败保留，改读 TDB 事务文档，不把失败页面当依据。

| 实践 | 官方依据 | 本平台落地与当前边界 |
| --- | --- | --- |
| 明确语义层 | [W3C OWL 2 Overview](https://www.w3.org/TR/owl2-overview/) 区分 Direct Semantics、RDF-Based Semantics 与 DL 结构限制；[SHACL](https://www.w3.org/TR/shacl/) 校验指定 data graph 和 shapes graph | OWL 2 DL 逻辑蕴含、SHACL 约束、DMN 业务决定分开；SPARQL 不自动获得任意 DL 完备蕴含。未知不能当假；不一致、超时和不支持分别返回 |
| 事务与事实版本 | [Jena TDB Transactions](https://jena.apache.org/documentation/tdb/tdb_transactions.html) 将读写工作置于事务中 | 平台先冻结事实快照，全量验证后切换；对象事务/outbox与图投影分开。TDB内部事务不能推定跨源系统一致事务，时区/水位元数据也不等于增量同步已实现 |
| 持久执行不替代幂等 | [Temporal Activity Definition](https://docs.temporal.io/activity-definition) 推荐 Activity 幂等，并指出未能向服务端报告的 Activity 可能重试 | 业务动作固定参数/授权/幂等与回执单独保存；效果未知进入对账。完成活动 replay 不重做，不代表任意外部写入 exactly-once |
| MCP 授权独立 | [MCP Authorization 2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization) 与 [Security best practices](https://modelcontextprotocol.io/docs/2025-11-25/tutorials/security/security_best_practices) 要求面向正确资源的令牌、受保护资源发现、明确同意与代理边界 | 当前连接支持服务端持有凭据/个人或共享范围、只读工具发现与漂移检查；完整OAuth授权发现、个人OAuth登录流、MCP写入尚不能宣称已交付。不得把平台Bearer透传任意外部服务或把MCP session当平台用户身份 |
| 身份与决策分工 | [Keycloak Authorization Services](https://www.keycloak.org/docs/latest/authorization_services/index.html) 与 [OPA Philosophy](https://www.openpolicyagent.org/docs/philosophy) 将身份、资源/作用域及策略决策区分 | Keycloak提供身份，平台持有对象与快照授权，OPA是可选决策适配。查询/检索/工具/报告必须使用同一授权上下文，撤权后不得沿用隐藏数据的推导；生产JWT/OPA部署仍需实测 |
| 版本与发布指针分开 | [MLflow Prompt Registry](https://mlflow.org/docs/latest/genai/prompt-registry/) 当前 v3.17.2，官方说明 prompt versions不可变，alias用于独立路由/回退，评测/trace保存lineage | 采用不可变Agent/Skill版本、来源与依赖摘要，领域包固定引用；不安装MLflow后台。环境指针变更不重写旧任务，回退配置不撤销业务写入；当前没有灰度alias路由和A/B产品能力 |

上述标准和产品文档指导设计，不替代本平台运行证据；特别是标准推荐的 OAuth、分布式事务、可观测和长期恢复能力，必须按源码与实测边界逐项确认，不能由“参考了该标准”推导为实现完成。
