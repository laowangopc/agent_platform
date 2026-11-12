# 银行事实读取与理财贷款推荐接入

2026-11-12产品推荐改造增加固定工具链：`bank.recommend.prepare → semantic.shacl.validate → strategy.rank → recommendation.deliver`。运行资产来自`wealth-loan-recommendation-runtime@1.1.1`，来源本体绑定`wealth-loan@1.0.2`的固定摘要。实际发行与验收以本次`server/产品推荐-神经符号改造-20261112.md`为准；下文1.0.0为兼容历史，不代表新版仍使用旧原件。

新会话允许省略mode或填auto；消息可仅传自然语言。平台管理的模型提取金额整数分、天数上限、偏好等本次意图，独立校验明确数字与原文；未确认本金波动或购买阶段时返回PARTIAL/NEED_INPUT及问题，不补银行事实。GET会话会投影最近原运行的解析意图，后续消息按其revision合并；原请求编号保持幂等，未知提交不换号盲目重做。

四个工具沿用现有Skill顺序执行机制。阶段回执在平台运行绑定下加密持久化，后置工具校验前置实际结果、输入、包版本、资产摘要和事实时效；缺失回执、版本变化、SHACL失败或目标覆盖不足阻止排序。指引加载、模型调用、实际工具执行和输出校验分别留证，不能仅靠提示词自称执行了校验。

当前在售、渠道和自然人适用性使用独立销售台账；风险按明确体系映射和依据校验；政策按产品、渠道、担保、来源时效和证据选择，冲突保留未知。A94从银行收入记录读取月债务，50%仅为原教育提示。查询和checks可能生成上下文派生记录，因此先完成这些查询，再取得最终固定版本快照，核对正向核验引用的实体版本；不把不同查询revision伪称同一版本，不混用引用已变化的证据。

排序参数来自域包`strategy_config.json`并嵌入固定版本资产，独立工具返回每项原值、权重、贡献、去重与同分依据。默认沿用来源排序口径；0.5/0.3/0.2作为明确标识的示例候选，未自动成为银行现行策略。策略灰度按稳定主体分桶，当前运行锁定策略id、version和sha256；改策略须发布新域包版本。缺可比较收益或营销输入不能补分。

场景记录可以参与场景规则计算，仍保留TEST_ONLY和businessApproval=false；规则是否满足与生产认可分开。银行缺明确核验、平台漏映射、本次参数缺失、过期和真实不满足分别报告。新版不因公共目录旧日期把当前独立销售事实一律降为未知；也不因存在新接口就假定每条原子都已取得结果。

日期2026-11-12。面向平台接入人员、手机银行后端和运维。模式为Transform/Create：沿用用户银行交接、OpenAPI和已上传来源本体。本次最初契约为1.1.0；联调中线上服务升级为1.2.0，平台追加独立1.2.0工具版本，保留1.0.0和1.1.0。本文的操作需结合最终真实验收回执，不把定义导入或自测当银行生产验收。

## 实际职责和地址

银行服务根地址为`https://bank-acdata-api-angxthygbv.cn-hangzhou.fcapp.run/api/data/v1`，提供事实、版本证据及局部核验。平台管理模型、应用凭据、固定客户映射、本体适配、Skill、工具、运行与证据。手机银行BFF从自身登录会话确定客户并使用被授予该客户的独立平台身份；前端不持银行密钥，也不自行提交客户号决定授权。

平台Base URL为`https://124.221.210.78:9443/platform/api`，现有OIDC issuer为`https://124.221.210.78:9443/identity/realms/uap`，令牌audience为`uap-core`。银行应用凭据和平台访问令牌分别管理。调用平台以下接口使用现有平台Bearer身份，不把银行数据服务Bearer拿来登录平台。正式手机银行BFF身份及其精确主体绑定须由该后端接线时提供，本批实际验收使用现有获准平台身份，没有向业务前端分发管理员凭据。

