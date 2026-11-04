> 统一平台版本：服务入口为原工作台 15173，管理配置使用平台账号登录。无租户前缀业务路径属于显式绑定的历史租户；其他租户使用 `/t/<tenantKey>/` 前缀，由工作台生成地址。以下协议范围仍适用。

# MCP 与 A2A 协议适配边界

记录日期：2026-11-03。状态：源码已完成，本轮集中本地契约/权限/任务/恢复测试已通过，见[当前交付](DELIVERY.md)。本文件不宣称真实外部客户端互操作或真实模型/业务验收通过。

## 固定版本与官方依据

| 协议 | 本轮实现版本 | 选择原因与来源 |
| --- | --- | --- |
| MCP | **2025-11-25 兼容版**，Streamable HTTP | 参考接入文档要求 `initialize`。该版本包含 initialize/initialized；POST 可返回单个 JSON，GET 不提供 SSE 时可返回405。见[生命周期](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle)、[传输](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)、[工具](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)。 |
| A2A | **legacy 0.1.0**，JSON-RPC 2.0 + SSE | 参考文档使用 `tasks/send` 等旧方法，该[官方版本规范](https://a2a-protocol.org/v0.1.0/specification/)确实定义它们，并已明确标为过时。此实现不是当前新版协议。 |

MCP [2026-07-28 官方传输规范](https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/docs/specification/2026-07-28/basic/transports/streamable-http.mdx)已改变握手与会话模型，本轮不把这些新版语义混入2025-11-25。A2A同样不实现或冒充新版 `message/send`、新版卡片schema。本地服务继续只绑定127.0.0.1；卡片中的HTTP地址仅用于本机开发，生产HTTPS、OAuth授权发现和外部发布不是本轮已验证能力。

## 安装与平台钩子

独立模块：`src/integration_mvp/protocols.py`。应用创建Store、Gateway、caller鉴权和真实取消函数后调用一次：

```python
from .protocols import install_protocol_routes
install_protocol_routes(app, gateway, caller, cancel_run)
```

`cancel_run(run_id, identity)`必须校验caller所有权，真实取消已经调度的后台Task，并等待脚本/子进程清理。只有确认停止才返回`CANCELED`；无法确认保留`UNKNOWN`。协议适配层不通过改状态伪装停止。

Store持久钩子：

```text
protocol_get(namespace, record_id, owner) -> dict | None
protocol_put(namespace, record_id, owner, data) -> dict
protocol_delete(namespace, record_id, owner) -> bool
```

使用`mcp_session`与`a2a_task`两个命名空间。主键含owner；A2A外部task/session标识另含agent域摘要，不作为目录或文件名使用。MCP DELETE只删协议会话记录，不删run、报告或审计。A2A任务与会话映射持久保留。

`gateway.submit(body, identity, protocol_ref=...)`接受仅内部调用的固定协议引用，将`protocolRef`冻结进运行请求。公开聊天请求仍不能自行传入该字段。协议调用先持久保存`ADMITTING`记录，发生链接写入失败时按owner与protocolRef查回唯一原run，不自动新建执行。无法确认原执行时明确报错；已明确未提交的会话繁忙拒绝可在前轮结束后安全重试。

应用现有调用审计中间件应把`/a2a/`路径也纳入开放接口范围，能力归为`agent:chat`；MCP两条路径已经属于开放接口前缀。审计只保存元数据，不记录Bearer、请求正文、query或SSE正文。

## MCP 暴露能力

端点：`POST/GET/DELETE /api/open/v1/mcp/agent`与`/open/v1/mcp/agent`别名。

- 每次鉴权使用既有平台Bearer凭据，要求`agent:chat`。Origin存在时必须与本平台同源。
- POST要求`Accept: application/json, text/event-stream`与JSON正文。支持单个JSON-RPC消息，拒绝batch。
- initialize返回固定协议版本与`Mcp-Session-Id`，会话绑定caller、有效期1小时；客户端随后发送`notifications/initialized`。后续请求使用该session以及`MCP-Protocol-Version: 2025-11-25`。跨caller会话不可复用。
- 支持`initialize`、`ping`、`tools/list`、`tools/call`、`notifications/initialized`、`notifications/cancelled`。不支持的方法明确返回JSON-RPC错误。通知成功返回空202。
- tools/list只列当前caller白名单中可用agent，名称通常为`ask_<agentkey>`；不符合MCP名称字符/长度建议的key采用稳定清洗与摘要后缀，防止名称碰撞。每页最多50项。
- 工具参数仅`question`和可选`conversation_id`；不能提供URL、密钥、输出路径或任意工具名。工具可能消耗模型额度并产生报告，未标为只读或幂等操作。
- tools/call使用既有Gateway多轮、配额、资源限制与执行记录。相同session+JSON-RPC请求ID+相同参数重试只复用原run；换参数拒绝。每会话最多128个调用ID。
- CallToolResult同时含text与structuredContent。长任务的`pending`、`httpStatus:202`、runId、queryURL位于工具结果中，HTTP本身仍是合法的JSON-RPC200。后续通过已有归属REST查询取结果；**不宣称实现MCP原生task-augmented execution**。
- 本轮使用单JSON响应，未提供独立GET SSE流；GET按该版本规范返回405。DELETE终止协议会话，不自动中止后台run。断线不等于取消；取消通知调用真实cancel_run。

未发布resources、prompts、sampling、elicitation、logging订阅、tools/listChanged、原生MCP tasks、旧2024双端点SSE或新版2026无initialize模型；initialize capabilities仅声明tools。

## A2A legacy 暴露能力

卡片：`GET /a2a/{agent}/.well-known/agent.json`。JSON-RPC服务：`POST /a2a/{agent}`，以卡片url为准。卡片也要求caller鉴权与agent白名单，避免泄露内部资产；只发布公开名称和问答能力，不输出系统提示词、绑定秘密或服务器路径。

支持`tasks/send`、`tasks/sendSubscribe`、`tasks/get`、`tasks/cancel`、`tasks/resubscribe`。卡片明确streaming=true、pushNotifications=false。仅支持`role:user`及1至16个text part；文件URI、Base64文件、data part和push回调均拒绝，不会访问客户端提交的URL。

client task id在caller+agent域内持久映射到run。同一task同一提交重试复用原run；已存在task不允许换问题或会话重启。要继续新一轮，应新task id配同一sessionId；session映射至平台conversation，完成问答对进入后续上下文。未知或别人的session不会加载其历史。

tasks/send返回规范Task快照；长任务为submitted/working并可tasks/get轮询，不把业务HTTP202直接塞成协议响应。状态映射为CREATED→submitted、RUNNING→working、SUCCEEDED→completed、CANCELED→canceled、PARTIAL/FAILED→failed、UNKNOWN→unknown。PARTIAL不会伪装completed，metadata保留平台实际状态。

sendSubscribe/resubscribe的SSE每个`data`均为JSON-RPC响应，id保持发起流的RPC id；result是legacy TaskStatusUpdateEvent或TaskArtifactUpdateEvent，终态status事件含final=true。断线只结束观察，后台run继续；resubscribe不会重新提交执行。不宣称逐token流或增量模型文本。

报告只从本run已核验产物登记表生成FilePart下载URI，原件仍通过既有Bearer+报告权限和caller归属检查。既不返回服务端绝对路径，也不内联二进制或凭据。tasks/get/cancel要求当前caller能力与该agent白名单；已停用agent的已有任务仍可由获授权caller查询或尝试取消，停用阻止新任务。

错误采用JSON-RPC标准-32700/-32600/-32601/-32602/-32603，以及legacy规范定义的TaskNotFound(-32001)、TaskNotCancelable(-32002)、PushUnsupported(-32003)、ContentUnsupported(-32005)、Authentication(-32007)、Authorization(-32008)、InvalidTaskState(-32009)、ResourceUnavailable(-32011)。401/403等传输鉴权状态仍保留。不会向协议响应透出原异常栈、凭据或内部存储路径。

## 限制与待验证

单次协议正文最多256KiB，question合计最多64KiB UTF-8，historyLength为0至64，metadata最多8KiB；这些限制不替代Engine的实际上下文、并发、超时和调用预算。会话繁忙不会新增run；运行事实仍以持久事件为准。语义业务输入继续要求本轮question包含请求编号、客户、申请和修订号，历史会话不能提供银行取数身份兜底。

`tests/test_protocols.py`已定义协议握手、白名单发现、格式/体积拒绝、会话隔离、任务多轮/归属、真实后台取消接线、SSE重连、已知拒绝后重试和映射写入失败查回用例。按用户指令，本轮尚未运行pytest、服务、浏览器、探针或真实外呼；所有结果须留待集中验证后另记。
