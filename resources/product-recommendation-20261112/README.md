# 产品推荐受控工具链

2026-12-21 起当前业务能力包为`wealth-loan-recommendation-runtime@1.1.7`，可导入文件在`patch-1.1.7/package.json`。与 1.1.6 相比只换了执行器：工具门禁回执（`tool_gates.py`）从 Worker 数据卷上的 SQLite 文件改存 Worker 状态库（Compose 交付中是 PostgreSQL），为的是 Worker 可以跨主机运行；表结构、加密、绑定摘要和错误码不变，已有的 `tool-gates.sqlite3` 在升级后第一次启动时一次性导入。条件绑定、策略配置和排序规则不变，1.1.6 保留原文件，在新 Worker 上返回 `RECOMMENDATION_EXECUTOR_CHANGED`。

同日稍早的 1.1.6：与 1.1.5 相比只换了执行器：多样性约束所用的发行机构改为按银行数据契约读取（先取登记产品 `registered_product.issuer_id`，没有再取产品的 `issuer`），最终快照随之多读 `registered_product`；条件绑定、策略配置和排序规则不变，1.1.5 保留原文件。

同日稍早的 1.1.5：与 1.1.4 相比只换了执行器：策略授权的签名从 HMAC 改为 Ed25519，Worker 只用公钥验签，并支持密钥轮换后的过渡期（旧公钥列在 `UAP_STRATEGY_RETIRED_VERIFY_KEYS` 时仍被信任）；新增固定 `ed25519.py`（标准库实现），并重新固定 `strategy_grants.py`；条件绑定、策略配置和排序规则不变。1.1.4 与旧执行器绑定，在新 Worker 上返回 `RECOMMENDATION_EXECUTOR_CHANGED`，保留原文件不改。

2026-12-02 第 4 期第 3 块：当时业务能力包为`wealth-loan-recommendation-runtime@1.1.4`，可导入文件在`patch-1.1.4/package.json`。与 1.1.3 相比：排序只使用 Core 策略注册表中经独立复核人审批、签名并已启用的策略版本，没有就拒绝排序（见下文"策略注册表"）；策略配置 2.0.0 和排序规则本身不变。1.1.3 及更早的包与执行器绑定，新版执行器不再接受它们。

2026-12-02 第 4 期第 2 块：当时业务能力包为`wealth-loan-recommendation-runtime@1.1.3`，可导入文件在`patch-1.1.3/package.json`。与 1.1.2 相比：策略配置升到 2.0.0（去掉营销分、增加可选的多样性约束），排序结果补齐全部候选及原因码（见下文"策略 2.0.0"）；两个基线策略的排序结果不变。1.1.2 及更早的包与执行器绑定，新版执行器不再接受它们。

2026-12-02 第 4 期第 1 块：当时业务能力包为`wealth-loan-recommendation-runtime@1.1.2`，可导入文件在`patch-1.1.2/package.json`。与 1.1.1 相比只有一处变化：条件判断的绑定从执行代码移到了包内资产 `atom-bindings.json`，判断结果完全不变（见下文"修改规则，不改执行代码"）。1.1.1 及更早的包与执行器绑定，新版执行器不再接受它们。

2026-11-12 记录：当前业务能力包为`wealth-loan-recommendation-runtime@1.1.1`；最终可导入文件在`patch-1.1.1/package.json`。初始1.1.0已发布后发现报告模板嵌套循环被门禁拒绝，原包与原失败运行保留；1.1.1仅修改为平铺展示模板，规则、工具代码和策略未变。

## 资产与职责

- 本体来源：`wealth-loan@1.0.2`，固定digest`4f4486e58569a00050f62eae5d7fb05743e347a254ead4ce148795128a0ea5f7`。原本体仍DRAFT，自定义JSON的受控适配与原生OWL发布分别标识。
- 执行模型：`model.json`，40棵条件树、132个原子来源定义。原包的静态银行实例不作为本次实时事实。
- Skill：`skills/product-recommendation/`，用用户指定`E:/屹通/tools/skill-creator`的普通创建流程生成，平台实际Skill id为`recommend-products`。它是任务工具链，不套用尚未适配的辅助本体报告模板或其/api/ontadmin/rules接口。
- 强制校验资产：`bank-product-admission@1.0.0`，`shapes.ttl`。实际Jena SHACL检查门槛金额、同体系风险数值、在售/渠道/自然人和固定规则结果，保存实际focus覆盖；零对象不当通过。
- 独立策略：`wealth-loan-ranking@1.0.0`，`strategy_config.json`。默认沿用来源口径；候选示例有独立版本、来源标识与灰度分桶，不把示例当银行营销政策。
- 工具顺序：`bank.recommend.prepare → semantic.shacl.validate → strategy.rank → recommendation.deliver`。复用平台原Skill顺序执行，不另建调度器。前置实际回执、输入/身份/运行/版本/摘要和当前事实时效由服务端检查。

