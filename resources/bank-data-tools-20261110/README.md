# 银行数据只读工具定义包 v1.0.0

2026-11-10。工具定义阶段已完成，尚未注册到平台或部署云端。面向平台接入人员和后续金融产品匹配 Skill 的构建者；维护范围限于本目录。采用 ai-docs Transform/Create 的工具契约方法：从实际接口抽取输入输出，补充平台绑定、权限、错误及验证说明。方法自检不等于独立用户验收或银行业务验收。

本包为手机银行 Agent 的本体推荐准备取数工具。工具只读取事实和核验本笔公开业务条件，不定义本体、推荐资格组合、产品排序或界面展示。未来推荐 Skill 的成功业务输出仍只包含有序产品索引；本工具输出的事实、来源和时效供平台内部推理使用。

## 文件与状态

| 文件 | 内容 |
| --- | --- |
| `tool-definitions.json` | 17个工具的稳定编号、输入输出、读取范围及错误语义 |
| `connection-templates.json` | 17份现有平台 HTTP 连接候选请求；没有凭据值 |
| `binding-template.json` | 领域包 capabilityBindings 与可选择的 toolIds；不是完整领域包或 Skill |
| `future-tools-1.1.json` | 21项文档已说明、当前活动 OpenAPI 尚未提供的资源；全部未启用 |
| `sources/openapi-bank-data-1.0.0.json` | 本次实际读取的原始 OpenAPI，按原字节固定 |
| `source-manifest.json` | 原始接口、用户指定文档和平台工具 Schema 的来源摘要 |
| `fixtures.json`、`validation.json` | 明确标记 TEST_ONLY 的用例及实际验证结果 |
| `build.py`、`verify.py` | 可复现的定义生成、Schema及真实 Worker HTTP适配器隔离验证 |
| `manifest.json` | 本包交付文件 SHA256 和字节数 |

定义编号和包版本固定为1.0.0；实际执行时还要绑定平台连接的真实修订和配置摘要。`LOCAL_DEFINED_NOT_REGISTERED` 不能解释为已安装、已授权、已取到银行实例或已运行本体。

## 工具目录

| 工具编号 | 用途 | 银行接口 |
| --- | --- | --- |
| `bank.customer.list` | 读取客户资料 | GET /customers |
| `bank.account.list` | 读取账户事实 | GET /accounts |
| `bank.product.list` | 读取产品目录 | GET /products |
| `bank.holding.list` | 读取持仓事实 | GET /holdings |
| `bank.loan.list` | 读取借款事实 | GET /loans |
| `bank.risk_assessment.list` | 读取风险测评 | GET /risk-assessments |
| `bank.label.list` | 读取客户标签 | GET /labels |
| `bank.event.list` | 读取业务事件 | GET /events |
| `bank.relationship.list` | 读取事实关系 | GET /relationships |
| `bank.transaction.list` | 读取交易事实 | GET /transactions |
| `bank.qualification.list` | 读取资格核验事实 | GET /qualifications |
| `bank.quote.list` | 读取报价事实 | GET /quotes |
| `bank.calendar.list` | 读取交易日历 | GET /calendars |
| `bank.entities.batch` | 按稳定编号批量读取 | POST /query |
| `bank.snapshot.read` | 读取跨域一致快照 | POST /snapshot |
| `bank.facts.check` | 核验本笔业务事实 | POST /checks |
| `bank.changes.list` | 读取当前授权内的变更 | GET /changes |

这些是工具定义编号，不是已注册工具清单。业务 Skill 按所需事实选择其中工具，无需每次调用全部17个；增量读取主要供同步及失效处理，不设为每次推荐的必经步骤。

公共目录仍需银行应用读取权限。客户域须有客户或机构数据集授权，字段权限由银行服务实施；工具Schema要求客户域列表明确带 customer_id，但这个参数本身不是授权证明。手机银行渠道身份如何绑定核心客户号，待本体/业务接入时由服务端确定，模型传入编号不能扩大银行或平台授权。

## 输入输出与完成语义

1. 列表每页1～200条；带 cursor 的下一页必须同时带 expected_revision。工具一次读取一页，保留原始页信息，不声称已经自动取全。
2. /query 每批1～100个不重复ID；entity_type采用本次活动版本的13类，不把1.1新类型提前塞入旧接口。
3. /snapshot 传客户与非空实体类型列表，返回源一致revision；银行单域200项限制仍有效。超过限制应检查原错误并改用同一版本分页，不能截断后声称完整。
4. /checks 返回 PASS/FAIL/UNKNOWN/STALE等源状态和事实引用；它不是本体推理、授信、受理或产品排序。
5. 金额按 Money 原样保留：amount_minor整数分、currency=CNY、scale=2；未知null与零、false分别保留。不在取数工具中将日期、标签或风险等级转为推荐结论。
6. 数据、meta、来源版本、source_as_of、expires_at、quality及data_mode保持源结构。不将CURRENT等同生产数据，不延长数据有效期。
7. 空列表只说明本次授权查询没有返回记录。当前1.0缺少新版coverage声明，不能据此认定客户没有借款、没有资格或任何日历都可用。
8. /changes是业务数据变更，不是授权事件流。权限和过期复核需要另外落实，不能用“没有新变更”证明旧结果仍可使用。

