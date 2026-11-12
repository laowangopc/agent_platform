# 设计资产与 Web Demo 开发插件：产研接入说明

> 2026-11-05 后续技术改造：用户已冻结 Harness 分层架构，新任务默认 `uap-web-demo@2`。最新运行时、直接 Skill 接口及真实证据见 [Harness 改造交接](E:/屹通/项目/通用智能体平台/server/Harness分层改造-上线与接入交接-20261105.md)。本文保留共同资产协议和显式 v1 兼容说明；下文 Python 生成路径、v1 默认和上一批验收属于改造前基线，不用于覆盖新运行时事实。

版本：1.1，2026-11-05，Asia/Shanghai。模式：Review → Create / Normalize。状态：平台侧已部署、技术验收；产研新增插件页面接线尚未执行。维护方：通用智能体平台。适用对象：产研后端负责人和平台管理员。

需求依据：`E:/屹通/项目/产研平台/docs/智能体平台-设计资产与Demo开发插件交接提示词-20261105.md` 及本次用户确认。A01～A10 原始证据、实际请求、失败和文件摘要见 `D:/CodexRuntime/yitong-universal-agent-platform/design-assets-demo-plugin-20261105/`。

## 1. 归属评估与通用能力落点

这四类能力应统一归平台。设计系统和模板是跨项目复用的版本资产，功能 Skill 是受控指引和已安装工具的组合，插件是组合这些资产的可执行策略。项目、需求修订、源码版本及业务模板的审核具有业务上下文，继续由产研持有。

本批复用既有 Store 的不可变资产版本、受管凭据、Agent 模型绑定、Run/Span/Event、幂等协议记录及工件登记；没有创建新的业务项目数据库、独立产品工作台或第二套模型凭据。原 `create_app` 的任务管理器调度已安装插件适配器，底层仍用 `Engine._model` 调用固定模型。

| 通用机制 | 本次落点 | 已验证边界 |
|---|---|---|
| 资产与依赖 | `integration_mvp/reusable_assets.py` | 稳定 ID、明确版本、内容摘要、生命周期、依赖冲突/权限校验 |
| 安装执行能力 | `tool_contracts()` 与 Run 的 executors/toolContracts 快照 | 工具 ID/版本、输入输出 Schema、权限、实现摘要可查；不执行任意上传命令 |
| 插件执行 | `integration_mvp/plugin_workflows.py` | Web Demo 为 `web-demo-v1` 已安装适配器；常规任务自动推进，无强制设计方向审批 |
| 质量证据 | `web_demo_check.mjs`、UAP 专属 broker | 实际 Chromium、1440×900、源码语法、DOM、截图和交互；容器无外网 |
| 管理界面 | 完整 Studio 的“设计资产与插件” | 查看、编辑为新草稿版本、发布、停用、实际预览与下载 |

“可编辑工作流资产”表示可维护已安装适配器的资产/Skill 依赖、默认选择和声明，初版不开放任意用户代码或任意 Shell 作为工作流节点。将来安装其他插件可复用同样治理机制，不需要产研直连模型或运行本地 Coding CLI。

设计方向选择通过显式 `designSystemRef/designTemplateRef` 实现；不传时使用固定默认版本。初版不另外调用模型生成三套方向，也不将方向选择设为门禁。

### 1.1 通用产品定义与本批执行范围

按交接 v1.1 的 F-GENERIC-001 / R-GENERIC-001～006 实现：设计系统是设计知识与作业指导的结构化形式，模板是可加工的原始输入，Skill 是作业方法或子流程，插件是独立资产的能力组合，工作流组织具体执行。现有类型和公开字段保持原名，避免概念澄清破坏已发布引用。

`generic_assets.py` 新增 `uap-generic-asset/v1` 类型化 Schema，覆盖设计指引、模板底稿、指引型 Skill 和能力包；支持 HTML/PPTX/XLSX/DOCX/TEXT/IMAGE 的格式元信息，不要求非 Web 规范使用 CSS token。模板描述结构、占位字段、可修改区、样例、内置设计、覆盖冲突与兼容性。共同复用现有不可变 Store、依赖闭包、摘要、生命周期及 caller 权限。当前 PPTX/XLSX 等通过明确标记的 Schema/绑定夹具验证，没有安装或验收其模板生成、渲染和格式检查插件；目录登记/发布返回 NOT_INSTALLED 和具体缺失执行器/检查器，不能冒称已生成预览。这与已有办公材料生成接口是不同的能力边界。

