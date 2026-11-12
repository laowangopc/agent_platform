# 数字员工问答 API 接入文档

本接口用于外部系统（接入方）调用平台数字员工，实现"来一句业务问、回一段业务答"的同步问答能力。接入方需先在平台「开放服务 / 接入方」登记并勾选能力位、签发 token，且目标员工已在「开放服务 / 开放能力」中开放，且在该接入方的 `agents` 白名单内。

能力位分两档，彼此独立可授：
- **`agent:chat`** —— 数字员工问答（正文端点）
- **`agent:chat/report`** —— 数字员工报告文件下载（问答产物的 `reportFiles` 据此下载，见第 7 节）

---

## 1. 基本信息

| 项目 | 值 |
| --- | --- |
| 方法 / 路径 | `POST /api/open/v1/agent/chat` |
| 鉴权 | `Authorization: Bearer <token>`（小写 `bearer` 亦可） |
| 能力位 | `agent:chat` |
| 请求/响应格式 | `Content-Type: application/json` / `application/json` |
| 是否同步 | 是（另有 SSE 流式端点，见第 6 节） |
| 生产基址 | `http://<平台域名>:5173/api/open/v1`（测试环境另行提供） |

> token 由平台签发，如 `ock_bf505872419d6ee46233e61630c57d827d27638e27f4987a`。token 仅在签发时明文显示一次，之后只能复制、无法找回。

---

## 2. 调用示例

```bash
curl -X POST http://<平台域名>:5173/api/open/v1/agent/chat \
  -H "Authorization: Bearer ock_bf505872419d6ee46233e61630c57d827d27638e27f4987a" \
  -H "Content-Type: application/json" \
  -d '{"agent":"bomp","question":"你是谁"}'
```

示例响应：

```json
{
  "question": "你是谁",
  "intent": "smalltalk",
  "hops": [],
  "answer": "我是表外资产数字员工。有业务上的问题直接说就行。",
  "reportFiles": null,
  "drafts": null,
  "engine": "dsh",
  "conversationId": "ocv_d5fd9186004f56cb1b524784"
}
```

---

## 3. 请求体字段说明

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `agent` | string | 是 | 数字员工 key（如 `bomp`、`npl`）。员工 key 内置了其对本体的访问场景与能力，**无需**再另行传 `ont`/域。非空 |
| `question` | string | 是 | 业务问题文本。非空 |
| `conversationId` | string | 否 | 会话 id（取上一轮响应的 `conversationId`），传入即多轮续接；缺省 = 单轮，网关自动新开会话 |

> - 校验失败（`agent` / `question` 缺失或空白）→ HTTP 400 `BAD_REQUEST`。
> - `conversationId` 归属校验：若该会话不属于当前接入方或当前员工，网关按新会话处理，不报错。
> - 多轮上下文在**网关层**实现（引擎单轮无状态）：传 `conversationId` 时，网关装载该会话最近若干轮历史随问题注入，并把本轮问答成对落库；引擎不感知历史。

---

## 4. 响应体字段说明

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `question` | string | 回显本次问题原文 |
| `intent` | string | 本次问答的意图分类，用于审计/分流：`smalltalk`（寒暄短路命中）、`dsh`（数据问答）等 |
| `hops` | array | 引擎推理跳 / 工具调用序列；寒暄短路恒为 `[]` |
| `answer` | string | 面向用户的回答正文（Markdown 可含） |
| `reportFiles` | array\|null | 命中的报告文件清单（元素 `{file, kind, contract}`，`file` 为报告目录内文件名）；本次未命中报告为 `null`。文件内容经第 7 节「报告文件下载」端点按字节流拉取，不在此 JSON 中内联 |
| `drafts` | array\|null | 待业务确认的产物草稿（规则/物料等）；本次无产出为 `null` |
| `engine` | string | 实际调用引擎名，如 `dsh` |
| `conversationId` | string | 会话 id，**响应恒带**，供下一轮续接时回传 |

---

## 5. 错误码说明

| HTTP | 错误码 | 触发场景 |
| --- | --- | --- |
| 400 | `BAD_REQUEST` | 缺少 / 空白 `agent`、`question`；报告下载缺少 `file`；或鉴权信息缺失 |
| 401 | `UNAUTHORIZED` | token 无效 / 过期 / `Bearer` 前缀缺失 **或发现 token 缺失** |
| 403 | `FORBIDDEN` | token 有效但无对应能力位（问答需 `agent:chat`、报告下载需 `agent:chat/report`）/ 员工未开放 / 不在接入方 agents 白名单 |
| 404 | `NOT_FOUND` | 报告下载：`file` 越出报告目录（路径穿越）或报告文件不存在 |
| 503 | `ENGINE_UNAVAILABLE` | 底层问答引擎不可用 |

