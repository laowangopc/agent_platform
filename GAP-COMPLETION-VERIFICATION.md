# MVP v0.3 缺口补齐验证回执

范围：用户要求补充此前评估的缺口，有差异先标注。当前实现以 [差异与补齐台账](E:/屹通/项目/通用智能体平台/reviews/MVP-v0.3差异与补齐台账.md) 为入口；原需求与只读评估不改写。r3.1 本地冻结回归通过，发布包已校验。r3 在 2026-11-04 01:50 CST 的 API、银承和小微实例 HTTPS 健康探针通过；01:57–01:59 CST 的 SSH 22、HTTPS 8443 和 8088 探测超时，r3.1 未上传或激活。

## 已取得的本地证据

| 范围 | 实际结果 | 原始证据 |
| --- | --- | --- |
| 当前模块与新增专项冻结回归 | 237 passed、14 subtests passed、1 skipped；0 warnings；原件S019已经实际通过 | [pytest日志](D:/CodexRuntime/yitong-universal-agent-platform/gap-completion-r3/regression-r31-final-20261104T014307/pytest.log)、[JUnit](D:/CodexRuntime/yitong-universal-agent-platform/gap-completion-r3/regression-r31-final-20261104T014307/junit.xml) |
| 管理PC Web | 登录→执行配置→原件/候选Skill→网络策略→运行列表→退出；桌面及窄屏、无页面异常、无横向溢出 | [浏览器结果](D:/CodexRuntime/yitong-universal-agent-platform/gap-completion-r3/browser/result.json)、[Skill页面](D:/CodexRuntime/yitong-universal-agent-platform/gap-completion-r3/browser/skills-desktop.png) |
| 两项业务同源与独立登录 | 不同HTTPS主机名分流；Secure、HttpOnly、SameSite=Strict；银承会话不能登录贷款；跨来源写入拒绝 | [浏览器结果](D:/CodexRuntime/yitong-universal-agent-platform/gap-completion-r3/browser/business-gateway-result.json) |
| 实际银承Skill/本体/报告 | 使用真实候选脚本及固定revision业务取数；输出HTML/JSON/manifest三件产物；全量88规则逐项执行或保留缺事实；明确PARTIAL | [运行详情](D:/CodexRuntime/yitong-universal-agent-platform/gap-completion-r3/local/bank-run-detail3.json) |
| 业务发起与原件交付 | 独立业务应用发起、平台执行、业务端取得并保存原件；下载内容SHA256与业务记录一致 | [最终业务job](D:/CodexRuntime/yitong-universal-agent-platform/gap-completion-r3/local/business-job-result-final.json)、[实际HTML原件](D:/CodexRuntime/yitong-universal-agent-platform/gap-completion-r3/local/final-business-report.html) |
| PARTIAL显著提示 | 页面明确显示“平台执行状态：PARTIAL”，有实际报告预览；业务任务原件取得完成不冒充规则完整完成 | [界面结果](D:/CodexRuntime/yitong-universal-agent-platform/gap-completion-r3/browser/business-partial-result.json)、[截图](D:/CodexRuntime/yitong-universal-agent-platform/gap-completion-r3/browser/business-partial-report.png) |
| 本体单项计算与隔离重放 | R35关联FN-5独立调试SUCCEEDED；全量业务隔离重放新建runId并保留PARTIAL，未调用真实外网模型 | [规则调试](D:/CodexRuntime/yitong-universal-agent-platform/gap-completion-r3/local/ontology-debug.json)、[重放](D:/CodexRuntime/yitong-universal-agent-platform/gap-completion-r3/local/bank-replay.json) |
| 网络与代理边界 | 内部直连、显式HTTP代理、407/401/429区分、代理缺失/不可达不直连回退、Skill urllib与NO_PROXY隔离、CA变化拒绝等38项专项通过 | [网络专项](D:/CodexRuntime/yitong-universal-agent-platform/gap-completion-r3/network-final/pytest.log) |
| 真实TLS失败识别 | 实际向本地HTTPS网关发起校验，未信任证书被拒绝，记录NETWORK_TLS_FAILED；没有关闭校验 | [TLS证据](D:/CodexRuntime/yitong-universal-agent-platform/gap-completion-r3/tls-policy-test/result.json) |
| D12 独立管理员认证 | 每实例独立口令、跨实例口令/会话拒绝、现有管理员口令轮换、旧会话撤销、缺口令拒绝均通过 | [专项pytest](D:/CodexRuntime/yitong-universal-agent-platform/gap-completion-r3/regression-r31-final-20261104T014307/pytest.log)、[代码级红测](D:/CodexRuntime/yitong-universal-agent-platform/gap-completion-r3/auth-regression-red-source-20261104T0107.log) |

这些回归中仍包含MockTransport和明确标记的测试服务；浏览器插件本会话不可用，使用已安装Chrome的Playwright。管理界面主流程在本机HTTP直接入口验证；业务HTTPS界面使用隔离浏览器上下文，另由HTTPX对项目CA进行真实校验，不混作企业CA安装证明。

## 未完成与待外部条件

- 服务器上次指向 `20261103T155606Z-r3`。首轮 SSH 超时后曾恢复并执行 r2→r3；期间两个业务 systemd 单元以 `226/NAMESPACE` 失败。将 `ReadWriteDirectories` 改为共同父目录后，两个服务恢复，Unix 独立用户与 0700 业务目录权限仍隔离；API、`acceptance.yitong.test`、`loan.yitong.test` 的 CA 校验 HTTPS 探针均返回 200。该修复已纳入本地 r3.1 源码与包。平台与业务数据库未因该修复重建。随后 2026-11-04 01:57–02:23 CST 的 SSH 探测超时，8443/8088 于 02:17 探测也超时；r3.1 上传前置检查失败，`serviceActivationAttempted=false`，无服务器写入。
- 真实出网代理参数仍待用户提供，当前外部目标在新策略下缺代理即明确拒绝。尚不能宣称服务器DeepSeek、企业代理、企业CA、代理认证或宿主/容器网络封锁已实测。
- Compose与企业DNS未实现为实际运行条件。已准备systemd独立进程和HTTPS主机名路由；本地.test域名使用专用解析映射，仍须企业DNS或客户端显式映射才能访问。
- 原始Skill v1.5.3/本体v1.1.0保留85/88规则差异；候选1.5.4/1.1.1仅为显式兼容修订。当前样例84条规则与11项函数缺事实，不能填造业务输入或把本次PARTIAL改成全量通过。
- 唯一回归跳过项是当前Windows身份不能创建符号链接；仍须在支持该条件的环境完成。所有原失败及旧跳过证据保留。D12 已在本地实现并通过回归，r3 当前服务器尚未轮换两个业务管理员凭据，需在 r3.1 部署后验证。

## 可继续的部署检查点

新发布包与私密原件/配置包分开。私密包仅在 D 盘受限目录，源码、公开配置和交付归档不含实际密钥。r3.1 升级脚本先核对当前 r3 指针，并在线备份平台、银承、小微三个 SQLite 数据库及设置和服务单元；新版本保留 r3 与回退资料。部署后需实测实例专属登录与会话隔离、API Token、银承固定修订取数、报告回传、重启持久化和模块发行摘要。

公司网络恢复后，在本项目目录直接重试已准备好的 r3.1 包：

```powershell
& D:/CodexRuntime/yitong-universal-agent-platform/deployment-tools/venv/Scripts/python.exe -B ./tools/upgrade_gap_server.py
```

升级脚本仅接受清单声明的上一发行版，并在服务器版本不符时停止。当前确切发行与验证状态见 GAP-COMPLETION.json。
