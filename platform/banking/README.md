# 银行业务应用 1.0 开发资产

这里是六个独立银行应用的合成试点资产。它们通过领域包、本体引用、数据映射、共享 Skill、版本化模板和持久工作流使用通用平台；银行规则与制度由领域包配置；当前客户变更参考适配仍采用 `customerId` 等固定外部命令字段，适配其他对象需扩展对应契约。实际测试结果保存在源码外的本版集中验证证据中，**不能用生成资产、静态检查或历史测试结果宣称可以正式生产发布**。用例定义中的 NOT_RUN 是不可变输入标记，运行结果另存，不覆盖定义来制造通过。

| 应用 | 范围 |
|---|---|
| `bank-knowledge` | 执行银行本体的固定 CQ，区分已审、候选和知识缺口 |
| `bank-corporate-account` | 根据主体、材料种类及有效期核验开户资料，生成补件/复核工单；不开户 |
| `bank-credit-materials` | 核验企业、人员、财务勾稽、期间、担保主体和权属材料 |
| `bank-credit-exposure` | 按来源额度、用信及担保金额计算敞口；混币种、时点不一致、重复来源或主体缺失时金额结论为未知 |
| `bank-wealth-suitability` | 比较实际客户/产品风险、投资者属性、测评有效期、期限及披露版本；不交易 |
| `bank-sme-presign` | 正文及要素、专业审查、整改、签前决定和归档；不签署、用印或放款 |

## 来源与规则

`ontology/reference-1.0.0/` 是从用户本体原件生成的可核验导入包；E 盘原件只读。六应用的 `ontologyReferences` 指向同一本体发布版本，安装器取得服务端实际发布摘要后替换生成文件里的零摘要占位。不要直接导入带零摘要的应用 JSON。

`packages/` 中的金额、角色矩阵和规则均为 `SYNTHETIC_BANKING_ACCEPTANCE_NOT_BANK_POLICY`，不代表中国银行或其他银行正式制度。本体中研究候选不会因应用导入而变成已审事实。缺少事实保留 `unknown`。

### 公开参考数据与合成业务数据

Mock 服务使用一套统一的银行业务快照，所有资源通过同一个 `/v1/{kind}` 接口读取，不拆分环境、不拆分后台。业务界面只显示两个简单类别：

| `dataClass` | 包含内容 | 用途与边界 |
|---|---|---|
| `public_reference` | 中国银行公开产品/披露、公开企业名称与股票代码、公开利率页面 | 只用于知识、来源和企业公开画像；不能证明客户关系、账户、授信、KYC 或内部制度 |
| `synthetic_business` | 客户、个人角色、客户关系、账户、交易、授信、担保物、材料、KYC 审查、风险测评和业务事件 | 用于还原真实业务形态、验证本体关系、规则、Agent、流程和报告；所有客户级值均为合成，不代表真实银行记录 |

`dataOrigin` 仍保留在记录和 `provenance` 中，用于证据追溯：`public_source` 表示直接公开参考，`public_derived_synthetic` 表示从公开画像派生的业务样本，`synthetic_fixture` 表示纯合成样例。派生样本在业务层统一归入 `synthetic_business`，不另建数据集或发布流程。

当前快照包含约 100 个客户（27 个企业、73 个个人），以及 123 个账户、50 笔授信、241 笔交易、111 条关系、44 个担保物、356 份材料、96 条 KYC 审查和 159 条业务事件。客户、账户、授信、交易、关系、担保物和事件使用稳定的 `synthetic-*` 标识互相引用，覆盖 ACTIVE、REVIEW_REQUIRED、INCOMPLETE、PENDING_REVIEW、WATCHLIST、币种差异和待补材料场景。

来源清单和字段映射见 `public-data/sources.json`。服务端的 `GET /v1/source-catalog` 可查看本次回放的公开来源、获取时间、业务时点、许可状态和校验状态。`sourceMode` 仍为 `mock`，顶层 `source.dataOrigin` 为 `mixed_fixture`；报告和证据应继续读取行级 `provenance`，不要把 `mock` 当成公开来源或正式银行来源。

目前没有、也不能从公开渠道取得中国银行真实个人身份、账户余额、交易流水、真实授信、担保材料、客户测评或合同数据。新增的客户级数据采用带关系和事件链的合成业务快照，尽量保持银行业务字段、状态、时点和勾稽关系。公开来源链接受本机网络代理限制尚未现场重下载，当前 `sourceDigestKind=source_descriptor_not_raw_file` 只表示来源描述摘要，不是原始文件 SHA256。发行前必须下载原件、核对字段、保存原文件 SHA256 并复核许可证；未完成前，相关记录的 `licenseStatus` 为 `review_required`，财务/授信记录标记为 `PUBLIC_DERIVED_SYNTHETIC_NOT_BANK_EVIDENCE`。

