# 银行本体锁定适配

`reference-1.0.0/bundle.json` 是可导入 OntologyBundle 草稿，不是已发布事实。`originals/` 保留 E 盘本体输入原字节，`source-manifest.json` 记录摘要。源本体版本 0.1.0 与平台适配包版本 1.0.0 分别管理。

平台编译器保留完整命名图、全部 SHACL-SPARQL 和 18 CQ 契约。文档日期、来源、声明信封等元数据留在完整证据图；DL 投影依据显式 metadataTerms 保留业务概念和公理。每个排除项生成投影记录，不把研究候选升级为银行已审事实。

BOC 公开声明当前全部待业务审阅，原发布图为空；适配包技术发布也不会改变此状态。Mock 业务对象应进入单独业务图并明确标记 MOCK，不伪造 BOC 事实、准入制度、权限或价格。

## 1.0.1：TEST_ONLY 合成实例（2026-11-29）

1.0.0 选中的实例图为空（`projection.abox` 未设置），所以在全新部署上 SHACL 形状找不到任何检查对象，Core 判定为 `TARGET_COVERAGE_UNCONFIRMED`，不予通过。

`reference-1.0.1/` 按以下方式生成：

```
python3 banking/ontology/build_bundle.py --derive-from banking/ontology/reference-1.0.0 \
  --abox banking/ontology/test-only/mock-instances-v1.trig --version 1.0.1 --output banking/ontology/reference-1.0.1
```

1.0.1 与 1.0.0 的区别只有以下几处：

- **1.0.0 的 63 个文件逐字节保留**，`reference-1.0.0/` 本身不改。
- **新增一个合成实例图** `urn:china-banking:graph:test-only:mock-v1`（文件 `abox/test-only/mock-instances-v1.trig`），并在 `projection.abox` 中把它选为实例图。
  - 图中实例全部使用测试命名空间 `urn:china-banking:test:`，写法沿用包内已有的 TEST_ONLY 正例。
  - 它们不是 BOC 事实，不代表业务审阅，也不批准任何来源。
  - `source.businessReview` 仍为 pending。
- **13 个实例层形状都有检查对象，并且全部符合。** 故意把同一对象同时标成账户和合同，会被阶段形状判为违规（已实测）。
- **另外 4 个证据信封形状在验证计划中允许为空，并写明了原因。** 这 4 个是 `AssertionShape`、`TemporalEvidenceShape`、`SourceDocumentVersionShape`、`ReleasedAssertionShape`。
  - 它们要求的属性都属于 `projection.metadataTerms`，引擎按设计不允许这些属性进入实例事实，所以在实例视图里永远不会有检查对象。
  - 它们约束的是证据图，而证据的发布图在业务审阅前为空。
- **语义引擎的测试** `OntologyEngineTest` 同时断言：1.0.0 校验不通过，1.0.1 校验通过。

引用的变化：

- 6 个银行应用包升到 1.0.1，引用本体 1.0.1。
- 领域资产升到 1.1.1。
- 原 1.0.0 和 1.1.0 全部保留。

## 1.0.2：业务用户可读（2026-12-18）

1.0.1 的读取角色是 BUILDER、REVIEWER、OPERATOR。Core 在创建运行时检查应用引用的每个本体，所以只有业务用户（BUSINESS_USER）的账号在银行应用上发起任务、执行已批准的变更，都会被拒（`ONTOLOGY_SCOPE_DENIED`）。

`reference-1.0.2/` 按以下方式生成：

```
python3 banking/ontology/build_bundle.py --derive-from banking/ontology/reference-1.0.1 \
  --read-roles BUILDER,REVIEWER,OPERATOR,BUSINESS_USER --version 1.0.2 --output banking/ontology/reference-1.0.2
```

1.0.2 与 1.0.1 的区别：

- **只改了 `accessPolicy.readRoles`**：增加 BUSINESS_USER。
- **其余全部不变**：64 个文件逐字节保留，投影、验证计划、查询契约、`source` 的审阅状态都不变；`reference-1.0.1/` 本身不改。
- `source-manifest.json` 的 `derivedFrom.changedAccessPolicy` 记录改前和改后的读取角色。
- `OntologyEngineTest` 断言 1.0.2 除读取角色外与 1.0.1 相同，原文件逐字节一致。

读取角色只决定谁能读取知识空间，不批准任何来源，也不改变本体的审阅状态。业务用户读取本体仍要求 OPA 给 BUSINESS_USER 开放 `ontology.read`（`deploy/opa/policy.rego`）。

引用的变化：

- `banking/install.py --stage ontology` 依次发布 1.0.1 和 1.0.2，已发布的版本直接复用。
- 领域资产升到 1.1.3：
  - 银行公共基础包引用本体 1.0.2；
  - `banking-standard-alignment` 1.1.3 的读取角色同样增加 BUSINESS_USER。
- 旧版应用包（`banking/packages/`）仍引用 1.0.1；1.0.1 和领域资产 1.1.2 全部保留。

## 原九项 DL 兼容问题的锁定处理

原件不变。完整 RDF Dataset 保留原 881 条 schema 三元组；本次业务 DL 投影为 733 条，OWLAPI OWL 2 DL 检查与 HermiT 一致性实际通过。以下处置只说明推理视图，不批准证据权利或业务审阅状态。原始九项失败及最终发布验证记录均保留在源码外内部验收证据中。

| 原问题 | 固定处置 | 保留边界 |
| --- | --- | --- |
| 未声明 `dcterms:created` 注解 | 仅保留在元数据图 | 原本体头及原 `xsd:date` 字节保留，不进入 DL 业务公理 |
| `publicationDate` 的 `xsd:date` 范围 | 仅保留在元数据图 | 文档日期仍按原值接受完整图与 SHACL 校验 |
| `documentDate` 的 `xsd:date` 范围 | 仅保留在元数据图 | 不补日、不转造零点时间，不宣称推理器支持该业务类型 |
| `assertedObject` RDF／注解混合声明 | 仅保留在元数据图 | 声明信封对象和原始证据保持，不改造成 DL 业务属性 |
| `sourceUrl` RDF／注解混合声明 | 仅保留在元数据图 | 来源地址和证据约束保持 |
| 未声明 `prov:wasDerivedFrom` 对象属性 | 纳入显式声明补充 | 锁定声明保留；`sourceDocument` 的证据关系仍在元数据图 |
| 未声明 `prov:wasGeneratedBy` 对象属性 | 纳入显式声明补充 | 锁定声明保留；`generatedBy` 的证据关系仍在元数据图 |
| 未声明 `prov:Activity` 类 | 纳入显式声明补充 | `GenerationActivity` 的业务类关系随 DL 视图保留 |
| 未声明 `prov:Entity` 类 | 纳入显式声明补充 | `SourceDocumentVersion` 的业务类关系随 DL 视图保留 |

处置配置由发布包中的 `projection.metadataTerms`、显式类／属性声明和固定编译器执行；编译产生逐三元组投影记录。遇到不属于上述元数据白名单、且引擎不支持的业务公理时，编译失败，禁止静默删除。上述声明不是运行时远程加载 PROV 或外部本体。
