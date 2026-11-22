# 业务端数字员工对话与执行过程

日期：2026-11-12。用户要求：业务人员从 Agent 卡片直接进入连续对话，并能查看可核实的分析及执行过程。当前已实现并部署到完整平台，原银行接口、本体版本、模型凭据和历史运行保留，未修改其他业务服务。

## 使用入口

打开 `https://124.221.210.78:9443/platform/#/business` → **智能助理** → 在数字员工卡片上点 **开始对话**。

- 卡片展示名称、用途、技能及固定版本；目录按当前用户权限返回，支持搜索和每页12项。
- 对话支持连续补充、Enter发送、Shift+Enter换行、中文组词保护；“对话记录”恢复原事项，“新对话”另建事项。
- 右侧“工作过程”依次呈现分析摘要、实际工具调用、规则判断、核验范围和交付文件；手机从“工作过程”打开抽屉。
- 每条回答可选择对应原运行；查看报告、下载原证据只取原件，不生成新运行。草稿在同页目录和历史间切换保留，离开主菜单时提醒。
- 分析摘要来自可核实的模型处理与工具状态，不是模型内部完整思维链，不直接展示未筛选的原始工具内容、提示或凭据。

## 实际接入与范围

金融卡片：`bank:recommendation`，员工 `wealth-loan-recommender`；本次真实两轮验收固定域包 `wealth-loan-recommendation-runtime@1.2.0`，Skill `recommend-products`，本体 `wealth-loan@1.0.3`，银行工具契约1.2.1。复用前批已验证银行会话和四个独立受控工具；不通过另一套模型或临时推荐脚本绕开平台。

收尾在2026-11-12 15:39:16（北京时间）检测到另一路移动银行接入将部署更新为1.2.1、修订5，元数据标记`externalBffScopeRevision`；其`recommendationAssets`、本体及规则摘要与1.2.0一致。本任务没有写入这项授权或回滚它。当前新卡片按服务器已部署1.2.1创建，旧1.2.0会话和原运行继续可读；旧会话不会静默切换版本执行，需要按页面提示开始新对话。本次不把1.2.0的真实模型验收冒称成1.2.1的新模型执行。

客户仍仅为已有服务器身份绑定的 `P3401000002`，授权到期 `2026-12-11T00:49:22.641Z`。没有签发新密钥、扩展客户范围或修改业务数据服务。新页面不允许传客户编号、任意URL、密钥、模型模式或固定版本覆盖服务器配置。

其他数字员工按已部署应用的主Agent、明确业务入口、执行模式及原Harness会话协议接入。未配置业务对话入口的技术包不能按默认首个Agent冒充就绪：当前 `TEST_ONLY 本体核验员` 显示“需配置”，点击说明缺项。配置、权限与依赖应由原应用维护者按正常版本流程完成，本次没有改写其应用。

目录可见不等于全部能力已验收。本次真实成功链路是理财推荐；普通应用适配由隔离测试验证，既有技术包一次失败调用原样保留，没有计为普通Agent执行成功。

## 实现与接口

新界面复用“智能助理”原菜单，没有增加顶层菜单。服务器使用原 `platform_assets` 存会话绑定和消息引用，银行/Harness负责原执行，不增加调度层或数据库结构。版本、客户授权、租户、环境和用户归属在服务器重检，历史会话按原运行读取。

```text
GET  /platform/api/business/agent-chat/agents?q=&offset=0
GET  /platform/api/business/agent-chat/sessions?offset=0
POST /platform/api/business/agent-chat/sessions
GET  /platform/api/business/agent-chat/sessions/{id}
POST /platform/api/business/agent-chat/sessions/{id}/turns
GET  /platform/api/business/agent-chat/sessions/{id}/process?runId={originalRunId}&after=0
```

创建只接受 `agentKey/clientSessionId`。消息接受 `prompt/inputs/expectedRevision/clientTurnId`；银行会话不接受外部事实输入。两次发送相同消息编号只查原请求；内容变化不能复用编号。提交未知时查询原会话，禁止自动换编号执行。

过程接口要求运行属于当前会话，原会话属于本人、当前租户和环境。执行事件按游标去重，仅投影工具标识、状态、输入/输出摘要及错误代码；不转发模型原始reasoning内容或服务凭据。规则真、假、未知分别统计；SHACL零适用目标不展示成通过。

新会话执行继续要求现有 ADMIN / BUILDER / OPERATOR 及应用范围；本次没有为所有 BUSINESS_USER 自动扩权。未开通者由平台管理员分配对应操作权限。历史列表每页12条，来源扫描上限500条会话记录；对话面板显示最近100轮，保留原任务及证据。此上限和来源范围在接口声明，不虚报全量。

## 实际验收