共享 Skill 定义保存在 `skills.json`，各应用逐字嵌入当前发布协议所需定义：客户来源查询、读取 Core 已计算的规则结论、读取规则问题清单、材料来源查询。知识助手另绑定 `ontology.query`，公开 `queryId` 仅允许已发布的 CQ01—CQ18，保持查询返回的候选／缺口／已审状态。每个 Skill 都有实际只读工具；报告由平台结构化结果和 HTML 模板生成。Agent 不持有客户写凭据。

开户与信贷材料通过 `documents-sync` 进入 EvidenceItem；财富通过客户和产品映射计算；授信敞口从 ExposureItem 汇总。日期保留 ISO 日期字符串，由业务规则比较，不伪造时区或时分秒。规则向量不等于这条真实映射链已经验收。

## Mock 接口

从源码根目录运行：

```powershell
python -m uvicorn banking.mock.app:app --host 127.0.0.1 --port 8094
```

必须由部署环境提供 `BANKING_MOCK_TOKEN`。`BANKING_MOCK_DATA` 指向活动 SQLite 文件；默认位于 D 盘运行目录。Worker 管理员地址白名单与连接 `allowedHosts` 都必须包含实际 Mock 主机。连接认证由服务端 SecretVault 加密保管。

- `GET /health`：只显示健康、Mock 标记和认证是否配置。
- `GET /v1/customers|accounts|facilities|products|rates|documents|transactions|relationships|collaterals|kyc_reviews|business_events`：统一回放公开参考和合成业务数据，支持 `id` 和 `customerId` 过滤；每行带 `dataClass`、`dataOrigin` 和 `provenance`。
- `POST /v1/customer-updates`：仅联系方式、身份资料、代表人、控制人和受益所有人；必须携带幂等键、预期源版本、变更请求和模板/审批摘要。
- `GET /v1/effects?idempotencyKey=...`：只读效果查询，无回执时 `definitive=false`，不据此重发写操作。

更新采用 SQLite `BEGIN IMMEDIATE`，原子比较源版本、更新和保存回执。同键同参返回原回执，同键异参及版本冲突拒绝。所有业务响应都显式标记 `mock`。故障通过 `X-Mock-Scenario` 配置：`missing_data`、`invalid_schema`、`auth_denied`、`timeout_before_commit`、`timeout_after_commit`、`fail_before_commit`、`receipt_missing`、`version_conflict`。`missing_data` 声明不完整，不能驱动 replace 删除完整旧数据；提交前超时不写，提交后超时需对账。

## 导入与发布

使用真实授权身份在环境变量配置 `UAP_ACCESS_TOKEN`，另有实际独立审阅者时配置 `UAP_REVIEWER_ACCESS_TOKEN`，禁止自行生成假审阅者。命令和结果不打印凭据。

```powershell
python banking/install.py --stage ontology --core-url http://127.0.0.1:8080
python banking/install.py --stage apps --core-url http://127.0.0.1:8080 --mock-url http://banking-mock:8094
```

第一步校验本体并提交审阅；没有第二身份时保留 REVIEW。第二步只有本体实际 RELEASED 后才允许引用，导入连接、应用和模板草稿。开发完成后的集中验证阶段可给第二条命令添加 `--publish --environment banking-mock`，由平台执行真实校验门槛、同步、发布与部署。已有不可变定义不同则停止并要求新版本，不静默覆盖或改变连接目标。

切正式源采用新的连接/映射修订和应用发布版本，保持相同工具输入输出协议；历史任务继续固定原 Mock 版本。正式写连接要求独立 `live` 运行环境、完全可信的 live 快照、经异人核验的正式模板批准证据、有效材料，以及源系统原子版本检查、幂等和效果查询能力。不是修改一个 URL 就把合成数据或规则变成正式数据。

## 客户变更与签前控制

`/api/change-templates`、`/api/change-evidence` 和 `/api/change-requests` 提供模板发布、材料核验、请求、逐阶段异人复核、执行及只读对账。写命令固定模板、应用版本、源对象和源版本、快照与审批摘要；Agent/工作流不能绕过专门变更请求接口直接调用受控工具。超时效果未知进入待对账，禁止盲目重放。补件工单回执明确 `externalBusinessEffect=false`。

