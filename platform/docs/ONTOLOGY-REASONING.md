# 本体查询、结论依据与 Agent 接入

2026-11-10 文件实例补充：TriG、Turtle和固定上下文JSON-LD可经明确分组选取进入同一逻辑快照，并将原件摘要、分组和筛选依据带入解释与下载证据。配置、边界及兼容行为见 [文件实例资料接入](ONTOLOGY-ABOX.md)；未选中的分组不会自动参与推理。

2026-11-10 补充：当前实现增加逐约束检查视图、目标覆盖、精确查询比较、技术控制回执和诊断用途标记，见 [语义质量控制与诊断用途](SEMANTIC-CONTROLS.md)。以下原接口及解释协议保持；`COMPLETED/TRUE` 不代表输入质量或业务放行。

本批在现有 RDF/OWL、Jena、HermiT 和 KIE 服务上新增解释能力。平台继续管理模型、凭据、权限、固定版本、运行与工件；解释查询不会直接调用模型，也不修改业务对象。任务间协调和任务内 Agent 执行沿用现有机制。

## 使用入口

建设工作台 → 连接数据 → 数据核验 → 推理与依据。先选择应用及固定数据版本，再选择对象、关系或概念。名称来自该固定数据版本；低频组合条件和解释数量进入高级设置。来源与技术详情按需展开。

可执行问题包括：对象类型、对象关系、数据属性事实、概念包含与等价、概念或组合条件的可满足性、概念层级，以及矛盾诊断。组合条件支持交、并、否定、存在、全部、对象属性基数和指定对象值；可使用受限结构化表达式或完整 IRI 的 Manchester 类表达式。它不是任意 SPARQL 查询的完整 DL 蕴含模式，也不支持任意脚本、外部本体导入或主机函数。

## 接口与原运行

HTTPS 入口 `https://124.221.210.78:9443/platform/`，API 基址 `https://124.221.210.78:9443/platform/api`。现有身份认证与权限继续生效，不引入新业务 token 或模型密钥。

| 方法 | 基址后的路径 | 用途 |
| --- | --- | --- |
| GET | `/semantic/reasoning/vocabulary?snapshotId={id}&search={名称}` | 当前授权固定版本的概念、属性与对象；按组最多2000项，可搜索 |
| POST | `/semantic/reasoning` | 新建或按请求编号复用一次检查 |
| GET | `/semantic/reasoning/runs/{runId}` | 续查原运行 |
| GET | `/semantic/reasoning/runs?snapshotId={id}` | 当前数据版本最近100项可见检查 |
| GET | `/semantic/reasoning/runs/{runId}/evidence` | 下载已封存 JSON，校验原件 SHA256 和字节数 |
| POST | `/internal/executions/{parentRunId}/reasoning` | 仅内部服务使用；绑定父运行和服务器确定的数据版本 |

OpenAPI 沿用 `/api/openapi` 与 `/api/swagger-ui`，输入契约为 `contracts/ReasoningRequest.schema.json`。内部 Semantic `/reason` 不向业务调用方直接开放。

请求示例中的编号是合成技术验收包的实际命名空间，需将数据版本替换为调用身份有权读取的快照：

```json
{
  "clientRequestId": "my-check-001",
  "snapshotId": "实际数据版本编号",
  "questionType": "entails",
  "kind": "type",
  "subject": "urn:uap:ontology-reasoning-acceptance:Company/alice",
  "object": "urn:uap:ontology-reasoning-acceptance:Party",
  "includeExplanation": true,
  "maxExplanations": 1
}
```

`clientRequestId` 最长50字符；同租户、同调用者、相同固定输入复用原运行，变更请求内容会拒绝。调用前保存该编号。发生超时、网络中断或下载失败时先 GET 原运行或重新下载原件，不换编号重发。恢复进程不会自动重放一次没有完成记录的请求；仍显示执行中的原运行必须作为未确认结果处理。

`questionType` 为 `entails / satisfiable / classify / consistency`。`entails` 的 `kind` 为 `type / objectProperty / dataProperty / subClassOf / equivalentClasses`。只支持固定知识空间中已有的命名实体；表达式不自动补造类别、关系或事实。数据属性值通过 `literal.value` 与明确的 XML Schema 数据类型传递。