`GET /capabilities` 返回 `assetSchemas`，目录返回 formats、assetClass、executionReadiness 和 evidenceStates；控制台支持名称/用途/作品格式过滤。指引型 Skill 的 GUIDANCE_ONLY 不代表工具执行。声明、发布、本次绑定、指引加载、工具执行与检查分别记录。现有连接器、本体和知识机制继续复用，不复制或重建；未检索知识的运行明确 knowledgeSources=[]，不虚构引用来源或规则执行。

同一 `POST /bindings/validate` 兼容原 Web 绑定请求，也支持独立引用，无需安装无关插件：

```json
{
  "references":[{"kind":"skill","id":"design-ia","version":"1"}],
  "consumerRef":"agent:my-agent@1",
  "artifactFormat":"HTML"
}
```

返回 `uap-generic-binding/v1` 固定快照及各资产可执行状态；consumerRef 是绑定用途标签，不是授权。校验不产生模型或工具调用。平台 Agent 配置可通过 assetRefs/原 skills 固定引用这些资产；普通 Engine 在执行前解析依赖并保存快照，加载设计指导/输入时生成 REUSABLE_ASSET_CONTEXT_LOADED / SKILL_INSTRUCTIONS_INJECTED 事件。业务 caller 还须具有对应 assetGrants，Asset 引用和依赖不能扩大其原权限。直接绑定功能 Skill 可以只使用指引；该路径不冒称自动执行 Web 插件内的浏览器工具。Web 全链的工具运行继续由已安装插件产生真实 Span 与工件。

S-GENERIC-001/003/004 以两个 TEST_ONLY Agent 的真实 Engine/Store 绑定和加载事件验证，供应商调用用显式夹具，未冒称新的真实模型验收；S-GENERIC-002 对 HTML/PPTX/XLSX 做 Schema/绑定及不可执行状态测试；S-GENERIC-005 验证授权/媒介拒绝；S-GENERIC-006 与 A01～A10 共同保护旧 Web 协议和产研职责。具体结果见 GENERIC-ACCEPTANCE.json 和回归 XML。

## 2. 实际地址、身份和网络

| 项目 | 当前值 |
|---|---|
| 管理入口 | `https://124.221.210.78:9443/platform/` → 建设工作台 → 设计资产与插件 |
| 新 API 基址 | `https://124.221.210.78:9443/platform/api/open/v1/design` |
| 管理 API 基址 | `https://124.221.210.78:9443/platform/api/workbench/design`，平台 OIDC 账户鉴权 |
| 旧业务 API | `https://124.221.210.78:9443/api/open/v1`，维持原入口及 caller |
| 新 caller | `product-design`，仅本批资产目录、插件执行和工件下载 |
| 新 token 文件 | `D:/CodexRuntime/yitong-universal-agent-platform/private/design-plugin-20261105/business-token.txt` |
| 新 token 权限 | `assets:read`、`workflows:execute`、`agent:chat/report`；无管理员权限，无旧 chat Agent 授权 |
| 到期 | 2026-12-05 23:59:00 +08:00 |
| CA | `server/certs/124.221.210.78-product-ca.pem`，SHA256 `b304ead3cd063925b27a7b9f9d21d8f21ce671ba5dbd4ed5357159e0490330a6` |
| 发行目录 | `/opt/yitong-uap/full/releases/20261105T010931773876Z-design-v1` |
| 执行器 | `uap-browser-checker/1.2.0`，完整 SHA256 在实际 binding manifest 内 |

9443、CA 和逻辑 TLS 身份未变，没有新增公网端口要求。新增 broker 仅监听 `127.0.0.1:19449`。浏览器运行在独立、无网络、只读根文件系统、受 CPU/内存限制的 UAP 容器；不挂载 Docker socket、凭据、其他项目文件。生成页面只访问任务内本地静态服务。

模型继续使用平台托管 DeepSeek，实际返回模型标识为 `deepseek-flash`。本批插件 Agent 为 `uap-web-demo-executor`，固定模型资产 `platform-deepseek-flash@2`，沿用原受管凭据和用户授权 HTTPS 直连策略；调用方不接供应商 SDK，也不获得模型密钥。该模型版本提供全量源码所需输出额度，旧 API 的四个 Agent 配置未修改。

同机产研继续通过其已部署的 DIRECT_LOCAL_SERVICE 连接方式访问逻辑 `https://124.221.210.78:9443`，CA 和主机名必须验证。旧 18087 CONNECT 方案不作为当前配置，不重建代理或 VPN。本聊天未修改产研的 9444/9445、源码、数据、验证容器或业务模板。