> 错误响应统一为 `{ "code": "<错误码>", "message": "<说明>" }` 形状。所有网关调用均有审计日志（时间、接入方、路径、能力位、状态码、耗时），可在平台「开放服务 / 调用日志」查看。

---

## 6. 相关端点

| 端点 | 能力位 | 说明 |
| --- | --- | --- |
| `POST /open/v1/agent/chat/stream` | `agent:chat` | 流式问答（SSE）。与同步端点同参同守卫；事件序列：`status/delta/tool` 过程帧 → `answer`（完整响应体，含 `conversationId`）→ `done`/`error`；寒暄短路时仅 `answer`+`done` 两帧 |
| `GET /open/v1/report/download` | `agent:chat/report` | 报告文件下载（字节流，见第 7 节）。**仅校验能力位，不校验员工白名单** |
| `GET /open/v1/me` | 无门槛 | 回显接入方自身授权范围（token 有效即可自查） |
| `POST /open/v1/mcp/agent` | `agent:chat` | MCP Agent Server：`ask_<员工key>` 工具，inputSchema 含 `question`（必填）与 `conversation_id`（可缺省） |
| A2A | `agent:chat` | 每开放员工一张卡片：`GET /a2a/<员工key>/.well-known/agent.json`，方法 `tasks/send`、`tasks/sendSubscribe`（SSE）、`tasks/get`、`tasks/cancel` |

---

## 7. 报告文件下载

问答响应的 `reportFiles` 只回文件名清单，**内容经本端点按字节流拉取**（不内联进 JSON，避免 PDF 等二进制膨胀 33% 与解析负担）。

| 项目 | 值 |
| --- | --- |
| 方法 / 路径 | `GET /api/open/v1/report/download` |
| 鉴权 | `Authorization: Bearer <token>` |
| 能力位 | `agent:chat/report`（**仅校验能力位，不校验员工白名单**） |
| `file` | query 参数，必填；取 `reportFiles` 里元素 `file` 字段的原样值 |
| 响应类型 | 字节流（`application/pdf` / `text/markdown` / `text/html` …, 按扩展名），**非 JSON** |

调用示例（**`file` 参数含中文，须经 `curl --data-urlencode` 百分号编码**；文件名用 `-o` 显式落盘）：

```bash
curl -o "报告A_个人不良贷款评估报告_XY20241206001.pdf" \
  -H "Authorization: Bearer ock_bf505872419d6ee46233e61630c57d827d27638e27f4987a" \
  -G --data-urlencode "file=报告A_个人不良贷款评估报告_XY20241206001.pdf" \
  "http://192.168.0.26:5173/api/open/v1/report/download"
```

响应头（示意）：

```http
HTTP/1.1 200 OK
content-type:        application/pdf        # 按扩展名映射
content-disposition: attachment; filename*=utf-8''%E6%8A%A5%E5%91%8AA...  # 中文文件名 UTF-8 编码，下载自动命名
x-content-type-options: nosniff
```

要点：
- **`file` 中文参数必须百分号编码**：URL 里直接写中文（`?file=报告A….pdf`）会把原始 UTF-8 字节塞进请求行，多数客户端/代理直接拒绝 → 下载 0 字节。务必用 `curl -G --data-urlencode "file=…"`（或自行 `%E6…` 编码）交给客户端编码。
- **文件名用 `-o` 显式指定**：服务端 `Content-Disposition` 的 `filename*`（RFC5987）中文编码正确，但部分 curl 版本（实测 8.4.0）不把它解码成 `-OJ` 的落盘名、回退为 URL 末段 `download`——显式 `-o "<名>.pdf"` 最稳，不依赖 `-OJ` 自动命名。
- **路径穿越防护**：`file` 只允许报告目录内的文件名（basename），带 `../`、绝对路径、子目录均回 404 `NOT_FOUND`，绝不拼原始路径。
- **安全**：token 具备 `agent:chat/report` 即可下载该接入方所属授权域下报告；越权/无能力位回 404 或 403；所有下载均写入调用审计日志。
- **下载非现成文件**：`reportFiles` 只列出当前确实生成的报告；请求 `report/` 未有的扩展名（如 xxx 技能只产 PDF，`?file=….md`）如实回 404，属预期，非故障。
