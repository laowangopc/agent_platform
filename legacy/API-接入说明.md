> 2026-11-04 15:27 CST 当前接入：`https://124.221.210.78:9443/api/open/v1`，发行版 `20261104T071949146496Z-product-r1`。四个产研Agent保持DeepSeek文本能力，Word/PPTX/HTML已有产研真实UI下载验收；新增 `POST /images/generations`、`POST /audio/transcriptions` 通过SiliconFlow两站真实模型和原件下载验收。Token、CA、权限、网络和未完成项见 [最新完整交接](E:/屹通/项目/通用智能体平台/server/产研接入与硅基流动扩展-20261104.md)。76已停用，当前产研工作台在同机9444；下文旧地址、自测和代理待配说明是历史快照，不作为当前入口。

# 服务器 API 与接入方 Token

本文件说明服务器 API、Agent 标识及接入方 Token 的使用方式。部署发行版、服务探针与验收状态以 SERVER-DEPLOYMENT.json 和 GAP-COMPLETION.json 为准；文档存在示例或测试 Agent 不代表对应业务链已通过验收。

## 接口与智能体

服务器：192.168.0.76，需要公司网络或 VPN。Agent API 与两个业务实例经 HTTPS 8443 入口按 Host 路由：`https://192.168.0.76:8443`、`https://acceptance.yitong.test:8443`、`https://loan.yitong.test:8443`。项目 CA 为 `server/certs/192.168.0.76-ca.pem`。`.test` 域名不是企业 DNS 记录；客户端须配置 DNS/hosts 映射到 `192.168.0.76`，并信任该项目 CA。当前证据验证了 curl 显式映射与 CA 文件，不证明企业 DNS 或系统证书安装已完成。

| 用途 | 方法与路径 |
| --- | --- |
| 服务存活 | GET /health |
| 数据库与智能体配置就绪 | GET /readyz；不据此推定模型公网可达 |
| 当前 Token 授权范围 | GET /api/open/v1/me |
| 调用数字员工 | POST /api/open/v1/agent/chat |
| 流式进度与最终结果 | POST /api/open/v1/agent/chat/stream |
| 查询原运行 | GET /api/open/v1/agent/runs/{runId} |
| 下载该接入方的实际报告 | GET /api/open/v1/report/download?file=... |
| 查看接口定义 | GET /openapi.json，浏览界面 /docs |

| agent 标识 | 行为与边界 |
| --- | --- |
| generic-agent | 使用用户指定的 deepseek-flash 调用本机只读合成数据工具；真实模型需要服务器能够访问 DeepSeek |
| generic-self-test | TEST_ONLY 本机模拟模型，实际执行 HTTP 工具并持久化记录；用于验证服务器接口与隔离，不能作为真实模型验证 |
| bank-acceptance-agent | 银承候选 Skill、本体与独立业务 API；使用真实模型，需要服务器出网代理；样例缺失事实时会保留 PARTIAL |
| bank-acceptance-self-test | 使用 TEST_ONLY 模拟模型执行实际候选 Skill、取数与报告流程；不能代表真实模型、银行批准或规则完整通过 |

请求体只支持 agent、question、可选的 conversationId；身份、权限和密钥通过 HTTP 请求头传递。

## 业务实例网页登录

银承入口为 `https://acceptance.yitong.test:8443`，小微贷款入口为 `https://loan.yitong.test:8443`，两个实例使用独立服务、SQLite 数据库和会话。测试客户端须把相应主机名解析到 `192.168.0.76` 并信任项目 CA；企业 DNS 尚未登记。

每个实例的演示管理员用户名为 `admin`。r3.1 为两个实例准备了不同的管理员口令，分别保存在 `D:/CodexRuntime/yitong-universal-agent-platform/private/bank-acceptance-admin-password.txt` 和 `D:/CodexRuntime/yitong-universal-agent-platform/private/small-loan-admin-password.txt`。口令内容不进入文档。服务器未激活 r3.1 前，这两份口令尚未同步到服务器；当前状态见 SERVER-DEPLOYMENT.json。

## 签发 Token

模型 API Key、管理员访问码和业务接入方 Token 分别管理。业务 Token 是服务器登记并绑定用途、目标地址、期限、能力位和智能体白名单的随机凭据，不是客户端自行拼出的 JWT。

管理员访问码保存在 D:/CodexRuntime/yitong-universal-agent-platform/private/api-admin-token.txt。它有平台管理权限，不能交给普通业务调用方。工具默认读取该文件，不在命令行中传值。

部署成功后，在 E:/屹通/项目/通用智能体平台 的 PowerShell 中执行以下命令，为一个新接入方签发 30 天有效、仅能使用所列智能体的 Token：

```powershell
& D:/CodexRuntime/yitong-universal-agent-platform/venv/Scripts/python.exe -B ./tools/issue_token.py `
  --caller my-business-system `
  --agent generic-agent `
  --agent generic-self-test `
  --days 30 `
  --out D:/CodexRuntime/yitong-universal-agent-platform/private/my-business-system-token.txt