## 3. 交付资产与版本

以下为默认固定版本，完整 SHA256、内容、依赖、预览 Run/工件在同目录 `DESIGN-ASSET-INVENTORY.json`，以及实际目录接口中。版本内容不会原地修改；生命周期更新不改写已固定内容。

| 类型 | id | version | 内容 |
|---|---|---|---|
| 设计系统 | `uap-enterprise-slate` | `1` | 澄川企业蓝；蓝强调、6px 圆角、12px 表格密度 |
| 设计系统 | `uap-editorial-jade` | `1` | 庭序温润青；纸色背景、青绿强调、14px 圆角、16px 表格密度、系统衬线标题 |
| 设计模板 | `uap-ledger` | `1` | 台账/列表：筛选、分页、详情弹窗 |
| 设计模板 | `uap-form-detail` | `1` | 必填校验、保存详情、合成状态流转 |
| 设计模板 | `uap-kanban` | `1` | 看板：创建、搜索、状态推进、指标 |
| 功能 Skill | `design-ia` | `1` | 输入整理和页面信息架构 |
| 功能 Skill | `design-tokens` | `1` | 固定 token 与设计契约 |
| 功能 Skill | `demo-interactions` | `1` | 台账、表单、详情、合成状态交互 |
| 功能 Skill | `demo-static` | `1` | 静态源码、资源完整性与语法检查 |
| 功能 Skill | `demo-browser` | `1` | 实际渲染、DOM、交互及截图 |
| 功能 Skill | `demo-package` | `1` | ZIP、报告和工件封存 |
| 插件 | `uap-web-demo` | `1` | 默认完整开发流程；依赖上述六个 Skill 固定版本 |

`uap-enterprise-slate@2` 是 A05 新版发布验证版本，默认继续绑定 v1；`uap-editorial-jade@2` 是显式停用的生命周期故障验证版本，不用于新执行。它们没有覆盖 v1。

本批是平台自编模板和 CSS，不含导入的 OpenDesign 代码、品牌标识、图片或字体文件。字体为系统栈，不需要浏览器下载。上述模板使用合成数据，属于通用设计布局；产研审核的完整业务 Demo 模板、bank-business 预设继续由产研维护。

每次绑定快照包含所有直接/间接资产的 ID、版本、内容摘要和内容，项目覆盖项，以及已安装工具契约和执行器文件摘要。`designOverrides` 当前只允许 `density=comfortable|compact`，不能设置权限、模型、外链、命令或输出 Schema。

## 4. 实际新接口

路径相对新 API 基址，Bearer 使用上述独立业务 token。服务端按 caller 的 `assetGrants` 过滤目录、版本详情、预览组合、运行和工件；自然语言提到资产名称不产生授权。

| 方法/路径 | 权限与行为 |
|---|---|
| `GET /capabilities` | `assets:read`；当前目录、可用插件、工具契约、模型/浏览器执行就绪状态和修复规则 |
| `GET /assets` | `assets:read`；有权使用的资产版本及生命周期 |
| `GET /assets/{kind}/{id}/{version}` | `assets:read`；明确版本、完整内容、摘要、依赖及真实预览描述符 |
| `GET /assets/{kind}/{id}/{version}/previews` | `assets:read`；实际浏览器预览 Run 和工件，仅返回有权访问的设计组合 |
| `POST /bindings/validate` | `assets:read`；固定依赖和覆盖项，无模型调用；返回 binding manifest |
| `POST /workflows/execute` | `workflows:execute`；稳定 requestId，HTTP 202 返回原 runId/Location |
| `GET /runs/{runId}` | `workflows:execute`；仅同 caller 原运行，状态/阶段/节点、固定快照、质量及工件 |
| `POST /runs/{runId}/cancel` | `workflows:execute`；取消原任务，清理未确认则保持 UNKNOWN |
| `GET /artifacts/{artifactId}` | `agent:chat/report`；原件下载，校验归属、大小和摘要；JSON 也保持字节原样 |
| `GET /openapi.json` | `assets:read`；当前实际 OpenAPI，含执行请求 Schema、错误、鉴权及限额 |

项目内 OpenAPI 文件：`server/openapi-design-v1.json`。实际版本详情和目录样例：`server/DESIGN-ASSET-INVENTORY.json`。

执行请求示例：

