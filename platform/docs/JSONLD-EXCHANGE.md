# JSON-LD 语义交换

本能力面向建设人员及有数据维护权限的人员。普通业务 API、Mock 和 Skill 输入输出仍使用普通 JSON；语义引擎内部继续使用 Turtle／TriG。JSON-LD 用于实例数据的交换，不替代本体、公理、SHACL、业务规则或动作授权。

## 工作台操作

在“快照与推理 → 语义交换（JSON-LD）”中选择上下文。

1. 选择就绪快照，点击“导出快照与来源清单”。下载包的 `document` 是标准 JSON-LD；`manifest` 单独保留包、快照、上下文、来源、语义映射及摘要。
2. 点击“选择实例文件”，上传 `.jsonld` 文档，或者上一步的交换包。交换包中声明的来源不能作为可信身份或正式来源输入。
3. 选择“仅新增对象”或“新增或更新已提供字段”，点击“预览并校验”。预览检查语义字段、对象权限、引用、必填值、状态策略、SHACL 和 OWL 一致性；此时不写入业务对象。
4. 检查预览对象和校验结果，点击“确认导入”。服务端重新授权并检查预览摘要、包及对象版本，事务写入平台对象和 outbox，记录来源并生成新的不可变快照。
5. 快照失败不代表对象提交被撤销。在快照历史重试同一快照；重复确认原导入不会重复新增对象。

上下文、模式或文件改变会使界面预览失效。预览后数据或权限改变，应重新预览。

## 固定上下文

新包可在“构建工作台 → 本体与约束 → JSON-LD 离线上下文”点击“从对象定义生成”，或编辑本地字段含义后计算摘要。修改后遵循已有候选、评测、审核和发布链路。

`DomainPackage.jsonLdContexts[]` 包含 `id`、三段版本、`digest` 及 `context` 对象。摘要针对按键排序、无多余空白、不转义中文的 UTF-8 JSON。上下文随领域包一起装配：同标识同内容去重，内容不同报冲突；不能在运行时更换上下文绕过发布。

旧包未配置上下文时，返回 `derived-package-v1` 兼容视图：由固定包的对象定义及生成器版本确定上下文，摘要与包摘要一起返回，不重写历史包。类型名为 `type_<类型>`，字段别名为 `field_<类型标识长度>_<类型>_<字段>`，避免合法标识组合碰撞。超过 256 项时需显式配置较小上下文。

本轮支持 JSON-LD 1.1 的受限本地上下文：字段别名、IRI、前缀、显式数据类型、对象链接和 `@set` 容器。禁止远程上下文、`@import`、基础地址修改、作用域上下文和动态指令别名。文档可以省略 `@context`，也可以提供与所选上下文完全相同的内联对象；不接受另一份上下文或远程 URL。解析器另外安装拒绝所有外部文档加载的 loader，并运行在已有预算限制的独立语义进程中。

## 对象导入边界

- 只导入领域包声明的显式业务对象。每个对象恰好一种业务类型，`@id` 使用 `urn:uap:<包标识>:<类型标识>/<对象标识>`。外部主键须先按显式规则映射为平台标识。
- 类型由 `classIri`、属性由 `propertyIri` 解析；未配置时使用既有平台命名空间。未知字段、歧义映射、多值写入单值字段、类型不匹配和越权引用都会失败，不静默丢弃。
- 字符串、整数、数值、布尔值和日期沿用对象契约。金额导出为显式类型的词法值，避免 JavaScript 二进制浮点改写。建议交换精确金额时使用上下文声明 `xsd:decimal` 的字符串，或者 `{"@value":"123.45","@type":"http://www.w3.org/2001/XMLSchema#decimal"}`。
- `null`／缺少属性表示没有提供该事实。更新模式合并已提供字段，不以 `null` 删除旧值；缺失必填事实仍会失败。不自动转换单位、币种、时区或推定业务时点。
- 单次文档不超过 2 MB、1000 个对象、50000 个三元组及 32 层嵌套。没有匿名对象标识或任意 RDF 写入权限。
- 导入仅维护本平台对象。正式系统客户资料更新、审批和外部动作继续走已有受控链。Mock 包的导入记录为 Mock；其他上传资料记录为未知来源，不能自行声明为正式来源。
- 新快照使用 `decimal-v1` 数值编码保留业务数据精度；历史快照沿用历史编码及摘要。领域包历史规范化方式保持不变。

