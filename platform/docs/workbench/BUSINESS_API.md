> 统一平台版本：服务入口为原工作台 15173，管理配置使用平台账号登录。无租户前缀业务路径属于显式绑定的历史租户；其他租户使用 `/t/<tenantKey>/` 前缀，由工作台生成地址。以下协议范围仍适用。

# 业务系统接入约定

参考用户提供的 `agent-chat-API接入文档(1).md`，仅适用于 PRJ-202611-001 的独立联调 MVP。完整参考副本与 SHA256 位于 `../inputs/AGENT_CHAT_API_REFERENCE.json`。本文件说明本副本实现的约定及扩展，不代表已经与实际业务系统联调。

本机服务基址为 `http://127.0.0.1:15173`。下文路径均已包含 `/api`，不要再重复拼接 `/api/open/v1`。现阶段仍是本机服务，没有改为局域网或生产部署。

## 授权与入口

先在“连接与凭据”保存用途为“平台访问”的凭据，再到“业务接入”选择它，分配智能体及操作权限。平台访问凭据与工作台管理员访问码、模型厂商密钥是不同的凭据。

请求头使用 `Authorization: Bearer <平台访问凭据>`，`bearer` 大小写均可。能力位分开授予：

| 操作 | 完整路径 | 能力位 |
| --- | --- | --- |
| 同步问答 | `POST /api/open/v1/agent/chat` | `agent:chat`，且智能体可用并在调用方白名单内 |
| 流式问答 | `POST /api/open/v1/agent/chat/stream` | 同上 |
| 查询已有运行 | `GET /api/open/v1/agent/runs/{runId}` | `agent:chat`，且运行属于当前调用方 |
| 下载已有报告 | `GET /api/open/v1/report/download?file=…` | `agent:chat/report`，且报告属于当前调用方；不再检查员工白名单 |
| 自查授权 | `GET /api/open/v1/me` | 有效平台访问凭据即可 |

兼容原有 `report:download` 下载能力及原件下载入口，旧调用方无需强制重录。新表单保存标准能力位 `agent:chat/report`。报告下载不调用模型、技能或生成新文件。

## 请求与多轮会话

```json
{"agent":"your-agent-key","question":"本次业务问题"}
```

`agent`、`question` 为非空字符串。下一轮可加上一轮响应的 `conversationId`：

```json
{"agent":"your-agent-key","question":"继续说明依据","conversationId":"conversation_..."}
```

会话缺省时新建。未知、属于其他调用方或属于其他智能体的会话编号，均按新会话处理，不返回旧历史。最近 8 对完整成功问答随本轮问题注入；失败、中断和待完成运行仍保留运行证据，不作为成功历史。会话与问答保存到本机数据库，重启可续接。

同一会话上一轮仍在执行时，另一条新问题返回 `409 CONVERSATION_BUSY`，不隐式排队或另起执行。等待上一轮完成再提交下一轮。同一次问题可继续使用原有“本次请求编号：…”约定防止重复提交；编号在调用方范围内唯一，换内容必须换编号。

银承取数等标记为业务输入的工具，仍要求**本轮问题**明确本次请求编号、客户 ID、申请 ID 与业务修订号。例如：`请执行审查。本次请求编号：REQ-001；客户ID：C-001；申请ID：A-001；业务修订号：1。` 会话历史用于理解问题，不替本轮补齐业务身份，也不回退到最新修订号。

## 响应

终态响应保留参考文档的字段，并增加运行查询所需信息：

```json
{
  "question":"本次业务问题",
  "intent":"agent",
  "hops":[],
  "answer":"实际执行得到的回答",
  "reportFiles":null,
  "drafts":null,
  "engine":"integration-mvp",
  "conversationId":"conversation_...",
  "runId":"run_...",
  "taskId":"task_...",
  "status":"SUCCEEDED"
}
```

`intent: agent` 仅表示经智能体执行，不冒充参考平台的 `dsh` 分类或寒暄识别。`hops` 来自实际工具过程；本系统暂不产生业务确认草稿，`drafts` 为 `null`。没有现成报告时 `reportFiles` 为 `null`。有报告时每项含 `{file, kind, contract}`，以及核验摘要、字节数等扩展；`contract` 没有真实业务合同来源时为 `null`。