模型解析意图并参与结果解释；确定性工具负责取数、候选图谱、本体/条件树、SHACL、评分和去重。服务端不让模型选择跳过校验或改写银行事实。原子并非全部用SHACL重新实现；本体业务组合与SHACL硬门禁分别存证。

候选图谱通过已有语义服务的snapshot/query机制保存运行绑定投影，再用Jena SPARQL查询类型范围；这不是将原61类全部JSON转换为完整原生OWL的声明。银行查询可能生成上下文记录，先完成query/checks再取得最终分页快照，并核对正向核验的精确实体版本。不混用已变的引用，也不声称前序每个查询revision相同。

## 修改规则，不改执行代码（2026-12-02）

每个条件（原子）怎样判断，由 `atom-bindings.json` 决定，执行代码中不再出现任何条件编号或组合编号。具体分工如下：
- `atoms`：每个条件选用一种通用的判断方式（例如"意图字段在允许值内""金额不超过上限字段""事实字段等于某值"），并给出字段名、允许值、阈值、原因码等参数。判断方式只能从执行器中固定的一组里选；超出这组的写法在加载时就会被拒绝，引用模型里不存在的条件也会被拒绝。
- `runtimeOverrides`：当前推荐链路中，有 4 个条件按银行实时数据另行判断，这里写明它们各自的判断方式。
- `decisionRoots`：财富推荐和贷款推荐分别从哪个组合开始判断。
- `gateFlags`：门禁标志分别取自哪个条件。
- `rankingMetrics`、`legacyRankingBonuses`：排序指标和旧工具加分分别取自哪个条件。

修改规则的步骤：
1. 编辑绑定资产，提高它的版本号。
2. 运行以下命令，生成新的包版本：

```
python build_rule_bindings_version.py --source-package patch-1.1.7/package.json --bindings 新绑定.json --package-version 1.1.8 --output 新域包-v1.1.8.json
```

生成器会做这些检查：
- 用执行器自带的校验函数检查绑定资产；
- 核对 `model.json` 是否就是包里固定的那个模型；
- 用摘要固定绑定资产；
- 重新固定执行器文件的摘要。从 1.1.2 起，固定范围包括 `bank_recommendation.py`。

生成器不访问网络、不发布，也不覆盖已有文件。生成后的包按平台原有流程导入、发布、部署。

`platform/worker/tests/test_recommendation_bindings_equivalence.py` 把迁移前的执行器原样保存为基准，在 400 组合成数据上逐个比较 132 个条件和两个推荐入口在新旧实现下的判断，要求完全一致。

## 配置策略，不改执行代码

编辑一份新策略配置，增加配置版本及相关profile版本，然后运行：

```powershell
python build_strategy_version.py --source-package patch-1.1.7/package.json --strategy-config 新策略.json --package-version 1.1.8 --output 新域包-v1.1.8.json
```

生成器检查配置并写新文件，不访问网络、不发布、不覆盖旧包；保持Skill、执行器和SHACL资产不变。通过平台原`POST /packages`导入，发布新固定版本，再按现有环境部署接口切换；生产策略仍需业务确认。包内strategy的id、version、sha256、参数、灰度比例及稳定主体分桶记录随每次执行保存。百分比0为默认策略、100为候选策略，1到99按固定分桶选择；同一主体固定落桶。

`yield_score/term_match`示例缺必要数据时按配置排除，不补收益或期限。去重先于Top3，不足三项按实际数量交付。

### 策略 2.0.0（推荐包 1.1.3，第 4 期第 2 块）

- **不计营销分。** 排序维度只接受客户效用指标：`document_available`、`risk_headroom`、`purpose_match`、`credit_path`、`yield_score`、`term_match`。配置中出现 `marketing_priority` 时，执行器拒绝整份策略（`STRATEGY_INVALID`）。旧版策略配置 1.0.0 的 TEST_ONLY 示例曾以 0.2 权重计入营销分，灰度比例为 0，从未生效；它只保留在已发布的旧包里。
- **排序结果覆盖全部候选。**
  - `product_indices`：前 K 名，含义不变；
  - `ranked`：所有进入排名的合格候选；
  - `notRanked`：合格但没有进入排名的候选，附原因码 `RANKING_METRIC_MISSING`、`DEDUPE_ID_MISSING`、`DUPLICATE`（附 `duplicateOf`）、`DIVERSITY_LIMIT`、`DIVERSITY_KEY_MISSING`（附 `constraintKey`）；
  - `rejected`：规则判定为否的候选，附原因 `RULE_NOT_SATISFIED`、`REQUEST_CONSTRAINT_NOT_MET`，以及导致判否的条件编号和原因码；
  - `unknown`：规则未知的候选，附原因 `RULE_UNKNOWN`，以及决定结果的未知条件编号和原因码；
  - 这几项只写产品编号、条件编号和原因码，不写客户事实值。`excluded` 保持原含义。
