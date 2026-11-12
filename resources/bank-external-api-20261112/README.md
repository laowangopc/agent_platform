# 手机银行调用平台智能体 v2.2

2026-11-12。文档模式：Transform＋Normalize；依据用户确认的“手机银行用户身份编号与问题分别传入”修正v1。读者：手机银行后端/BFF接入人员。实际发布与验收以本次交接回执为准。

## 身份边界

业务Token认证调用应用。`userId`标识手机银行当前登录的银行客户，来自手机银行可信后端的登录会话，不能取平台登录用户，也不能从问题文字中猜测。平台内部应用服务身份只用于应用间认证；银行客户无需注册或登录智能体平台。

同一个应用Token可以服务多个银行用户。平台按“应用＋银行userId”隔离会话、原请求、运行查询及文件访问；服务端维护可信`userId → 银行customer_id`映射，工具取数前重新校验本次绑定和银行当前授权。不能通过在意图、提示词或工具参数中更换客户。

2026-11-12最新范围：手机银行应用已同步授权包中的22个银行客户，包含`P3401000001`至`P3401000020`及两个`cust_...`编号；完整清单与本次回执见本目录`customer-scope.json`及`server/手机银行22客户授权同步-20261112.md`。当前授权包中userId与customer_id同值；手机银行实际登录用户号如不同，由可信后端维护映射，不能将前端任意输入当成已认证用户。无需为客户建立UAP用户或每客户签发平台Token。

## 地址、凭据与调用名

API Base：`https://124.221.210.78:9443/api/open/v1`。

OpenAPI：`https://124.221.210.78:9443/api/open/v1/banking/openapi.json`；本目录`openapi.json`为2.2契约，原请求和身份协议保持兼容。

CA：`E:/屹通/项目/通用智能体平台/server/certs/124.221.210.78-product-ca.pem`。手机银行BFF需能出站访问TCP9443，并校验该CA及IP证书。Token只在后端秘密配置中使用。

| Agent key | 任务 | 原平台能力 |
| --- | --- | --- |
| bank-wealth-agent | 理财推荐 | wealth-loan-recommender / recommend-products |
| bank-loan-agent | 贷款推荐 | 同上 |
| bank-recommendation-agent | 自动识别理财或贷款方向 | 同上 |

三个调用名继续复用平台内DeepSeek模型、Skill、本体、工具及原运行/工件机制。执行包`wealth-loan-recommendation-runtime@1.2.1`；本次不修改已发布包和业务规则。实际工具链为`bank.recommend.prepare → semantic.shacl.validate → strategy.rank → recommendation.deliver`。

业务Token本机受限路径：`D:/CodexRuntime/yitong-universal-agent-platform/private/external-bank-api-side-20261112/business-token.txt`。沿用原凭据；权限仅`agent:chat`、`agent:chat/report`与上表三个Agent。到期`2026-12-11T00:49:22.641Z`，北京时间**2026-12-11 08:49:22.641**。它不是银行数据服务凭据，也不是平台管理员Token。

## 请求与续查

```http
POST /api/open/v1/agent/chat
Authorization: Bearer <从后端受限文件读取的业务Token>
Content-Type: application/json
```

```json
{
  "agent": "bank-wealth-agent",
  "userId": "P3401000002",
  "question": "我有五万元，想买一年以内的理财，需要哪些条件？",
  "requestId": "mobile-bank-wealth-001"
}
```

`agent/userId/question/requestId`必填；`conversationId`与本次业务意图`inputs`按需传。问题不需要重复写客户编号；`inputs`只接受OpenAPI白名单，不接受身份、银行事实、URL或权限覆盖。`userId`为1至128位编号，字符范围见OpenAPI。

继续对话时，传原`conversationId`、相同`userId`及新的`requestId`。同应用同用户同requestId同内容复用原运行；改内容409；不同用户的requestId相互独立。更换客户必须新会话。

```http
GET /api/open/v1/agent/runs/{真实runId或原requestId}?userId=P3401000002
Authorization: Bearer <同一应用Token>
```

优先使用响应中的`queryURL`。提交超时或UNKNOWN时只查询原请求，不能换编号自动重发。查询与下载均须重新携带银行userId；服务端继续校验应用、客户和Agent权限。

旧v1固定客户会话和证据保留，仅允许在已登记的原银行用户范围内查询和下载。继续工作请按v2新建会话。历史结果不重新生成。原通用/产研调用凭据及原处理器不变；专用手机银行接口升级后缺少userId返回422。

## 补问字段与连续对话

当`businessState=NEED_INPUT`时，`businessResult.inputFields`提供实际缺少的输入，包含稳定field、中文label、type、required和options；金额用number，是否接受本金波动和购买阶段用select。`missingQuestions`保留原字符串列表供旧客户端兼容；新客户端应优先使用inputFields，不能把三选一重新渲染成普通文本框或是非问题。