```

工具先检查接入方和智能体，再生成随机 Token，通过管理员接口登记加密凭据和接入方授权，并将 Token 保存到指定私密文件。已存在的接入方不会被静默覆盖；授权失败时会停用本次新建的凭据并保留审计。不把“生成一个随机字符串”当作签发成功。

业务 Token 按调用方和 Agent 白名单隔离。已签发的 `demo-integration` 只授权两个 `generic-*` Agent；要调用银承测试 Agent，请签发仅含该 Agent 的新 Token，例如：

```powershell
& D:/CodexRuntime/yitong-universal-agent-platform/venv/Scripts/python.exe -B ./tools/issue_token.py `
  --caller my-bank-integration `
  --agent bank-acceptance-self-test `
  --days 30 `
  --out D:/CodexRuntime/yitong-universal-agent-platform/private/my-bank-integration-token.txt
```

已实际签发的 demo-integration 业务 Token 在 D:/CodexRuntime/yitong-universal-agent-platform/private/api-business-token.txt，有效期至 2026-12-03 21:32:36（Asia/Shanghai），授权 generic-agent、generic-self-test 的 agent:chat。立即联调可直接读取这个文件，无需重复签发或更改管理员码。它没有报告下载或平台管理权限。

默认能力位是 agent:chat。只有确需下载报告时加 --report-download，额外授予 agent:chat/report。下载接口只返回已有且归属当前接入方的文件，不为无报告任务伪造报告。

底层管理接口为 POST /api/admin/credentials 与 POST /api/admin/callers；它们均要求管理员访问码。一般接入使用上述签发工具即可。

## 调用与续接

在同一个 PowerShell 会话中执行；Token 从私密文件读取，下面的命令不会把它写入源码或脚本文件：

```powershell
$base = 'https://192.168.0.76:8443'
$ca = 'E:/屹通/项目/通用智能体平台/server/certs/192.168.0.76-ca.pem'
$token = (Get-Content -LiteralPath 'D:/CodexRuntime/yitong-universal-agent-platform/private/my-business-system-token.txt' -Raw).Trim()
curl.exe --noproxy 192.168.0.76 --ssl-revoke-best-effort --cacert $ca -H "Authorization: Bearer $token" "$base/api/open/v1/me"

$body = '{"agent":"generic-self-test","question":"请读取合成输入 GENERIC-001，返回实际 value，并说明数据性质。"}'
curl.exe --noproxy 192.168.0.76 --ssl-revoke-best-effort --cacert $ca -H "Authorization: Bearer $token" -H 'Content-Type: application/json' `
  --data-raw $body "$base/api/open/v1/agent/chat"
```

将 agent 改为 generic-agent 即请求真实 DeepSeek。服务器出网未恢复前，该调用可能失败或超时；不会自动改用模拟模型。返回 answer、runId、conversationId、status 等字段；运行记录和技术结果不等于银行业务批准。

Windows curl 示例已实际运行通过。noproxy 只让该内网地址直连，避开本机失效的代理；ssl-revoke-best-effort 处理内部 CA 没有可用吊销检查数据的情况，CA 链及服务器名称仍由 cacert 校验，不使用跳过证书验证的参数。其他 HTTP 客户端应显式信任该项目 CA。

调用 `bank-acceptance-self-test` 时，使用上面单独签发的 Token，并在 `question` 中提供当前业务数据对应的客户 ID、申请 ID、修订号；具体 ID 从银承实例台账读取。请求即使返回 HTTP 200，也须检查返回的 `status` 和 `runId`。`PARTIAL` 表示部分事实或规则未完成，不能当作全量通过。

多轮对话时，把上轮返回的 conversationId 放到下一次请求中，继续使用同一 agent。服务只续接当前接入方和智能体所属会话。

若返回 HTTP 202，保存 runId，按返回的 queryURL 查询同一次运行，不重复发起生成。HTTP 200 仍须检查 status 和实际内容；PARTIAL、FAILED、UNKNOWN 都不能当作完成。流式接口提供实际过程事件，不伪造逐字模型输出。

## 撤销和管理

```powershell
$admin = (Get-Content -LiteralPath 'D:/CodexRuntime/yitong-universal-agent-platform/private/api-admin-token.txt' -Raw).Trim()
curl.exe --noproxy 192.168.0.76 --ssl-revoke-best-effort --cacert $ca -X POST -H "Authorization: Bearer $admin" `
  "$base/api/admin/callers/my-business-system/disable"
```

撤销后该接入方 Token 不再获得授权。轮换时先登记新的接入方或按管理接口明确更新凭据引用，再停用旧授权；不靠覆盖本机 Token 文本来撤销服务器授权。

401 表示 Token 缺失、失效或授权已停用；403 表示没有相应能力位或智能体不在白名单；404 用于隔离他人运行和报告；409 表示会话忙或请求编号冲突；503 表示配置、执行引擎或服务本次无法完成请求，应根据 runId 和管理诊断核查。

## 运维边界

该部署提供当前已验证的 Agent 执行、接入鉴权与运行记录 API，未部署完整 Studio/Core/Semantic 工作台。本机合成输入、TEST_ONLY 模型与真实 DeepSeek 分别标记，未连接真实银行生产系统。

服务在专用 yitong-uap 账户下运行，源码版本和数据分别存放在 /opt/yitong-uap/releases/ 与 /opt/yitong-uap/shared/。Python 基底复用服务器已有 /app/product-studio/runtime/python/，新增独立虚拟环境，不修改原产研服务；维护该共享 Python 基底前须检查两个服务的引用。

查看和停止本服务分别使用 systemctl status yitong-agent-api 与 systemctl stop yitong-agent-api。不删除数据库、密钥、原产研服务或原目录。原始部署包和回读摘要在项目交付回执中记录。