```json
{
  "requestId": "product-project-123-revision-3-demo-1",
  "projectRef": "product-project-123",
  "requirementRevision": 3,
  "workflowRef": {"id":"uap-web-demo","version":"1"},
  "designSystemRef": {"id":"uap-enterprise-slate","version":"1"},
  "designTemplateRef": {"id":"uap-ledger","version":"1"},
  "designOverrides": {"density":"comfortable"},
  "input": {"requirement":"客户资料核对台账；合成数据；支持搜索、分页、详情。","existingDemoArtifactRef":null},
  "repairPolicy": {"owner":"platform","total":1,"used":0}
}
```

`version` 使用正整数字符串，拒绝 `latest`。可附加 `sha256` 要求服务端比对。后续项目迭代引用本项目、同 caller 的原 `answer.json` artifactId，传入 `existingDemoArtifactRef`，返回仍为全量源码。

202 响应包含 `schemaVersion/runId/taskId/requestId/projectRef/status/phase/inputDigest/bindingManifest/nodes/queryUrl/reportFiles`。终态额外包含 `result.demo`（严格旧三字段）、`result.qualityStatus`、`result.repairBudget`。`nodes` 返回实际 spanId、callId、阶段和状态；模型节点返回实际模型标识和服务商 usage，不返回凭据或内部推理。

`queryUrl`、工件 `downloadUrl` 带实际 `/platform/` 部署前缀，直接相对逻辑 origin 解析。勿将它们错误拼接到旧根 `/api/open/v1`。

```python
from pathlib import Path
import hashlib, httpx

origin = "https://124.221.210.78:9443"
base = origin + "/platform/api/open/v1/design"
token = Path("D:/CodexRuntime/yitong-universal-agent-platform/private/design-plugin-20261105/business-token.txt").read_text().strip()
ca = "E:/屹通/项目/通用智能体平台/server/certs/124.221.210.78-product-ca.pem"
with httpx.Client(verify=ca, trust_env=False, timeout=20,
                  headers={"Authorization":"Bearer " + token}) as client:
    directory = client.get(base + "/assets"); directory.raise_for_status()
    # 将上面的 JSON 作为 payload；稳定 requestId 由产研数据库先保存。
    response = client.post(base + "/workflows/execute", json=payload)
    response.raise_for_status()
    run = response.json()  # 保存 runId；超时/202 后只 GET 原编号。
    result = client.get(origin + run["queryUrl"])
    result.raise_for_status()
    record = result.json()
    # 终态后遍历 reportFiles；示例只展示摘要核对，不再次生成。
    for descriptor in record["reportFiles"]:
        downloaded = client.get(origin + descriptor["downloadUrl"])
        downloaded.raise_for_status()
        assert len(downloaded.content) == descriptor["bytes"]
        assert hashlib.sha256(downloaded.content).hexdigest() == descriptor["sha256"]
```

上例为逻辑 HTTPS 调用，保留产研已有的同机回环拨号适配，不在代码中取消 CA/主机名校验。真实请求/响应样例也保存在 D 盘证据目录 `live/*-submission.json`，其中不含 token 值。

主要错误：401 无效/过期 token；403 缺 capability；404 无权或不存在资产/运行/工件；409 请求号冲突、摘要变化、禁止新用版本、依赖冲突；422 非法覆盖项、Schema 或不兼容契约。平台调用/持久化故障以 503 或原 Run 的 `error.code` 表示。跨 caller 的资源返回 404，避免泄漏存在性。

限额：需求 30000 字符；旧 answer 100000 字符；最多 40 个静态文件、3～15 条 smokeSteps，必须包含结果断言；默认每次生成最多 2 次模型调用、平台总修复最多 1 轮。实际浏览器单任务最长 75 秒，浏览器并发 1、插件执行并发 2。无自动 TTL 删除；工件保留遵循平台留存与归档策略，token 到期不改变原运行身份，也不授予续签权限。

## 5. 修复、UNKNOWN 与兼容

同 caller 的相同 requestId 与规范 JSON 输入返回相同原运行；输入或显式绑定变化返回 409。重试网络或拉取工件不重新发模型请求。UNKNOWN 不提升为成功，客户端只续查/续取原件；当前不承诺强制中断后重新发起模型自动恢复。

默认 `repairPolicy.owner=platform,total=1,used=0`，产研应关闭其旧自动修复循环。平台格式纠正与设计/功能修复共享这一轮；每次报告包含 `usedByCaller/platformFormatOrDesignRepairs/remaining`，并返回 `clientAutoRepairAllowed=false`。若迁移期仍由产研掌握修复，明确传 owner=caller；本插件不会再内嵌模型修复。不得将两边各一次叠加成两轮。

