# 领域装配与 SOP 增强版

本轮应用资产版本为 `1.1.0`，定位为可验证的增强候选。核心服务的构建坐标暂沿用现有 `1.0.0`，实际源码及产物通过 SHA256 区分。完成集中测试前，不将新增代码视为已验收。

行业公共包声明服务域、原子操作、语义与共享技能；企业配置只填写公开参数、连接槽和替换槽；应用包选择入口与业务资产。装配器解析全部依赖并封存执行定义，Worker 不递归读取可变包。候选只能在建设端评测，不能进入业务目录；评测须同时断言实际 Skill 输出及执行证据，发布不改变已评测内容。部署是独立的 CAS 操作。

## 安装与业务验证

`scripts/install_domain_assets.py` 从服务端查询真实连接修订与资产摘要，默认完成安装、独立审核、封存、评测和发布。受保护文件只保存 `accessToken`、`reviewerAccessToken`；也可通过 `UAP_ACCESS_TOKEN`、`UAP_REVIEWER_ACCESS_TOKEN` 环境变量传入，不能写入领域包或命令行。

```powershell
& D:/CodexRuntime/universal-agent-platform/venv/Scripts/python.exe scripts/install_domain_assets.py --core-url http://127.0.0.1:8088 --credentials-file D:/CodexRuntime/universal-agent-platform/runtime/domain-install-private.json --output D:/CodexRuntime/universal-agent-platform/evidence/domain-install-new.json
```

增加 `--deploy --environment <已存在环境>` 才切换业务流量；逐应用 CAS 不代表八应用原子切换。安装失败不部署，写请求效果未知不自动重放。候选评测默认使用种子快照；发布后按锁定修订同步映射，再创建独立业务快照。`domains/mock-expectations.json` 是独立的同步后预期，不能拿候选种子结论代替业务验证。

`local/iteration_acceptance.py` 通过单入口 5173 的真实 OIDC 建设、审核、业务身份执行安装、八应用及界面验收。专用账号分别签发，拒绝 ADMIN 代验；可显式使用 `--provision-local` 创建本机专用账号，平台管理员只用于目录管理。私有账号文件须位于 evidence/source 之外，脚本会设置 ACL。

## SOP 执行边界

说明文件与执行清单分别保存。SkillSpec 只支持有界无环图，字段引用限输入和支配步骤结果。工具、规则、子技能和语义依赖来自封存包。`bind.conversions` 显式配置来源单位、目标单位、量纲、倍率及舍入；币种换算必须使用工具来源的汇率和业务时点。普通数值保持 JSON 字段，换算输出使用精确十进制字符串。缺依据或不兼容时失败，不进行隐式估算。

每步输入、输出摘要、来源、状态及换算记录写入加密持久日志。已提交步骤恢复时复用并重新授权；在途只读调用可能重发。审批、写入、长期等待与补偿仍由工作流和动作执行器管理。

新协议模型报告必须由模型自行输出逐条规则状态与引用，平台不回填；`scripts/score_model_answers.py` 对照独立业务预期评分，缺失、错误及未执行都计入分母。该评分只覆盖结构化业务答案及禁用声称，不证明任意自然语言正文已获人工审核。旧协议模型契约保留。

## 标准与历史版本

BIAN 14.0.0 固定 `b58bf4c2c300dd018afc084e9bb24b7adaaa3500`；FIBO 2026Q3 固定 `2d73435a4419b66b7c9f44cb9763e35fe8ac7890`。原件、逐文件摘要、上游地址及许可证位于 `domains/standards/`，OMG Commons/LCC 依赖保留其日期版本与源内版权声明。实际适配差距位于银行资产 alignment-gaps.json。映射均以已审核关联关系表达，不伪造标准等价。

完整参考图保留在独立命名图，DL 业务视图显式声明。参考图被保存不等于完整上游公理已参与推理。中国银行原本体 0.1.0、历史 CQ01–CQ18、CQ15 知识缺口、五条约束及旧包不重写；新增 ALIGN 查询单独验收。

## 升级、恢复与回退

1. 使用现有一致性备份脚本，停止所有涉及持久卷的服务；备份须包含 Core、语义、身份、Temporal、Worker 日志与成果。新 Worker 的 skill-plans.sqlite3、WAL/SHM 与 Harness 状态均包含在完整 Worker 卷中。
2. V19 是新增表迁移，启动 Core 时由 Flyway 执行。它建立领域资产、装配、不可变源应用及连接修订记录，并只保存当前可核实配置；已经丢失的旧修订仍不可用。禁止修改历史迁移或重算已发布摘要。
3. 启动新构建，执行健康诊断、领域安装与集中验收。新部署只影响新任务；旧会话与工作流保留原绑定和协议。
4. 回退优先切换已验证旧包与构建。数据迁移不兼容时用原备份恢复到独立栈后切流量，不直接覆盖运行数据库；使用现有 upgrade.sh、rollback.sh、restore.sh 及 deploy_tool.py。
5. 恢复后先冻结外部写入，核对未知效果。配置或包回退不撤销外部已发生业务效果。

本轮不部署离线模型、不做容量压测、不验收真实银行接口或正式银行制度。最终通过、失败、跳过和正式归档状态以绑定源码摘要的集中验收记录为准。