- **多样性约束（可选）。** `diversityConstraints` 最多 2 条，每条 `{"key": "issuer_id" | "product_family", "maxPerKey": 1～3, "missing": "exclude" | "ignore"}`。按得分顺序选取，某个取值已达上限的候选不进入排名。缺少该字段时，`exclude` 表示不进入排名，`ignore` 表示不受这条约束限制。取值来源（2026-12-21 起，推荐包 1.1.6）：
  - `issuer_id` 先取与产品 `registration_id` 相同、仍然有效的登记产品记录（`registered_product.issuer_id`）；多条登记记录给出不同发行机构时视为未知，不做猜测；没有登记记录时取产品的 `issuer`。排序候选中的 `issuerSource` 记下实际来源。
  - `product_family` 银行数据契约中还没有，需要银行扩展契约；Worker 已按同名字段透传，银行补上即可生效。
  - 仓库留存的银行数据样本中，登记产品的 `issuer_id` 和产品的 `issuer` 都为空，所以两个基线策略仍未配置这项约束；只有 TEST_ONLY 示例 `wealth-candidate` 2.0.0 配了一条。银行补齐数据后，如需启用，请登记新的策略版本并经复核、启用（交付手册 §8.6）。
- 1.1.3 由 `build_strategy_version.py` 从 1.1.2 生成。生成器用已安装的执行器校验策略，并同时重新固定执行器文件的摘要。

### 策略注册表（推荐包 1.1.4，第 4 期第 3 块）

- 包里的策略配置只是注册来源。运行时，Core 从策略注册表取当前启用的版本，作为签名授权放进运行上下文；Worker 先核对签名、租户、策略 id、配置摘要和生效期，再用授权里的配置排序。没有授权或任何一项不符，排序拒绝执行。
- 一个策略版本要经过"注册 → 提交 → 另一位复核人审批（审批时签名）→ 启用"才会生效。回滚就是启用当前版本 `rollbackTo` 所指的已审批版本；启用记录只追加。操作步骤见交付手册 §8.6。
- 所以从此以后，**改策略不必发新包**：注册一个新的策略版本，审批、启用即可。只有执行器代码或条件绑定变化时才需要新包。
- 1.1.4 由 `build_rule_bindings_version.py` 从 1.1.3 生成（条件绑定不变，只重新固定执行器文件），新增固定 `strategy_grants.py`。1.1.5（2026-12-21）同样由它从 1.1.4 生成，执行器文件新增 `ed25519.py`。1.1.6、1.1.7（2026-12-21）同样由它依次生成，条件绑定不变，只重新固定执行器文件。`build_strategy_version.py` 改用执行器的 `validate_config`，与注册表注册时用的是同一个校验。

## 已运行验证与待完成项

平台云端贷款确定性和真实DeepSeek均返回1项场景推荐；真实模型先解释意图、再执行四工具、再叙述。多轮财富对话先补问本金波动与阶段，后续保留5万元和90天上限；财富总组合仍因A31等明确事实核验缺项返回NEED_DATA，未补造Top3。

当前银行`financial_suitability_ok`实际返回FACT_MISSING，原A31没有可独立执行的计算公式。需银行侧补充核验或提供已确认公式，平台不能自行赋予PASS。部分候选另缺精确可比风险依据/期限，保留UNKNOWN。说明和工具已存在不等于每项事实都已取得。

实际Core319项、Worker715项、14个subtests通过；1项依赖指定Windows原件目录而跳过。真实Jena正例和金额/风险反例、零focus阻止、输入版本隔离、权重修改、去重、幂等、多轮及灰度分别留证。浏览器6项通过，原证据下载内容一致。完整回执见`server/产品推荐-神经符号改造-20261112.md`及D盘本任务目录，不将夹具、模型、浏览器或生产银行验收混称。

同机其他55个容器和5份业务网关配置保持；未改银行函数、产研/手机银行业务源码或服务。业务访问仍使用原客户授权P3401000002，到期2026-12-11T00:49:22.641Z。Z盘不可用，成果本地及云端保留。