原 `/agent/chat`、`/agent/chat/stream` 继续严格使用 agent/question/conversationId，不将新字段塞进旧问答请求。原 Demo answer 仍为 summary/files/smokeSteps、禁止额外顶层属性；需求 answer 仍为 requirement/summary。设计契约、资产清单、绑定 manifest、质量报告和截图分别通过工件或新版本结果返回。

旧 `product-studio` caller、四个旧文本/材料 Agent 和媒体接口未修改。A09 本批实际执行了独立 QA caller 的授权自查、严格输入拒绝、四个可用资产和部署 Schema 比对及媒体能力查询；没有重复付费执行旧四个 Agent 或图片/转写。它们既有真实运行证据保持在原交接中，不能说成本批重新验收。产研已有图片/PCM WAV 接线不是缺口，本批不回退。

产研需后续接线：新增资产选择器、绑定校验、新插件提交/原运行轮询、版本快照与证据拉取；停止把本地 Skill 指引作为新增插件权限来源。将 `result.demo` 交现有源码版本、最终浏览器验证、预览/下载和模板审核链。新接口客户端已验证不等于产研 UI 已接通。

## 6. 实际验收及证据边界

| 编号 | 状态 | 实际证据与范围 |
|---|---|---|
| A01 | PASS | 两套默认系统、三模板、六 Skill、一插件已发布；控制台 11 项交互；六组实际预览 |
| A02 | PASS | 相同 uap-ledger@1 分别绑定两套系统；真实 tokens/截图/组件密度不同，关键交互通过；不承诺随机模型内容逐字相同 |
| A03 | PASS | 四个成功真实 DeepSeek 运行覆盖台账双风格、表单/详情和看板；实际浏览器、交互、绑定和报告可下载 |
| A04 | PASS | TEST_ONLY 生成器注入 1900px 溢出及遮挡，实际浏览器定位元素和区域；共享一轮预算修复后通过，非真实模型修复声明 |
| A05 | PASS | 发布 Slate v2 后显式 v1 内容和摘要不变；封存包按实际摘要复用，不承诺模型重生成逐字相同 |
| A06 | PASS | 无权资产、他方预览/运行/工件、非法覆盖、不兼容契约、停用新用版本均拒绝；目录也过滤组合元数据 |
| A07 | PASS | 四个真实请求重复提交返回原 runId，输入变化 409；UNKNOWN/模型超时为 TEST_ONLY 夹具，仅查原编号，无嵌套重发 |
| A08 | PASS | 185 份实际工件逐份下载核验 runId/bytes/SHA256；篡改/缺失为独立 TEST_ONLY 原件夹具，明确拒绝 |
| A09 | PASS（兼容范围） | 当前旧协议/资产/Schema/媒体查询和回归通过；旧四 Agent 重新生成与媒体付费操作本批 NOT_RUN |
| A10 | PASS（已结束运行） | UAP Worker/broker 重启后目录、固定绑定、原运行及文件稳定；55 个受保护容器及业务网关摘要不变；不等于其他业务全回归 |

四个成功真实生成运行：

| 场景 | runId |
|---|---|
| 企业蓝台账 | `run_470035f593c747f8a8b5a981aab74126` |
| 温润青台账 | `run_27852cfc015b441badc5730a8c45ed4e` |
| 表单/详情 | `run_df1262e5b0aa459199ca88565ad2ec47` |
| 看板 | `run_f47db90f2c994f13b548ffb36248c97f` |

最初蓝台账 `run_d95c47ebd74f49fb842ece53fbc912e2` 因 smokeSteps 参数错误，在一轮预算耗尽后 FAILED，原件与模型响应保留。后续是显式新的验收请求，没有把失败 Run 改为成功。checker 升级后的补充验证使用新检查 Run 关联原源码，不重新调用模型或重开原终态。

真实模型仅用于业务生成，测试夹具、实际浏览器和人工视觉观察分别标注。没有虚构“美观分数”；模型审美自评为 NOT_RUN。仍未覆盖移动端、任意后端代码执行、生产负载/完整恢复、强制中断中的模型结果恢复；它们不作为本批前置条件。

最终回归：Worker/MVP 合计 611 通过、14 子测试通过、1 环境跳过；Core 280 通过；Studio 76 通过并完成类型检查及生产构建。单个 JUnit 元数据兼容警告及已有前端主包体积警告保留于日志，未屏蔽失败。S-GENERIC 的两个直接 Agent 使用 TEST_ONLY 模型回执、真实持久化和指引加载，运行保持 PARTIAL，原因是未实际执行工具；不将指引注入冒称工具完成。插件真实模型和浏览器结果仍按上表独立验收。

