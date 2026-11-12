# 语义质量控制与诊断用途 v1

2026-11-10。面向建设、审核、运维与接口开发人员。本文是实现参考和使用指引；各项实际发布与测试结果以本批交接回执为准。基于既有本体引擎、Core 权限、独立审核、不可变快照及工件实现，不新增模型或调度系统。依据为 v1.14.1 工程规范和 `reviews/20261110-v1.14.1-规范与平台实现对照评估.md`；原规范、原包及旧证据保持原字节。

## 验证依据和受检范围

`definition.validationPlan` 与应用 `ontology.validationPlan` 使用 `contracts/SemanticValidationPlan.schema.json`。未配置时采用版本 1、推导后视图；要求明确来源的约束应显式选择 asserted。服务端保存实际设置并参与快照输入摘要。不同包的默认视图冲突或同一约束设置冲突时拒绝组合。

```json
{
  "version": "1",
  "defaultView": "derived",
  "shapes": [{
    "shapeIri": "urn:business:RequiredRegistration",
    "view": "asserted",
    "expectedFocusNodes": ["urn:business:loan-001"],
    "minimumTargets": 1
  }]
}
```

每项返回 `validationView / expectedFocusNodes / actualFocusNodes / missingFocusNodes / actualCount / coverageStatus / conforms`。推导后视图包含当前固定输入的实际 DL 分类、物化事实与 RDFS；原始视图不能用推导值补足来源必填要求。应检对象须由本次范围独立声明，不从实际结果倒填期望。未声明独立期望时只证明固定 SHACL 目标选择器的结果，不宣称全部业务对象已覆盖。

零目标默认 `TARGET_COVERAGE_UNCONFIRMED`，独立期望缺失为 `TARGET_COVERAGE_GAP`，已停用约束为 `SHAPE_DEACTIVATED`。允许空范围须声明 `allowEmpty:true` 和 `scopeReason`，不得同时要求非空目标。引擎只记录候选范围；Core 要求独立审核当前定义摘要后，才能将该项视为已确认不适用。无任何 shape 与声明了 shape 却无实例分别记录。

## 固定查询与期望

`definition.queries` 和 `definition.queryContracts.queries` 为兼容别名，只传一种即可；同时传入必须一致。所有 `queries/cq/*.rq` 均须有执行契约，契约必须引用固定文件；遗漏、重复编号、未知比较方式、未知执行字段与不支持视图拒绝。实际返回声明数量、执行数量、逐查询实际结果与独立期望。

| comparison | 比较内容 |
| --- | --- |
| exact_set | 类型化行的精确集合，额外行失败 |
| multiset | 保留重复次数的精确集合 |
| ordered | 精确序列；解析后的查询必须有 ORDER BY |
| numeric_tolerance | 同行同列比较，指定数值列的绝对容差；类型须匹配，其他列精确比较 |
| ask | 实际布尔与 expectedBoolean 比较，预期 false 可通过 |

`expectedBindings` 的每格包含 `termType`（iri/literal/bnode）、`value` 和适用的 `datatype` 或 `language`。IRI、字面量、语言和数据类型不互换。数值容差使用十进制，不转换为浮点猜测。numeric_tolerance 按行序配对，应使用稳定排序。跨运行空白节点标识可能不同，应避免用不稳定标签作为长期期望。

```json
{
  "id": "CQ-1", "file": "eligible.rq", "comparison": "exact_set",
  "expectedBindings": [{"loan": {"termType":"iri", "value":"urn:business:loan-001"}}]
}
```

旧契约行数、必需值、禁止值及列断言保持支持；完整 IRI 采用全值匹配，旧短名称仅匹配完整本地名，不能作子串/前缀匹配。旧契约不会自动升级成精确集合。查询答案、比较、预期和执行证据独立保留。快照在自己的固定数据上重新执行查询，不复用编译时的通过布尔值。