联系方式、身份证明、代表人、控制人及受益所有人字段标记为敏感。变更原文、执行命令、材料记录和复核意见使用带租户/记录 AAD 的 AES-GCM 加密。普通审计只保留阶段、决定及摘要；无授权读角色返回脱敏占位。密钥、数据库卷、备份及恢复权限仍由部署治理，不能遗失密钥。

材料核验登记保存当前源对象类型、版本和完整内容摘要；提交、复核和执行前重新核验当前未删除源行。材料变化，即使仍携带旧 `digest`，也须重新构建快照和登记核验。原文档重新核对应用、读取权限、原文摘要和登记元数据；登记记录本身不能替代当前材料有效性。

签前工作流的三个 human 节点都要求结构化意见和证据，签前终审者必须区别于前序审阅者。逐项整改检查把 findings、resolutions 和终审决定合并；阻断问题未解决不能进入“具备进入签署流程条件”的归档分支。批准绑定不可变快照、前序输出和对象版本；正文/材料修改须新快照与新流程。Agent 只做辅助，模型完成不表示专业审查完成。

签前起草节点使用专门 `bank-sme-presign-drafter` Agent 和 `draft-synthetic-sme-contract` Skill，通过 `document.draft` 调用本发布包 `draftTemplates` 中的版本化合成模板。启动流程的持久 `inputs.draftObjectId` 选择固定快照中的 ContractDraft；金额、期限、利率、主体和条款从服务端绑定，模型参数不能替代。生成的正文、HTML、模板／输入／快照摘要及 `draftDigest` 进入任务永久产物，并绑定人工复核。必填缺项显示“待补”，不能进入具备签前条件的分支；`complete=true` 也始终 `signable=false`。业务主分析 Agent 的四个共享 Skill 不包含起草工具。模板与样例条款仍为 synthetic，不构成正式银行合同。

## 集中验证资产

- `rule_vectors.json` / 包内 `tests`：每包 21 个不同规则输入向量，共 126。只验标量规则，不当业务链证据。
- `business_cases.json`：154 个实际对象/材料/产品/敞口快照场景，每包不少于 20；通过 CAS 明确重置类型并新建快照，运行状态另存。
- `model-evaluation.json`：同一 154 场景供两套独立模型路线集中评测；只允许隔离 Mock 环境和显式 fixture 变更参数。两个模型均未合格前不标通过。
- `tests/test_mock_contract.py`：认证、幂等、并发 CAS、持久恢复、故障和效果查询测试。
- `CustomerChangeControlTest`：真实 H2 持久化的异人审批、证据撤回、对象偷换、加密脱敏、工单边界及旁路测试；外部引擎由测试替身代替。
- `local/verify_banking.py`：集中验证154个实际 HTTP 场景；工具支持按应用分组1至4路并发，同应用内顺序替换对象，证据由单线程写入。本次验收配置采用2路，不构成4路容量通过证明；队列修复前的限流记录也不代表当前4路仍失败。知识场景实际执行指定CQ并核对返回状态。
- `local/verify_banking_workflow.py`：实际Temporal签前起草／复核、阻断问题、正文变化、缺模板字段专项；`--exercise-restart` 在人工待办期间实际重启HTTP和Temporal Worker并继续。该夹具使用本地headless Temporal及合成RSA身份，不替代生产Temporal、Keycloak或正式客户验收。
- `audit_assets.py`：只做 Schema、来源标记、共享定义、不同向量、映射及摘要静态检查。RDF 语法仅在 rdflib 可用时检查；完整 Jena/HermiT 和 FEEL 要等集中验证。

生成顺序为 `python banking/generate_packages.py`，然后 `python -m banking.generate_business_cases`，再由 `python scripts/build_domain_assets.py` 生成领域资产。包内本体和形状由语义引擎的唯一生成器产生（`scripts/model_generate.py` 调用已构建的引擎 jar，需先 `mvn -B -ntp -f semantic/pom.xml package -DskipTests`，或用 `UAP_SEMANTIC_JAR` 指定），手写部分只有与银行参考本体的对齐（`subClassOf core:Entity`）；CI 会重新生成并要求与提交的字节一致。`manifest.json` 保留各资产 SHA256、来源和未运行边界。没有实测结果时不把生成数、静态 PASS 或编译通过替代业务验收。

验收工具对输入用例集执行单次读取，并按原字节归档及校验SHA256；不会因重排JSON、换行或BOM变更输入身份。历史重新序列化副本及失败发行校验保留，原154条结果未改写；修复后的六应用专项另行记录。