## 7. OpenDesign 核验与选择性吸收

实际仓库：`nexu-io/open-design`；固定 commit `e7a18df64d0e5e1161903e93bb5a302229dbeb96`，提交日期 2026-11-04 09:38:24 UTC。本批于 2026-11-05 获取 tree 与选定 blob，逐文件摘要见 `OPENDESIGN-SOURCE-REVIEW.json`。仓库 LICENSE 为 Apache-2.0，SHA256 `9d95806a26532623360eb84bb17d298f394b55ef73fb4c0796d99b4319b2b0da`。

| 实际参考位置 | 吸收思想 | 本平台落点与边界 |
|---|---|---|
| design-systems/README.md、agentic/manifest.json | manifest、设计文案、tokens、组件和预览分层 | 固定版本设计资产；模板与系统独立绑定 |
| packages/contracts/src/design-systems/token-schema.ts | token 需有结构约束，不能只给自然语言名称 | token Schema、覆盖项校验、实际应用测量 |
| packages/contracts/src/plugins/manifest.ts | 插件声明输入、依赖与阶段 | 已安装插件工作流资产及工具契约；不复用其模型/运行时 |
| apps/daemon/src/plugins/pipeline-runner.ts | 固定应用快照、阶段运行器、事件 | 复用 UAP Run/Span 与一轮修复，不照搬迭代评分规则 |
| apps/daemon/src/design-systems/preview.ts | 预览是实际包与版本的效果 | 真实 Chromium 截图及原件摘要 |
| apps/daemon/src/artifacts/manifest.ts | 工件来源、路径和一致性 | 沿用 UAP 原运行及 SHA256/bytes 登记 |

agentic/source/evidence.md 明确其为 curated fixture 回填，不能把该文件当作第三方品牌的最新来源爬取证明。仓库目录/许可证不自动证明其中每张图片、品牌组件或字体的具体使用权。本批没有导入这些第三方资产或复制源码；自编资产的来源清单明确标为 project-authored，不冒称 OpenDesign 资产授权已全面审完。

## 8. 交付状态与归档

无需用户补充关键输入，产研负责人可按本说明开始接线。完整实际结果以同目录 `DESIGN-PLUGIN-DELIVERY.json` 与 D 盘 `ACCEPTANCE-A01-A10.json/FINAL-HANDOFF.json` 为准。

平台管理界面用于平台管理员，业务 token 不得交浏览器，也不替代登录账户。原 token 轮换、到期与管理员操作沿既有平台规则。产研负责人需把新 token 以其受限部署配置接入，不能从本文复制 token 值。

Z 盘当前不可用，正式归档目标 `Z:/屹通/项目/通用智能体平台/20261105-设计资产与Demo插件`；源码、失败和原件在本地及云端保留，不把未完成归档标为成功。活动浏览器任务目录、模型响应、构建依赖和回退包仍有本次验证/复现引用，未作广泛清理。

### 发布封存与回退

本次初始激活的备份为 `/opt/yitong-uap/full/shared/private/design-upgrades/20261105T011200Z`，包含原 Core/Worker unit、原网关 compose、full.env 及在线 SQLite 备份。封存回执 `RELEASE-SEAL.json` 另外记录最终源文件摘要、实际运行模块/构建产物和最终在线快照；完整平台未改动的 Semantic、DSH、Temporal worker 及专用中间件继续复用其现有运行版本。

应用回退只恢复上述 UAP 自身 unit、环境和自身网关挂载，重启相应 UAP 服务；浏览器 broker 单独停用。当前变更是附加资产/表，应用回退时保留当前数据库和原工件，不用上线前数据库覆盖新增运行。数据库恢复属于单独的恢复操作，须保留恢复点之后记录并核验目标；没有执行恢复演练，不将备份文件存在当成恢复通过。不得重启全局 Docker、其他业务服务或恢复其他项目数据。

证据索引：`ACCEPTANCE-A01-A10.json`、`GENERIC-ACCEPTANCE.json`、`FINAL-ARTIFACTS-VERIFIED.json`、`REGRESSION-FINAL.json`、`A10-FINAL-SHARED-HOST.json`、`STORAGE-RECEIPT.json` 和 `FINAL-HANDOFF.json` 均位于上述 D 盘任务目录；源码版对应交接及实际 OpenAPI 保存在本目录。
