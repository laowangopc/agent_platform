# 本元 · 通用本体与 Agent 平台

当前开发入口已统一：本仓库同时维护原平台和已合入的智能体联调能力。使用 [Start-Platform.cmd](Start-Platform.cmd) 启动，[Stop-Platform.cmd](Stop-Platform.cmd) 停止，[Status-Platform.cmd](Status-Platform.cmd) 查看状态；本机访问 `http://127.0.0.1:15173/`，使用原平台账号登录。

源码、历史快照和运行数据的归属见 [统一项目说明](UNIFIED_PROJECT.md)。下文保留原平台的功能与参考运行说明；当前本机维护入口以上述统一启动器为准。

跨行业、私有化优先的单节点参考实现。业务模型、规则、映射、Agent、Skill、流程、页面和报告存放在可发布领域包中；核心不包含金融、制造或人力业务判断。

这是一套真实源码实现，验证状态以本次集中测试结果为准。合成样例、模块测试、真实服务链和客户试点验收分别记录，不互相替代。参见 [实现与验证状态](STATUS.md)。

本轮新增可插拔行业公共包、企业实施槽位、应用装配与候选评测、服务域和操作目录、标准语义映射、统一持久 SOP Skill，以及中文配置界面。新增资产版本为 `1.1.0`，旧包和任务保留原绑定；银行六应用、制造与人力样例使用同一运行机制。安装、迁移、恢复和标准边界见 [领域装配说明](docs/DOMAIN-ASSEMBLY.md)。

## 本轮双角色、生命周期与 Harness

平台默认提供业务工作台，建设人员可切换建模与装配入口。新增独立 Agent/Skill 版本、评测/异人审核门禁、固定依赖引用，以及采用 LangGraph OSS 的会话、逐工具 checkpoint、上下文装配、预算、暂停恢复和个人笔记。

- [业务人员与平台管理员操作手册](docs/操作手册-业务人员与平台管理员.md)
- [完整功能清单与缺口](docs/FUNCTION-CATALOG.md)
- [当前开源最佳实践及许可证核验](docs/BEST-PRACTICES-20261024.md)
- [生命周期与 Harness 实现契约](docs/HARNESS-CONTRACT.md)

当前 Harness 用于查询分析；业务写通过受控 Action/Temporal。模块目标版本为 1.0.0，发行资格由精确源码、镜像与集中验收证据共同决定，版本号不代表已获准正式发布。

银行版提供六个独立应用、共享本体引用和 Skills、持久 Mock 接口、客户资料变更与对账、签前审核，以及严格环境部署路由。原银行本体仍固定实际版本 0.1.0，导入和兼容资产独立版本化。参见 [银行应用与验收资产](banking/README.md)、[部署说明](deploy/README.md)。模型使用服务端受保护的网关配置；本轮使用 DeepSeek 进行独立结构化答案评测，实际完成范围与结果见验收记录，缺失或失败不计通过。

LangGraph checkpoint 与 Temporal payload 使用用途隔离的 AES-GCM 加密；严格模式必须配置主密钥，禁止读取旧明文 payload。数据库、成果、备份与日志所在卷仍须落实磁盘加密、权限和密钥备份，应用局部加密不能替代部署验收。

## 模块

| 目录 | 职责 |
| --- | --- |
| `core/` | Java 21 / Spring Boot：身份、领域包、对象、权限、快照、任务、审批、回执、报告、审计与 outbox |
| `semantic/` | Jena RDF/SPARQL/SHACL，OWLAPI + HermiT OWL 2 DL，KIE DMN/FEEL，独立进程预算 |
| `worker/` | Python 3.12：受控工具、Agent/Skill、连接器、知识、MCP、报告与 Temporal 工作流 |
| `studio/` | React / TypeScript / Ant Design，Formily 表单与 React Flow 流程编辑 |
| `contracts/` | 平台公共 JSON Schema 及生成器 |
| `examples/` | 金融、制造、人力三个合成领域包，各 20 条黄金用例 |
| `domains/` | 1.1.0 行业公共包、企业实施槽位、八应用、同摘要共享 SOP、BIAN/FIBO 锁定子集与来源清单 |
| `deploy/`、`scripts/` | Compose、生产 HTTPS/出站/PDF 叠加配置、离线镜像、备份恢复和升级回退 |
| `local/` | 本机启动、集中验证和真实服务链验收入口 |

## 开发环境

需要 JDK 21、Maven 3.9、Python 3.12、Node.js 22。精确依赖分别记录在 Maven POM、`worker/uv.lock`、带哈希的 `worker/requirements.lock` 和 `studio/package-lock.json`。不要提交环境文件、令牌、数据库和下载缓存。

```powershell
$env:JAVA_HOME = '<JDK 21 路径>'
$env:Path = "$env:JAVA_HOME/bin;$env:Path"
mvn -f core/pom.xml -DskipTests package
mvn -f semantic/pom.xml -DskipTests package
python -m venv ../venv
../venv/Scripts/python.exe -m pip install --require-hashes -r worker/requirements.lock
npm --prefix studio ci
npm --prefix studio run build
```