## 结论与解释分别记录

| 字段 | 状态与含义 |
| --- | --- |
| 运行 `status` | `RUNNING` 执行中；`COMPLETED` 指计算完成；`PARTIAL` 指预算不足或解释未完成；`FAILED` 指执行失败或不支持 |
| `result.computeStatus` | `COMPLETE / INCONSISTENT / UNSUPPORTED / TIMEOUT / RESOURCE_LIMIT / FAILED` |
| `result.truth` | `TRUE` 有正向证明；`FALSE` 有逻辑否定的证明；`UNKNOWN` 两者均无法证明；非完成计算不返回真假 |
| `result.explanation.status` | `AVAILABLE` 有复核过的依据集合；`NOT_ENTAILED` 没有已证明结论；`NOT_APPLICABLE / NOT_REQUESTED / TIMEOUT / RESOURCE_LIMIT / ERROR` 分别保留 |
| `result.explanation.justifications` | 开源库提供的子集最小公理集合；平台用实际 HermiT 再次检查其充分性 |
| `result.graph.kind` | `JUSTIFICATION_GRAPH`，表示来源→依据集合→结论的支持关系 |
| `proofTreeAvailable` | 当前固定为 `false`，不把依据集合包装成逐步形式证明树 |

逻辑矛盾的检查可以正常完成并返回 `computeStatus=INCONSISTENT`，这不是业务通过。缺少事实不自动等于不成立。可满足性为真只说明概念可能有实例，不表示已有业务实例，也不是业务审批。

初版限制：每次最多5000条逻辑公理；表达式树最多64节点、深度10；解释最多3组、每组最多100公理，默认1组；解释预算默认8秒、上限10秒。整次任务继续受隔离 JVM 的硬超时和队列限制。`enumerationComplete=false`：不承诺枚举全部解释，也不承诺全局最少条数。HermiT 计算结果与解释搜索是否完整分别展示。

## 版本和来源

新数据快照将实际本体文件、应用内规则及业务事实文档连同 SHA256 锁定到 `sourceDocuments`，该字段参与输入摘要与快照完整性校验。对象事实记录对象类型、编号和修订，解释记录快照编号。来源公理解析只借用同一固定快照中的实体声明，不增加逻辑事实；只有匹配的原始公理才关联文件。

历史快照没有文件级资料时，只能追溯到固定快照并显示 `SNAPSHOT_ONLY_OR_PARTIAL`，不得补造源文件关系；无需覆盖旧快照。旧快照摘要算法保持兼容。文档制作、指标查询和重试构建的完整性校验同步包含新增的可选来源字段。

证据复用现有 `agent_runs` 与 `report_artifacts`，无需新增业务表。JSON 原件包含请求、父运行、本体与应用版本绑定、快照摘要、来源、结论、解释和预算；返回工件的 SHA256、字节数及下载路径。当前权限与整个本体知识空间的访问权在执行、续查、历史与下载时重新校验。

## Agent 调用

通用只读工具 `semantic.reason`，版本 `1.0.0`。将其加入 Skill 的 `toolIds`，再将 Skill 固定给 Agent，经过正常定义校验和发布。不能只在提示词声称加载工具。服务端校验工具清单、配置摘要、当前身份、运行状态及绑定快照；模型不能传入替代的 `snapshotId`、身份、源文件或自行指定子运行编号。

Skill 指引说明怎样选择问题和解释结果；实际执行产生独立子运行、原件摘要和父运行引用。Agent 的模型使用记录、Skill 加载及 `semantic.reason` 工具记录分别保留。模型可解释已有结果，不能替代语义引擎改写真假结论。

## 验证与交付边界

`tools/verify_reasoning_delivery.py` 使用独立 `ontology-reasoning-acceptance@1.0.0` 合成包，覆盖正向、逻辑否定、未知、传递关系、数据属性、组合条件、可满足性、分类、一致性、下载摘要、原运行复用与旧接口。实际执行结果保存在本批交接回执，不以脚本存在作为通过。

引擎、Core 治理、Worker 准入、实际 HTTP、真实模型调用和浏览器分别验收。未逐个接入的银行业务不会因这些技术测试被宣称完成。逐步证明树、业务制度人工确认和所有业务 Agent 的生产验收不包含在本批完成声明中。
