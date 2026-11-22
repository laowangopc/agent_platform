# 全部银行客户读取：平台已扩展，银行云端授权待同步

日期：2026-11-12（北京时间）。用户最新要求为“能查银行数据服务里的所有客户”，优先于此前单客户联调边界。此前限制来自两层：平台默认客户映射和银行源服务的应用数据集授权；不是本体或模型只能处理一个客户。

## 当前完成状态

| 范围 | 当前实际状态 |
| --- | --- |
| 平台人员查询范围 | 已上线，当前数据快照22位客户全部在查询范围内，不再限P3401000002 |
| 问题中的客户选择 | 支持任一范围内客户；首次必须明确ID，后续固定当前客户，换客户另开会话 |
| 银行源当前云端授权 | 从平台服务器实际回读仍只有P3401000002，其他21位尚未放行 |
| 银行授权更新包 | 已生成并校验，仅新增其余21位的只读数据集授权；服务源码、业务数据、密钥、字段范围、原截止日不变 |
| 银行全部客户本地真实接口 | 22位逐条读取、两客户快照隔离、匿名/写入/来源管理拒绝等31次请求通过；这不是云端发布 |
| 平台未获银行授权的客户 | 明确返回BANK_SOURCE_AUTHORIZATION_PENDING，不自动改用P3401000002，不调用模型/取数/推荐 |
| 云端全部客户端到端 | 未完成，等待银行云函数覆盖上传授权包后继续 |

“22位”是本次实际发布快照的有效客户目录，不沿用交接文档的“20位”：20个P340100编号客户，加2个`cust_`编号客户。当前按完整目录准备授权；后续银行新增客户需要同步目录/授权版本，不声称无限或未来客户自动可读。

## 现在需要的银行发布动作

上传文件：[yitong-bank-data-1.2.1-all-customers-20261112.zip](E:/屹通/项目/通用智能体平台/resources/bank-all-customers-20261112/yitong-bank-data-1.2.1-all-customers-20261112.zip)

- 原阿里云函数：`bank-acceptance-data-api`，区域`cn-hangzhou`，原函数覆盖上传代码包。
- 服务根：`https://bank-acdata-api-angxthygbv.cn-hangzhou.fcapp.run`。
- 沿用原Node24层、`/bin/sh bootstrap`、9000端口、单实例及原环境；无需新建服务、开放端口或发送新密钥。
- 文件SHA256：`85c79f232e45b8254081d733449a2666b0e4fc96a4634833522cdfab71c42ed8`，27495568 bytes。
- 原1.2.1回退包保留，SHA256为`dc72c9f4ae5ba0e6fd0522bbd62845b4cbad75bd2008c092fd4783c87735682b`。

当前机器没有阿里云CLI管理配置、可用的已连接控制台浏览器或用户提供的管理凭据。银行只读服务不暴露授权管理接口，消费方密钥不能给自身扩权。用户已明确授权扩展读取范围，因此已完成可审阅的原函数覆盖包；实际云端发布仍需要现有控制台上传，或提供现有阿里云管理凭据的受限文件路径。不要把明文管理密钥发到聊天。

本包只是当前发布快照的授权更新，沿用函数“发布快照、冷启动复制”的现有机制；覆盖发布会使实例内旧短期令牌及临时上下文记录失效，读取方按原401刷新机制处理。历史平台运行证据不删除，不能把重启后的新源版本拼成旧运行继续执行。

## 授权包实际变化

原ZIP已逐项核验。新包只替换`./data/bank.sqlite`，其中只改变`data_dataset_assignments`表：保留原P3401000002授权，新增其余21位。118张其他SQL表内容摘要不变，包括业务记录、客户端密钥摘要、既有个人授权与其他客户端。

所有新增授权继承原应用12项读取权限、原字段范围和截止`2026-12-11T00:49:22.641Z`（北京时间2026-12-11 08:49:22.641），记录本次用户授权依据。没有交易、审批、源管理、写入或明文新密钥。源服务与OpenAPI仍为1.2.1，业务模型没有改动。

本地HTTP验证使用包内数据库的独立副本、原Headless只读服务和原应用密钥。实际认证、access-context、全量客户列表及逐客户读取全部成功；P3401000001/P3401000004的客户、账户、测评快照未串客户。不存在对象404、匿名401、业务写入403、来源管理403。首轮把不存在对象错误预期成403的验收脚本失败保留，按源码真实404契约修正后通过；没有修改业务服务来适应错误测试。

## 平台侧实现与上线

平台查询范围使用独立的`PLATFORM_BANK_CUSTOMER_QUERY`应用上下文，将操作人权限和本次客户分开；`userCustomers`将本次22个客户编号映射到相同银行客户编号，不为每个客户创建平台登录账户。保留已有移动银行应用授权，本次不修改其Token、手机银行源码、客户登录或独立接入契约。

银行会话创建时多客户范围不预选客户；问题选中客户后封存在该会话和运行上下文。缺ID、范围外ID、多个客户或会话中换客户分别拒绝/补问。Worker沿用服务器签定业务身份的取数通道，并继续由银行`/access-context`执行最终客户、字段和有效期检查。