| 验证 | 结果 | 证据 |
| --- | --- | --- |
| 完整Core回归 | 329通过，0失败；含新增10项会话安全/路由用例 | `CORE-REGRESSION-FINAL.json` |
| 完整Studio检查及构建 | 171通过、类型检查及生产构建通过 | `studio-build-final.log`及最终重构建日志 |
| 页面夹具 | 卡片、缺项、连续对话、独立规则真值、历史恢复、手机、无横溢出/运行错误，共8项通过 | `UI-FIXTURE-ACCEPTANCE.json`；明确TEST_ONLY，没有模型调用 |
| 真实首轮 | `a1a0b293-d595-4f59-82ff-73b9cd15d2da`，PARTIAL / NEED_INPUT | 识别5万元，补问缺项；真实DeepSeek2次响应 |
| 真实补充 | `49f5478e-dc5c-4398-9a78-6c5b0858082c`，COMPLETED / RECOMMENDED | 真实DeepSeek2次响应，四工具实际执行，推荐3项 |
| 规则与检查 | A31、D12各50真；D17为22真、23假、5未知；SHACL检查22目标 | 原证据及新过程接口一致 |
| 原件读取 | 两轮报告/证据共4份，严格CA验证并记录SHA256/bytes | `ORIGINAL-HTTP-ARTIFACTS.json` |
| 浏览器实际检查 | 卡片进入、两轮对话、工具链、规则结果、报告与原证据已验证；历史/草稿恢复、报告关闭、手机面板和不重复提交通过 | `LIVE-BROWSER-ACCEPTANCE.json`与`FINAL-BROWSER-ACCEPTANCE.json`需结合阅读 |

会话编号：`chat-6d9d2df18fab63955ed474403c7bd676db10`。浏览器使用现有Playwright与Edge，Browser插件不可用。首次真实浏览器脚本误用英文Close定位，执行与下载成功后在关闭报告处超时；后续只读取原会话修正定位，无新消息和模型调用。原失败记录保留，不能把第一次脚本整体记作通过。

技术自测应用的失败运行 `b1291fd6-adf3-4b3e-83fd-6e318f33542f` 为 `CAPABILITY_SCHEMA_INVALID`；源应用没有明确业务入口及相应技能输入，本次用它验证了失败事件确实可见，随后新增入口门禁，阻止继续以就绪卡片启动。没有削弱技能契约或修改源应用来掩盖失败。

推荐索引仍为 `PN19000100_A`、`PNHY240370_C`、`PNHY250098_B`。实际排序69分来自已绑定策略，不是模型主观打分。正常场景5项风险映射未知、产品来源范围PARTIAL等前批限制继续保留；`TEST_ONLY_BANK_RECORDS/SCENARIO_ONLY/businessApproval:false` 不变，页面和截图都不构成银行正式批准。

## 手册、部署与回退

操作手册已更新到1.7，保留43张有清单的截图，新增本次真实云端卡片和对话过程截图。在线章节、离线HTML、PDF、图文ZIP来自同一份文档和图片清单；下载地址为 `/platform/manual/index.html#section-2-3`、`/platform/manual/manual.pdf`、`/platform/manual/manual-bundle.zip`。

完整Core与Studio发行：`/opt/yitong-uap/full/releases/20261112T073336974034Z-business-agent-chat-v1`。Worker、Temporal Worker及语义引擎代码本次未改，继续原已验证发行；银行本体/模型/工具绑定继续原已验证版本。没有因界面升级重启这些执行器，也没有开放新公网端口。平台身份和其他业务服务不动。

最终Core JAR摘要 `22fe489f74bdf1f899ed64015f959bd2ab0d6a693dea5af4689d15109a66f956`。升级前受限备份在 `/opt/yitong-uap/full/shared/private/business-agent-chat-before-final-20261112`，保存网关配置及可验证的数据库快照；本次无结构迁移，不自动回灌数据库或删除升级后的会话。

回退时确认没有活动运行，恢复备份网关配置、移除本批末尾 `zzzzzzzzzzzzzzz-business-agent-chat-final.conf`，仅重载并重启自身Core和自身网关。若需要回到本任务开始前，进一步按首轮备份 `/opt/yitong-uap/full/shared/private/business-agent-chat-before-20261112` 和首轮 `zzzzzzzzzzzzzz-business-agent-chat-core.conf` 撤回。本次只保存回退材料，未执行真实回退。

源码验证、云端哈希回读、受保护55个容器/5份网关配置、实际Worker/产研服务PID、手册一致性及空间收尾，以交付目录`FINAL-HANDOFF.json`和`MANIFEST.json`实际回执为准。构建仍有原有大体积公共JS警告；本次聊天组件按需加载，没有把消除全平台包体积问题计为交付。

本地运行证据：`D:/CodexRuntime/yitong-universal-agent-platform/business-agent-chat-20261112`。交付目录：[业务端数字员工对话-20261112](E:/屹通/项目/通用智能体平台/server/交付/业务端数字员工对话-20261112)。Z盘不可用时保留本地与云端交付，长期归档为`PENDING_Z_UNAVAILABLE`。