银行本次仅授权P3401000002，到期2026-12-11T00:49:22.641Z（北京时间12月11日08:49:22）。服务端按平台租户与规范化内部用户标识绑定该客户；OIDC外部sub与平台内部usr标识不能混淆。改变模型参数或聊天文本不能扩权，绑定其他客户需要银行与平台各自授权。

## 银行服务端配置

用户提供的本机索引`D:/CodexRuntime/aliyun-fc-bank-data-20261112/latest-preparation.json`指向受限应用凭据。本次通过已授权服务器连接配置到平台专属目录，权限仅服务账户和root可读；不放宽平台原有私密父目录。准确云端路径及权限见最终交接JSON，不在本文、包内、日志、模型或聊天回传密钥。

Worker在明确401后刷新一次短期令牌，再重试该只读查询；持续401失败，403/到期/版本冲突不盲目刷新。银行授权上下文和修订在读取前后复核，原数据/meta、分页、Money和来源标签保留。来源中的CURRENT只是该源的状态，不能覆盖字段自身过期或TEST_ONLY性质。

## 手机银行可接的会话接口

下表路径相对于平台Base URL。所有接口仍受当前身份和固定客户绑定限制。

| 方法和路径 | 用途 |
| --- | --- |
| GET `/banking/capabilities` | 查看实际模式、客户绑定方式及轮询协议 |
| POST `/banking/sessions` | 用clientSessionId和mode建立/复用自己的会话 |
| GET `/banking/sessions/{sessionId}` | 查看意图、所需字段及当前revision |
| POST `/banking/sessions/{sessionId}/messages` | 消息、确认的结构化意图与expectedRevision；返回实际runId |
| GET `/banking/runs/{runId}` | 只续查原运行、状态、业务结论和工件引用 |
| GET `/runs/{runId}` | 原始平台运行，模型/Skill/工具与结果分开 |
| GET `/artifacts/{artifactId}/evidence` | 原始JSON证据、规则、实际HTTP记录及源版本 |

平台实际OpenAPI为`/openapi`，反向代理完整地址为`https://124.221.210.78:9443/platform/api/openapi`。自动生成的servers可能仍显示后端路径，接线采用本文实际HTTPS Base URL；交付目录提供保留原paths、规范化servers的银行接入摘录，不改变在线端点。

请求示例：

```json
{"clientSessionId":"mobile-consultation-001","mode":"loan"}
```

```json
{
  "clientRequestId":"message-001",
  "expectedRevision":1,
  "message":"咨询装修贷款，核对本次金额、期限和公开条件",
  "executionMode":"deterministic",
  "intent":{
    "amount":{"amount_minor":10000000,"currency":"CNY","scale":2},
    "term_months":36,"purpose":"decoration","guarantee":"credit",
    "channel":"mobile","stage":"consultation","decoration_house_relation":"self_owned"
  }
}
```

金额示例是10万元的联调案例，不代表当前客户已表达意愿；实际由会话/BFF确认。理财使用mode=wealth及purchase_stage、principal_requirement等明确字段。messages支持增量合并本次确认意图，未知值不得补0/false；渠道、stage、购买阶段分别传递。客户号、URL、身份、原子真值和规则覆盖字段禁止由消息指定。

纯自然语言且没有已确认的结构化输入时，BFF应根据所需字段补问/确认，再提交；本批没有把消息中的任意文本当作银行事实。executionMode=model使用平台管理的DeepSeek选择Skill，不能直接在手机银行调用模型；确认意图仍由服务端传递并留证。

## 状态、幂等和产品索引

进度协议为普通轮询原运行。CREATED/RUNNING表示执行中；PARTIAL＋NEED_DATA表示已有真实计算及证据、尚缺必要事实；COMPLETED只表示本次计算/交付完成，是否有推荐看业务state；FAILED保留明确失败。银行局部checks中的PASS/FAIL/UNKNOWN/STALE单独保存，不能与HTTP状态或整组本体结果混用。