为避免源权限尚未发布时浪费模型费用，平台另存实际云端核验过的`sourceConfirmedCustomerIds`。当前配置明确区分22个用户已准许查询的客户与1个银行已实际放行的客户；其他客户在推荐运行创建前返回409 / `BANK_SOURCE_AUTHORIZATION_PENDING`。银行更新后回读真实scope，再将实际放行客户标记为可执行，不绕权限。

本次完整Core发行：`/opt/yitong-uap/full/releases/20261112T085626056559Z-bank-all-customers-v1`。

实际Core JAR SHA256：`9a1651fb3b569782b2f8f300654de866b8891391567d94a6f77d14f9bcba9c27`。实际加载override为`zzzzzzzzzzzzzzzzzzzzzzzzz-bank-all-customers-main-final.conf`，已读取正在运行进程的JAR核验，未把写了较低优先级override算成上线。

本批只编辑自己认领的BankingService、BankQuestionIdentity、BankCustomerScope及相关测试；可信业务身份依赖来自独立external-bank-user-context已构建并验证的固定文件，逐项摘要核对后只读复用，未覆盖其工作树文件或接管其文件所有权。其原始Token/BFF边界仍由该应用配置决定，本批只扩展当前平台操作人查询范围，不把所有BFF凭据同时扩权。

## 当前实际验证

| 检查 | 结果 |
| --- | --- |
| Core真实强制重编译与回归 | 357项通过，0失败；新客户范围7项。实际83份主源码、34份测试源码重新编译，JAR含源授权待同步门禁 |
| Worker完整回归 | 728通过、1跳过、14 subtests通过；跳过为既定Windows实物根目录不可用，未宣称执行 |
| 当前云端平台范围 | capabilities返回22个authorizedCustomers、1个bankServiceConfirmedCustomers、sourceAuthorizationPending=true |
| 不同客户门禁 | P3401000001、P3401000004、cust_27183384b96277b0c23d4d19均已由平台允许，但真实银行源授权待同步；无运行、无模型调用、无客户数据读取 |
| 当前仍已放行客户回归 | 原运行b4b2e915-b41a-4eec-9c82-4c36e9adab34，COMPLETED / RECOMMENDED，4工具、3项推荐；确定性执行，无新模型调用，业务身份客户仍P3401000002 |
| 真实业务端 | 输入P3401000004明确展示银行源授权待同步，没有替换成原测试客户，无浏览器运行错误 |
| 操作手册 | 1.9，同源在线/离线/PDF/44张保留截图，说明平台范围与银行授权区别 |

第一次增量编译报告6个新用例而源码有7个，已判定陈旧编译产物，未接受该通过数；随后离线clean插件缺失也保留失败，使用源文件更新时间触发真实主/测试重新编译后357项通过。实际jar门禁字符串与运行capabilities再核验。没有跳过或弱化失败测试。

## 上传后的续验入口

在项目根目录使用已有部署解释器执行：

```powershell
D:/CodexRuntime/yitong-universal-agent-platform/deployment-tools/venv/Scripts/python.exe tools/bank_all_customers_delivery.py verify_source_all
D:/CodexRuntime/yitong-universal-agent-platform/deployment-tools/venv/Scripts/python.exe tools/bank_all_customers_delivery.py refresh_scope
```

第一步从平台服务器实际回读银行应用授权、全量客户列表及22个客户的逐条读取，只有真实完全一致才报告`PASS_PLATFORM_SERVER_ALL_BANK_CUSTOMERS_READ`。第二步只根据真实银行scope更新平台可执行客户，不修改银行授权；仍是1位时继续报告`WAITING_BANK_AUTHORIZATION_UPLOAD`。

然后以P3401000001、P3401000004及一个cust_客户各自新会话，从问题指定ID，核验客户事实、规则结果和源证据，再做至少两位客户的实际模型推荐/贷款链路及交叉会话隔离验证。当前这些云端全客户执行尚未发生，不能由本地22位读取成功替代。

目前查询范围对应本次数据快照；若银行新增客户，由平台按新的授权目录同步受控scope，不假定新客户永久自动获得授权。不同客户事实不足、风险冲突或已过期继续保留UNKNOWN/FAIL/STALE，不因扩展查询范围变成可推荐。

## 保存及回退

平台profile的更新只增加当前操作人查询应用，不改原`subjectCustomers`、银行密钥、模型、本体或其他外部应用；实际merge备份在`/opt/yitong-uap/full/shared/private/bank-all-customers-before-20261112/profile-before.json`。回退需读取当时最新profile，定向撤回本任务新增操作人块，保留其他任务更改；移除本任务两份core override并只重启自身Core，不回灌数据库、不删除新证据。银行包未部署，故尚无银行云端回退操作。

交付包和证据本地保留于本项目`resources/bank-all-customers-20261112`和`server/交付/全部银行客户读取接入-20261112`；活动运行证据在`D:/CodexRuntime/yitong-universal-agent-platform/bank-all-customers-20261112`。源授权云端发布和多客户真实模型验收是未完成项，Z盘不可用则长期归档为`PENDING_Z_UNAVAILABLE`。
