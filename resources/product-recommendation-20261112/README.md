# 产品推荐受控工具链

2026-12-02 起当前业务能力包为`wealth-loan-recommendation-runtime@1.1.2`，可导入文件在`patch-1.1.2/package.json`。与 1.1.1 相比只有一处变化：条件判断的绑定从执行代码移到了包内资产 `atom-bindings.json`，判断结果完全不变（见下文"修改规则，不改执行代码"）。1.1.1 及更早的包与执行器绑定，新版执行器不再接受它们。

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
python build_rule_bindings_version.py --source-package patch-1.1.2/package.json --bindings 新绑定.json --package-version 1.1.3 --output 新域包-v1.1.3.json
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
python build_strategy_version.py --source-package patch-1.1.2/package.json --strategy-config 新策略.json --package-version 1.1.3 --output 新域包-v1.1.3.json
```

生成器检查配置并写新文件，不访问网络、不发布、不覆盖旧包；保持Skill、执行器和SHACL资产不变。通过平台原`POST /packages`导入，发布新固定版本，再按现有环境部署接口切换；生产策略仍需业务确认。包内strategy的id、version、sha256、参数、灰度比例及稳定主体分桶记录随每次执行保存。百分比0为默认策略、100为候选策略，1到99按固定分桶选择；同一主体固定落桶。

`yield_score/term_match/marketing_priority`示例缺必要数据时按配置排除，不补收益、期限或营销分。营销权重不越过硬条件；去重先于Top3，不足三项按实际数量交付。

## 已运行验证与待完成项

平台云端贷款确定性和真实DeepSeek均返回1项场景推荐；真实模型先解释意图、再执行四工具、再叙述。多轮财富对话先补问本金波动与阶段，后续保留5万元和90天上限；财富总组合仍因A31等明确事实核验缺项返回NEED_DATA，未补造Top3。

当前银行`financial_suitability_ok`实际返回FACT_MISSING，原A31没有可独立执行的计算公式。需银行侧补充核验或提供已确认公式，平台不能自行赋予PASS。部分候选另缺精确可比风险依据/期限，保留UNKNOWN。说明和工具已存在不等于每项事实都已取得。

实际Core319项、Worker715项、14个subtests通过；1项依赖指定Windows原件目录而跳过。真实Jena正例和金额/风险反例、零focus阻止、输入版本隔离、权重修改、去重、幂等、多轮及灰度分别留证。浏览器6项通过，原证据下载内容一致。完整回执见`server/产品推荐-神经符号改造-20261112.md`及D盘本任务目录，不将夹具、模型、浏览器或生产银行验收混称。

同机其他55个容器和5份业务网关配置保持；未改银行函数、产研/手机银行业务源码或服务。业务访问仍使用原客户授权P3401000002，到期2026-12-11T00:49:22.641Z。Z盘不可用，成果本地及云端保留。