仅声明列要求或禁止值，不能让意外空结果通过。空结果须由精确比较的空 expectedBindings、负向 ASK、明确空状态或显式允许零行的行数条件表达；没有这种独立声明时返回 unexpected_empty_result_without_explicit_expectation。2026-11-10 修订版使用独立云端反例复现并补齐此边界，前一版与原结果保留。

## 控制回执与发布

Semantic `controlProtocol=uap.semantic-controls/1`；Core `controlGate.protocolVersion=uap.control-gate/1`。回执包括执行状态、检查结果、适用性、适用证据、控制结果、原因、绑定摘要和门禁结论，字段规范见 `contracts/ControlReceipt.schema.json`。

执行 completed 才可有 pass/fail；timeout、incomplete、not_supported、not_run 与 error 不会变成逻辑 FALSE。Core 从内部引擎字段复核每项结果与完整控制清单，将证据引用转换成可校验内容摘要；非空字符串或客户端确认布尔不足以通过。未知枚举、矛盾回执、空清单、缺证据和未满足条件均阻断。

控制涵盖支持范围、逻辑一致性、数据约束、目标覆盖与声明的能力问题；诊断增加输入质量、执行完成、结果一致性、确定性及按请求需要的解释控制。整组汇总为 eligible 才满足本次技术条件，`businessAuthorization` 恒为 false。技术门禁不替代原业务审批、当前工具权限、业务事实认定或银行验收。

本体草稿验证、提交、独立审核发布、组合校验、候选评测、数据快照与业务运行接入既有 Core。仅缺少空范围独立确认时允许提交审核，批准时绑定当前定义复核。新提交不得凭旧引擎 valid=true 绕过当前门禁；历史已发布版本保留原证据与兼容读取，不偷偷标为新版验收。

## INVALID 只读诊断

`POST /semantic/reasoning` 继续允许 READY 和 INVALID。结果与 JSON 原件新增 `snapshotStatus / snapshotDigest / validationProfileVersion / inputQuality / diagnosticOnly / purpose / businessUseEligible / businessAction / controlGate`。INVALID 返回诊断用途、businessUseEligible=false、businessAction=null；旧质量记录返回 LEGACY_NOT_REASSESSED，不冒充当前通过。

执行完成不等于控制通过。逻辑 TRUE 可以与输入 INVALID 同时存在；UNKNOWN 不作为业务依据通过。负向 CQ 得到自己预期的无结果/false，可使该回归断言通过。矛盾诊断可执行完成，但一致性门禁失败；解释预算不足单独保留，是否阻断取决于本次是否请求解释。已复核的 AVAILABLE 不要求枚举所有解释。

沿用 `/semantic/reasoning/runs/{runId}` 与 `/evidence` 续查、续取原件；JSON 包含原 runId、输入绑定、结果及摘要。无效数据的业务 `/runs` 和普通事实查询仍由现有入口拒绝。新增字段保持现有结果协议兼容，未改产研 Demo answer 的 summary/files/smokeSteps。

## 验证、问答与边界

定位与复现：`SemanticControlsTest`、`SemanticControlsHttpTest`、`ControlGateServiceTest`、`OntologyBundleLifecycleTest`、`ReasoningServiceTest` 和 `tools/verify_semantic_controls.py`。浏览器、HTTP、夹具与模型分别记账。本批机制为确定性计算，不需要新模型调用。

手册检索：如何查看实际受检对象？见操作手册 3.9“检查是否覆盖了本次业务对象”。结果成立为什么不能办理业务？见“数据未通过时，怎样只读排查”。审核员能否放行空范围？只有当前定义已记录依据且独立审核后才可确认。不支持状态如何处理？保留原因，补齐所需输入或执行能力后新建验证，不伪造通过。旧版本为何提示未复核？历史快照按原件保留，本次规则不回填历史证据。

本次补齐四项已确认机制，不声称全部 v1.14.1 业务规范、八项控制的全部银行规则、任意 SHACL 扩展、所有视图组合、完整证明树或生产银行验收已完成。组合视图冲突当前明确拒绝，需由建设人员统一或逐约束显式配置。