工具输入禁止任意 URL、Authorization、平台 _subject/_tenant 等额外字段。HTTP 传输通过 requestFields 仅发送契约字段，平台内部身份参数不会无意带到银行接口。接口地址与凭据固定在服务端连接配置中。

## 注册与 Skill 绑定

以下是接线说明，本次没有执行这些外部注册操作：

1. 将连接候选中的本机 `http://127.0.0.1:5215/api/data/v1` 换成执行器实际可达且受允许的地址。本机回环地址不能直接代表云端可访问用户电脑。更换后重新核对最终配置摘要。
2. 通过建设工作台“数据连接”或 Core 的 `POST /connections` 保存所需连接。默认personal范围；共享连接及只读POST操作契约需当前ADMIN权限，不能靠包中布尔声明获得权限。
3. 候选的 operationSpec 是依据用户指定接口文档作出的本地只读分类。真正生效须由当前有权限身份保存到Core；尚未保存的候选不代表平台已批准。
4. 为HTTP执行器配置实际主机允许范围；私网地址还受现有执行器的私网策略控制。不能仅修改模型输入来绕过服务器范围。本次仅在隔离测试进程设置本地夹具范围，已恢复，没有改线上配置。
5. 凭据通过平台服务端加密secrets.headers.Authorization或受限环境注入；模板使用环境名 `UAP_BANK_DATA_AUTHORIZATION`，值为完整Authorization头，仅作服务端接入引用。包内没有任何银行Bearer或应用密钥。本次没有保存用户发来的短期令牌。
6. 从实际保存结果取得 connectionRevision，填入 binding-template 的 capabilityBindings。模板中的1仅表示“新连接首次保存”的候选值，不能替代真实回读。
7. 合入已有领域包，让需要该能力的Skill在toolIds固定引用。未来本体包仍由用户提供；本次不生成猜测的概念映射、规则或推荐Skill。
8. 通过既有平台定义校验、版本发布及工具实际联调。端到端权限、短期令牌续签、实例完整性和失效验证通过后，再接手机银行Agent。

现有平台HTTP适配器能够执行这些固定GET和已登记只读POST。自动短期令牌获取、跨页取全、跨域revision统一、单客户上下文绑定和数据时效失效是进一步接入编排的职责，本包没有把它们伪装成登记后自动存在的能力。

## 错误与原件

tool-definitions中按银行400/401/403/404/409/422/429/503定义处理语义。当前通用Worker会把下游HTTP失败统一映射为CONNECTOR_FAILED，不能宣称它已自动转换成独立银行业务原因码。已验证失败不会变成空数组成功，也不会自动重试；后续银行适配层若要向上层保留详细安全原因，需要单独实现并验证。

超时或故障不使用旧缓存冒充当前事实。数据版本409时显式丢弃混合分页后再读取；401/403不盲目重试、不回退旧授权正文。推荐结果是否需要重新计算，由后续Skill/运行时根据数据及授权版本确定，不在本工具中改写旧运行。

## 来源差异与版本

2026-11-10实际活动OpenAPI返回1.0.0；BANK-DATA-SERVICE文档包含1.1.0新增资源和契约。32类实体、access-context、coverage及checks的新上下文字段只进入future清单，没有写成已上线工具。启用新版后应保存新的原始OpenAPI并生成新版本定义，不能覆盖本次固定来源。

实际来源OpenAPI的 /query 输出使用通用oneOf：只投影id的合法记录可能同时匹配多个实体分支。隔离验证已复现这一Schema歧义。本工具只加强每个实体信封的meta.entity_type判别，并保持原始响应值；未修改银行源码或实际接口。该转换及来源摘要均可查。

## 本次验证与复现

执行入口：

```powershell
D:/CodexRuntime/yitong-universal-agent-platform/venv/Scripts/python.exe -B E:/屹通/项目/通用智能体平台/resources/bank-data-tools-20261110/verify.py --output D:/CodexRuntime/yitong-universal-agent-platform/bank-data-tools-side-20261110
```

验证包括平台实际Schema检查、所有17个工具的有效/无效输入输出、空值与金额、后续页版本要求、主机/调用者范围、未登记只读POST拒绝、下游401/403/409等失败无盲目重试，以及未改动Worker对隔离HTTP服务的真实调用。fixture数据和凭据都是显式TEST_ONLY，不是银行实例或用户令牌。

公共探测仅读取实际OpenAPI并确认匿名产品读取被拒绝。没有使用提供的Bearer读取银行客户或产品数据；也没有注册连接、发布平台、绑定本体或调用模型。实际通过数量和每项证据以validation.json为准。

活动运行依赖复用现有Python/Worker环境，没有安装新依赖或修改全局环境。隔离服务在验证结束停止，临时工作区关闭并回收；正式定义留在本目录，运行证据在D盘。本次只完成本地定义，不宣称云端安装或Z盘归档。