## 本体资产中的完整 Dataset

`OntologyBundle.definition.jsonLdContexts[]` 使用相同锁定契约。`definition.files[]` 中的 `abox/*.jsonld` 可以携带完整 RDF Dataset，包括命名图；文件用 `contextId` 指向本定义中的上下文，只有一份上下文时可省略该选择。原文件仍固定 UTF-8 字节摘要，编译结果记录上下文清单。

此入口复用现有本体包审核、发布、研究／发布图筛选、SHACL 和显式 DL 投影。加入文件或技术发布不会把候选声明变成正式业务事实，Dataset 中的实例也不会自动写入业务对象表。需要外部实例的其他 RDF/OWL 构造时，应按已有投影约束处理；不会因为 JSON-LD 语法合法就自动获得业务执行能力。

## HTTP 与 SDK

| 接口 | 行为 |
| --- | --- |
| `GET /api/packages/{id}/versions/{version}/jsonld-contexts` | 返回固定上下文、包摘要及生成来源 |
| `GET /api/snapshots/{id}/jsonld?contextId=...` | 返回 JSON-LD 文档和来源清单；重新检查快照授权 |
| `GET /api/snapshots/{id}/jsonld/document?contextId=...` | 以 `application/ld+json` 返回标准实例文档 |
| `POST /api/semantic/jsonld/imports` | 创建服务端预览；输入见 `JsonLdImportInput.schema.json` |
| `GET /api/semantic/jsonld/imports/{id}` | 仅原创建用户、原租户且当前仍有权时查看 |
| `POST /api/semantic/jsonld/imports/{id}/commit` | 仅接收 `expectedDigest`，不能替换预览对象或来源 |

导入请求的 `document`（已解析对象或列表）与 `documentText`（UTF-8 文件原文）必须二选一。工作台使用 `documentText` 传递文件，由服务端精确解析金额；支持原始 JSON-LD 和包含 `document`、`manifest` 的交换包，清单中的来源声明不作为可信来源。预览另附 `displayValues` 字符串视图，供浏览器准确显示数值；导出直接下载响应字节，不经浏览器重新序列化。

TypeScript SDK：`jsonLdContexts`、`exportJsonLd`、`jsonLdDocument`、`previewJsonLd`、`jsonLdImport`、`commitJsonLd`。Python SDK 使用对应的 `jsonld_contexts`、`export_jsonld`、`jsonld_document`、`preview_jsonld`、`jsonld_import`、`commit_jsonld`。JavaScript 调用者处理精确数字时使用 `documentText`；对解析后的数字仍需遵守 JavaScript 的数值精度边界。

示例文件位于 `examples/jsonld/`，包含通用领域包和明确标记的合成实例。示例将业务日期显式配置为 ISO 日期文本（`xsd:string`），以匹配当前 DL 运行视图；JSON-LD 交换支持 `xsd:date`，但此数据类型超出当前 OWL 2 DL 校验范围，作为业务推理事实导入时会明确返回不支持，不能确认提交。完整日期类型仍可保留于本体包证据图，不通过补时分秒或静默改类型使其通过。安装示例会新增示例资产及数据，不能冒充真实客户资料。

## 升级及回退

迁移 `V21__semantic_exchange.sql` 仅增加预览表与索引。既有包、任务、连接、数据和摘要不批量改写。回退使用原已验证构建；新预览表可保留，不需要删库。旧版本无法提供新交换接口，也不承诺理解新版本创建的精确数值快照，应使用新版本完成这些记录的恢复。

验收应分别记录：协议校验、真实语义引擎、SQL／权限集成、浏览器操作以及现有回归。合成样例通过不代表真实银行接口、制度、模型质量或生产发行验收。