`file` 是登记后的唯一可读文件名，保留扩展名，含产物标识以区分不同运行同名文件。请原样传回下载，不自行猜测扩展名。它不等于服务器磁盘路径。

不要把 HTTP 200 单独视为银行审查通过；还需检查 `status`、实际业务结论与报告。`PARTIAL` 表示存在执行缺项。

### 长任务扩展

同步等待使用调用方的等待时长配置，最多 120 秒。尚未完成时返回 HTTP 202，带运行编号和 `queryURL`；它不是最终业务回答。随后按 `runId` 查询，不重复发起生成。运行中及完成后返回同一问答结构与最新状态，执行失败时返回 503 错误及运行编号；原件就绪后下载原件即可。

流式接口可持续接收进度；断开连接后后台运行继续，不自动取消或重试。应保存早期 `status` 帧中的运行编号，以查询原运行。

## SSE

请求体、鉴权和白名单与同步接口相同，响应类型为 `text/event-stream`。

```text
event: status
data: {"runId":"run_...","status":"RUNNING","conversationId":"conversation_...","queryURL":"/api/open/v1/agent/runs/run_..."}

event: tool
data: {"runId":"run_...",...}

event: answer
data: {"question":"...","answer":"...","conversationId":"ocv_...",...}

event: done
data: {"runId":"run_...",...}
```

过程帧只报告已发生的状态和工具事件。当前模型适配器不提供逐字 token 流，因此不伪造 `delta` 帧。执行失败以 `error` 事件结束；建立流前的鉴权和请求错误仍返回对应 HTTP 状态及 `{code,message}`。

## 报告下载

以原样文件名交给客户端 URL 编码。下面的环境变量由接入方在本机设置，示例不含可用凭据：

```powershell
curl.exe -o "报告.html" -H "Authorization: Bearer $env:MVP_CALLER_TOKEN" -G --data-urlencode "file=<reportFiles中的file值>" "http://127.0.0.1:15173/api/open/v1/report/download"
```

下载返回实际字节流、对应 MIME 类型、中文 UTF-8 `filename*` 和 SHA256 响应头。缺少 `file` 返回 400；不存在、穿越路径、跨调用方文件返回 404，不暴露他人文件是否存在。不生成原本没有的 PDF、HTML 或 Markdown 版本。

## 错误、审计与范围

| HTTP | code | 含义 |
| --- | --- | --- |
| 400 | `BAD_REQUEST` | 请求缺失、空白、类型或 JSON 格式错误；下载缺少文件名 |
| 401 | `UNAUTHORIZED` | 凭据缺失、无效、过期或鉴权格式错误 |
| 403 | `FORBIDDEN` | 缺少操作权限、员工未开放或不在白名单 |
| 404 | `NOT_FOUND` | 报告或所属运行不可访问 |
| 409 | `CONVERSATION_BUSY` | 上一轮未完成，请先查询该轮 |
| 409 | `REQUEST_ID_CONFLICT` | 同一请求编号被用于不同内容 |
| 503 | `ENGINE_UNAVAILABLE` | 执行引擎或所需配置不可用 |

参考文档将“缺少鉴权”同时列为 400 和 401，本实现统一采用 401。参考文档第 6 节省略 `/api`，本接入说明以表中完整路径为准；服务同时兼容 `/open/v1/…` 别名。

“业务接入 → 查看业务调用记录”可按需查看最近调用，管理员也可读 `GET /api/admin/open-logs`。记录时间、调用方、路径、能力、状态码和耗时，含被拒绝请求；不记录访问密钥、Cookie、请求正文或原始查询串。流式响应准备不等于客户端收到全部内容，下载日志也不证明接入方成功落盘。

后续功能补齐已加入文档入口所需的MCP 2025-11-25工具子集与A2A legacy0.1.0 `tasks/*` 接口，版本、会话及权限细节见[协议约定](../gap-closure-20261103/PROTOCOLS.md)。新增14函数实现、兼容候选、完成条件、限额、取消及归档；本轮集中验证见[当前交付](../gap-closure-20261103/DELIVERY.md)。真实消费代码对照、真实模型/业务联调及完整银承验收仍需分别执行，不能由本地测试替代。