Linux 虚拟环境解释器使用 `../venv/bin/python`。在本任务工作区已有虚拟环境和缓存时应复用，不重新创建或重复下载。离线机器需要事先提供匹配平台的 Maven/npm/wheel 缓存或完整镜像包；这些安装命令本身不构成离线交付。

本机开发启动器：

```powershell
../venv/Scripts/python.exe local/dev.py start
../venv/Scripts/python.exe local/dev.py status
../venv/Scripts/python.exe local/dev.py stop
```

启动器支持 `JAVA_HOME`、`UAP_JAVA`、`UAP_PYTHON`、`UAP_NODE`。默认启动 Semantic 8091、Worker 8092、Core 8088、Studio 5173，均绑定回环。用户通过单一入口 5173 的“账户登录 / 企业 SSO”使用个人账号，平台目录管理角色和组织范围；外部身份系统的角色声明不能覆盖已登记平台授权。开发 API 凭据仅保存在源码外的 `../data/local-launch.json`，需要限制 ACL，不作为业务登录方式，也不分享或归档到用户成果。运行 JAR 按 SHA256 复制到不可变构建目录，避免重编译破坏正在执行的进程。已有端口不会被默认为当前版本。

## 使用最小闭环

1. 登录 Studio，在领域应用包中导入 `examples/finance.json` 等定义，验证并发布。
2. 载入明确标识的合成样例，或配置真实数据库/HTTP/MCP/文件连接和版本化映射；CSV/XLSX 可在业务对象页面解析、预览、提交。
3. 创建同包同版本快照。只有 READY 快照可供任务使用；失败快照保留原因，可以按原输入重建。
4. 在任务与成果中选择 Agent、快照和执行模式。确定性模式调用真实规则/工具；模型模式需要配置模型网关。
5. 查看 HTML、来源证据和版本；修改数据后创建新快照并运行，历史快照及成果仍保留。

新领域从空包或历史版本草稿构建，通过相同对象、规则、能力、页面与报告接口工作。参考 [公共契约](contracts/README.md)、[扩展契约](CONTRACT-EXTENSIONS.md) 和 [领域样例](examples/README.md)。

## 私有化与运行验证

完整部署与运维命令见 [部署说明](deploy/README.md)。默认容器网络为内部网络；管理员明确选择外联叠加配置后才能接获准地址。生产使用独立身份与应用域名、外置证书和 HTTPS 网关。模型权重、许可证、GPU 和客户数据不随源码伪装为已交付。

集中验证入口为 `python local/central_verify.py --help`。本次按“完整开发后集中测试”执行模块、契约、构建及真实服务链验证，每项产生独立日志和汇总，SKIPPED/缺配置不会记为通过。本轮冻结集中结果在源码外 `../evidence/banking-central-final-r8-20261024-1355Z/summary.json`（内部验收证据单独归档，用户源码包不包含该目录），必须同时检查退出码、步骤状态和 `sourceChangedDuringVerification=false`。

2026-10-24 已独立实测真实 SQLite 读取、映射/快照/规则/HTML（14 项）、受控写入及审批/幂等/版本冲突（27 项）、Studio 浏览器及真实 Chrome PDF（20 项），并通过真实 Temporal 服务验证人工等待期间执行 Worker 停止后重启恢复。样例为合成数据；SQLite 验证不代表 PostgreSQL/MySQL 或客户源系统已验收，Worker 重启不代表 Temporal 服务端或集群恢复。模型、Embedding/pgvector/S3、MCP 外部服务、生产身份/OPA/TLS、容器沙箱、离线安装和备份恢复仍需各自实测。详情见 [状态](STATUS.md)。

任务列表返回最近500条有界摘要；完整结果、执行细节和HTML通过单个任务详情／成果接口读取，列表当前没有游标分页。银行154条完整业务场景与5条签前流程专项来自修复列表前的R7实测；列表及证据归档工具修复后，重新完成本轮冻结集中回归和六应用基线专项，未把这些专项表述为154条重新执行。

## 语义与执行边界

OWL 蕴含、SHACL 约束、FEEL/DMN 决策与外部动作分开执行。SPARQL 查询不宣称完整 OWL 2 DL 蕴含；未知不等于假，超时、不一致和不支持不会变成业务通过。所有新快照重新计算，旧推导不迁移到新数据。

原 Agent 执行器可在受限预算中选择只读 Skill 和只读专家；新会话 Harness 当前为单 Agent 只读工具循环，跨 checkpoint 专家协作尚未实现。外部写入使用固定参数 Action 或工作流节点并执行当前权限及策略。超时效果未知进入待对账，禁止盲目重放。确认回执先保存，报告失败可单独恢复。发布配置回滚不撤销已发生的外部动作。

没有任意规模图谱实时推理、高可用、跨系统全局事务或任意代码应用承诺。许可证清单是证据索引，不能替代逐项分发义务；HermiT、MinIO、浏览器、容器镜像和模型资产需保留实际版本及来源证明。