同一会话的clientRequestId与原请求绑定。消息响应未知或网络超时时用同编号查询原结果，不换编号重发；若提交尚未确认返回SUBMISSION_UNKNOWN，不能当成成功或自动重算。已封存失败原运行保留；明确修正配置/意图后产生新请求与新运行，旧证据不覆盖。下载失败只续取原工件。

成功业务结果`product_indices`只包含精确product_id/product_share_id、类别和有序名次，最多三项且去重。cards是同一索引的传输展示封装，动作类型BANK_PRODUCT_DETAIL只要求银行BFF打开自身详情或办理入口，不使用来源官网URL作为默认办理动作。空索引＋NEED_DATA不等同“所有产品不适合”，也不伪造三张固定卡片。

## 本体、技能与证据

原`wealth-loan@1.0.0`为固定自定义JSON来源，当前仍明确保留DRAFT。Core读取真实平台来源权限、版本、摘要及规则文件摘要；受控适配器`wealth-loan-runtime@1.0.0`执行从该来源取得的D17/D27条件树与原子规则，不声称它已成为完整原生OWL或已完成业务制度审核。

可执行能力包`wealth-loan-recommendation-runtime@1.0.0`使用既有兼容行业能力包协议；Agent为`wealth-loan-recommender`，Skill为`recommend-products`，工具为`bank.recommend.evaluate`。既有Harness/LangGraph执行通路保存模型选择、Skill指引、工具执行、条件树和HTTP回执。原本体文件未改写、未导入其308条历史样例作为当前银行事实。

下载证据核对：平台/银行请求ID、原runId、当前授权修订、source_revision、事实/条款/文档版本、源数据质量与完整性、候选原子及子组合、排名/去重和原件摘要。解释只能引用当次记录；没有风险体系批准映射、正式资格、余量、日历、报价或来源当前性时保持未知。HTTP200或公开资料可读不等于当前可售、适合购买或授信。

## 1.2.0上下文事实、分页与文件正文

当前主工具包为`bank-data-read-tools@1.2.0`，79项固定读取能力；1.1.0的73项和原1.0.0均保留。新增bank_record、sale_state的列表与版本明细，`bank.facts.query`和`bank.product_document.content`。目录登记与实际执行分别记录，不宣称79项都已云端逐个验收。

推荐先按本次确认意图调用银行`/business-facts/query`准备资格、可售、余量、资金计划和报价的精确上下文记录，然后重新获取最终一致版本。银行内部可能生成派生事实，这不是购买、申请或审批；场景记录明确保留`TEST_ONLY_BANK_RECORDS`，不转化为生产事实。最终快照与每个checks的source_revision必须一致，期间发生变化则失败，不混用。

若一致快照明确返回SNAPSHOT_PAGE_REQUIRED，适配器改用固定revision分页，最多64页、每页200项；每页以及结束检查expected_revision，拒绝混合版本、重复游标和重复ID。单次推荐最多192条银行HTTP记录，达到上限明确失败，无无限分页或模型自动重做。列表保留分页完整性与来源完整性各自语义，来源缺口不能因“已读完可用页”变为完整。

银行文件正文通过固定id回读，校验X-Content-SHA256与实际字节，输出base64、sha256、bytes、contentType和documentOrigin；不把文件元数据可读说成正文已读。公共目录不误加客户过滤，客户域仍强制主体绑定；query批量接口不注入其契约未定义的字段。

## 当前验收与边界

实际验收按server最终交接及D盘证据目录列出：应用认证、授权客户、产品/份额、文档正文/版本/条款、一致快照/分页、上下文事实、局部核验及完整性均来自124.221.210.78的实际调用；模型作业另列真实DeepSeek供应商响应和运行记录。工具包79个操作有受控适配，实际读取、夹具、浏览器和业务验收分别报告。

手机银行BFF/前端部署、银行授权扩大、实时事实补全、业务购买/申请/授信/签署及银行验收由其负责人继续承接。本批不迁移或修改银行云函数，不改变其他业务服务，也不提供生产投资建议。
