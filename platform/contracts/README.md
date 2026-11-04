# Public protocol schemas

The JSON Schema 2020-12 files define the public boundaries for DomainPackage, ExecutionContext, CapabilitySpec, EvidenceResult, ActionCommand and ArtifactSpec. Regenerate with `python contracts/generate_schemas.py`. The schema identifiers are stable logical identifiers, not network dependencies. Resolve cross-schema references from this folder through a local schema registry.

Validation is layered: JSON Schema checks protocol shape; core checks package references, immutable version state, tenant authorization, optimistic revision and workflow graph integrity; semantic checks RDF, SHACL, OWL consistency and FEEL/DMN; worker checks capability schemas, policies and actual effects. A structurally valid package is not a business or production acceptance statement.

The domain contract includes Studio page layouts, component bindings, exact-value queries, columns, pagination, kanban grouping and chart values. Mapping `source` holds descriptive time-zone/watermark metadata; it does not enable incremental synchronization or date conversion. Snapshot input bindings accept an optional Studio asset `id`, while `name` is the computed execution variable. Agent budgets, collaboration, local object policies and Action preconditions have explicit property and bound checks.

`ExecutionContext.packageId` also accepts the exact internal `_platform` value, and its `agentId` accepts the exact internal `_workflow_skill` value. These exceptions do not broaden public domain identifiers. A read CapabilitySpec may expose `approvalPolicy: none`; a write cannot use that value.

`report.resultSchema` is an optional local JSON Schema object for the complete business result. Worker combines it with its built-in complete-result schema, preserving required facts, decisions, citations, limitations and model-use fields. Rendering returns `templateDigest`, `resultSchemaDigest` and `resultDigest`. ArtifactSpec allows those bindings together with package and snapshot identifiers/digests. Revisions retain the original business result and revalidate it under the same package result schema.

Generation is separate from validation. The current development phase regenerated the files and compiled Core test sources with `-DskipTests`; schema validation, runtime tests and integration qualification remain assigned to the centralized test phase.

The additive lifecycle/Harness schemas are AgentAssetReference, HarnessSessionInput and HarnessTurnInput. DomainPackage.assetReferences pins exact definition and dependency digests; businessApp defines the published business facade. Action/workflow inputSchema describes explicit business operation forms. Runtime engine checkpoint formats remain private.

`DraftTemplate` and `DocumentDraft` define deterministic, unsigned document drafting. `DomainPackage.draftTemplates` pins text, schema, authorized Agent IDs and snapshot field bindings. The read-only `document.draft` capability accepts only template ID/version; Core resolves fields from its persisted run and snapshot. Missing values create an explicitly incomplete draft, never a signable document. Bodies and digests persist with the task/report; Human pending evidence binds the same draft digest. See `docs/document-drafting.md` for Skill and workflow inputs.


协议 2.0 增加 DomainProfile、SemanticMappingSet、PackageAssemblyInput 和 SkillSpec。行业包、企业实施配置、业务应用的装配由服务端解析，客户端不得写入 resolvedDomainProfiles、resolvedSemanticMappings 或 assemblyManifest。领域资产由独立审核人发布，废弃版本仅供既有引用，退役后执行被拒绝；技术发布不会将映射中的待审声明自动改为已审。

应用草稿允许跨公共包引用尚未展开的资源；封存时合并并验证完整依赖。封存包状态为 CANDIDATE，仅装配评测器可在临时可信作用域执行只读 Agent，既不能业务部署也不能正常执行。评测记录真实任务号、确定性断言和快照，不接受客户端自报通过；只有匹配候选摘要与当前依赖的成功评测才能发布。评测中断后允许携带最新 revision 重新评测只读候选，不会恢复或重放外部写入。

连接修订历史保留服务端加密凭据，公共接口不返回密文；既有包继续引用精确修订，同时每次调用检查当前共享范围、停用和历史修订撤销。协议 2.0 映射也必须声明 connectionRevision。切换正式连接必须形成新的装配、评测和发布版本。

DomainProfile.operations 的输入输出 Schema、读写类型、前置条件、幂等和证据要求定义原子能力边界。preconditions 为固定 FEEL 字符串数组，Core 使用具体调用参数求值；未知或失败均拒绝。evidenceRequirements 为固定 JSON 路径字符串数组，Worker 检查工具回执。服务域与操作授权叠加原有对象、包和能力权限，每次工具调用重验。

装配执行用例 executionTests 与规则用例 tests 分开管理。前者绑定候选实际快照，包含 agentId、inputs、expectedDecisions 和 assertions；至少分别断言一项 result.skills.<索引>.output... 与一项 evidence.skillExecution... 或 evidence.toolExecution...。断言支持 equals、present、not_empty、gte、lte，保存实际值和预期值。只通过规则用例不能发布应用，客户端提交 passed 也不能替代执行证据。候选快照与任务不能出现在业务默认快照、会话及任务详情中。

评测默认使用显式 seed 和包内 executionTests。需要同步外部映射时传 syncMappings: true，并在 cases 中提供针对该次同步快照的独立预期；此时不会复用 seed 对应的 executionTests。评测不会声明模型答案质量合格。

封存前的源应用单独保存并校验 SHA256，可通过 GET /api/package-assemblies/{id}/source-application 导出原定义及其摘要。行业依赖继续使用已发布不可变版本，避免将展开后的候选误作下一轮源定义。Python SDK assembly_source_application、TypeScript SDK assemblySourceApplication 提供同一接口。

SkillSpec 的 bind 节点可声明 conversions：field、kind、from、to、factor、可选 dimension/evidence/scale/rounding。单位转换使用受限通用单位表、明确维度和正十进制字面倍率；币种转换必须引用工具派生汇率与证据，核对币对、汇率和真实时点，并保留来源。转换输出精确十进制字符串，指定 scale 时必须指定 half_even 或 half_up。语义绑定自身不隐式改变数值，未配置转换不得静默修正单位或币种。

JSON-LD 交换使用固定本地 `LockedJsonLdContext`；领域包和本体包的可选上下文分别随各自版本发布。`JsonLdImportInput` 的 `document` 与 `documentText` 必须二选一；浏览器传文件原文，服务端精确解析。预览及确认不接收可信来源模式，提交固定服务端预览摘要。HTTP 路由、数值精度和支持边界见 [JSON-LD 语义交换](../docs/JSONLD-EXCHANGE.md)。