选择项提交时应发送明确的中文答案，例如“首次购买”，不能用“是”代表首次/追加/赎回中的任意一项。平台在原运行内保存上一轮实际待答问题，用于理解简短答复，并保留已确认金额和偏好；缺少明确选择时继续提示选择，不能替客户猜。NEED_INPUT的answer只输出简短补问，原模型叙述与字段证据仍在原Run工件中保留。

真实修复及手机银行5215入口的两轮验证见`server/手机银行补问循环修复-20261112.md`。

## 响应、流式与文件

响应保留`answer/cards/reportFiles/runId`，增加明确的`applicationId/userId`，协议为`uap.external-bank-agent/2`。`answer`只采用真实运行的最终对外摘要，不返回模型内部思维过程。卡片精确保留`product_id/product_share_id`与顺序，动作仅`OPEN_BANK_PRODUCT`；手机银行负责映射自己的详情和办理入口。

| 状态 | HTTP与含义 |
| --- | --- |
| CREATED/RUNNING等 | 202，续查原运行 |
| SUCCEEDED | 200，原Core执行COMPLETED；业务结论另看businessState |
| PARTIAL | 200，保留NEED_INPUT/NEED_DATA与实际缺项 |
| FAILED | 503，保留真实原因码与runId |
| UNKNOWN | 503，只续查，不自动重发 |
| CANCELLED/CANCELED | 409，不等于客户端断开即后台取消 |

`POST /agent/chat/stream`使用完全相同的请求，SSE提供原运行的status/done/error/pending事件，不是逐字模型流。流中续查始终绑定原userId，断开不会取消、切换客户或重新执行。

`reportFiles`包含原`runId/file/sha256/bytes/fileName/mediaType/url`。下载用返回的url，它已含userId；也可以调用：

```http
GET /api/open/v1/report/download?file={原file}&userId=P3401000002
Authorization: Bearer <同一应用Token>
```

下载返回原Core证据字节，复核当前应用、银行用户、Agent和Core授权及已封存SHA256/字节数。摘要变化409阻断；下载失败只续取原件。无公开匿名下载链接，不承诺永久保存SLA；沿用平台保留规则与到期权限。

401表示凭据失效；403表示应用/银行用户/Agent/成果权限拒绝；404隐藏其他客户的会话、运行和文件；409表示幂等、版本或原件冲突；422表示输入或缺少userId；503保留实际执行失败或未确认。银行授权过期不能靠刷新应用Token恢复，模型不能补造PASS。

## 文字说明和实际核验状态

2.2增量响应可带`explanation`，它单独说明最后的文字解释来源。`degraded=false/origin=VALIDATED_MODEL_EXPLANATION`表示模型文字已通过检查；`degraded=true/origin=DETERMINISTIC_VERIFIED_TOOL_RESULT`表示模型文字未被接受，当前摘要依据已完成工具结果整理，`reasonCode`保留拒绝原因。它不会重试模型或取数，不改变原推荐状态与产品索引。完整拒绝证据保留在原工件中，对外不发送被拒绝的模型原文。

只有四步工具完整成功且交付状态和产品索引一致才有此说明降级；银行读取失败、授权拒绝、源版本冲突及未知状态仍保留失败或未确认。NEED_INPUT继续补问，NEED_DATA仍是银行资料待核验，均不等于已推荐。下载的file/摘要/字节数沿用原件，界面可显示“查看本次核验依据”。实际同客户连续会话及浏览器验证见`server/手机银行会话稳定性修复-20261112.md`。

## 验证与接线责任

`client.py`为可执行的BFF标准库客户端，`chat/original_run/download`均显式要求`user_id`参数。示例：`client.chat("bank-wealth-agent", question, request_id, user_id=bank_session.user_id)`；`bank_session`代表手机银行自身已认证会话，平台不实现该会话。

身份接口v2首批记录保留于`server/手机银行用户身份接口修正-20261112.md`。新增22客户同步、逐条云端取数与对外授权、跨客户隔离及真实模型抽测，以`server/手机银行22客户授权同步-20261112.md`及其FINAL-HANDOFF.json为准；全部客户可读取不代表全部客户的模型推荐均已验收。线上OpenAPI为2.2.0，增量返回inputFields，原请求结构、身份协议和字符范围保持；其中P3401000002沿用初版联调示例，实际授权范围以本次清单和服务端映射为准。

手机银行登录接线、产品详情、办理/交易和手机端体验仍由手机银行负责人完成。平台不替代银行审批，不修改手机银行、产研或银行事实服务。原数据TEST_ONLY/DISPLAY_ONLY/公共研究等来源标签、UNKNOWN/PARTIAL及旧失败均保留。
