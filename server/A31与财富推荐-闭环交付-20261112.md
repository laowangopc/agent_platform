# A31、D12 与 D17 云端闭环交付

日期：2026-11-12。范围：通用智能体平台云端本体来源、银行工具契约、推荐域包及真实执行验收。本次用户要求已完成；未修改银行统一数据服务、产研平台或其他业务服务。技术联调通过不等于真实银行审批或业务验收。

## 实际生效配置

| 对象 | 当前值 |
| --- | --- |
| 平台入口 | `https://124.221.210.78:9443/platform/` |
| 管理入口 | `https://124.221.210.78:9443/platform/#/studio`，建设工作台 → 运行交付 → 任务与成果 |
| API 基址 | `https://124.221.210.78:9443/platform/api` |
| TLS CA | [124.221.210.78-product-ca.pem](E:/屹通/项目/通用智能体平台/server/certs/124.221.210.78-product-ca.pem)，本次 API 验收使用严格 CA 校验 |
| 银行根地址 | `https://bank-acdata-api-angxthygbv.cn-hangzhou.fcapp.run/api/data/v1`，由平台云服务器直连 |
| 本体来源 | `wealth-loan@1.0.3`，最新来源指针已切换；固定 1.0.0、1.0.2 及历史运行保留 |
| 本体原件 SHA256 | `75cecff867cdd640dcb6e23c7cfca24c683bdfd01ff89985b5d4a4784cdc508d`，656839 bytes |
| 本体平台摘要 | `ade23de74776a5f5eca1aca0d46a3290e2bef32e61bd4b4e3a2a656c62335aef` |
| 工具包 | `bank-data-tools-source-1.2.1`，79 项定义，原 1.2.0 保留 |
| 工具定义来源 | 原交接目录 [bank-data.openapi.json](E:/屹通/demo/澄川银行/交付/银行数据服务接入交接-20261112/bank-data.openapi.json)，原始 SHA256 `706dfd3c0dfdf40bc0c70be74de629ad7a88c5972b7dfaa87e9ffbe92b7d8f9f` |
| 银行线上契约 | 1.2.1，84 个路径；与交接文件仅 `servers` 不同，去除该字段后的规范 JSON 摘要为 `993ce682f393d165929d90ccd3000c5727eb4b3b3dab0125ab423993e75aacce` |
| 推荐域包 | `wealth-loan-recommendation-runtime@1.2.0`，已发布并部署到 `yitong-live`，部署修订 4 |
| Agent / Skill | `wealth-loan-recommender` / `recommend-products`；Skill 源包 `product-recommendation@v1.0.1`，按用户指定 `E:/屹通/tools/skill-creator` 更新并验证 |
| 实际模型 | 平台管理的 `platform-deepseek-flash`，实际供应商响应模型为 `deepseek-flash`；配置版本不冒充供应商固定模型版本 |
| 授权 | 仍仅 `P3401000002`，客户授权到期 `2026-12-11T00:49:22.641Z`；未签发或暴露新密钥 |
| 云端版本资源 | `/opt/yitong-uap/full/resources/wealth-loan-a31-closure-20261112` |
| 当前运行模型文件 | 上述目录的 `runtime/model.json`，SHA256 `09e0eb7b5919930acf19b4aaff42c74e7763e9bbf1daf2aed83db153d6a7db5c` |
| 当前工具目录 | 上述目录的 `bank-data-tools-1.2.1/operations.json` |

本体原件 88 个文件成员、87 项清单摘要已逐项验证并在云端回读。70 个本体文件共 7665282 bytes 按原字节进入现有 8MB 导入门禁；辅助 OpenAPI 单独保留，完整原 ZIP 没有裁剪。本体 JSON 来源在来源管理中仍标记 `DRAFT`；可执行性由已发布的固定版本推荐域包及实际执行器提供，不把来源登记状态描述成完整 OWL 本体发布。

40 棵条件树、132 个原子的结构化表达式与前版一致。源包的静态实例不作为当前银行事实灌入；本次运行通过银行取数形成带版本的事实快照，再使用现有 Jena 类型投影及 SPARQL 查询候选。未宣称将源包全部自定义 JSON 转成完整 OWL 推理。

## A31：平台服务器实际验证

采用银行 `financial_suitability_ok`、`evaluation_mode=BANK_DIRECT_RESULT`，平台读取 `value.type=boolean / value.boolean_value`，没有在平台重写银行财务公式。精确绑定客户、产品、份额、渠道、业务阶段、购买阶段、本次金额及其他已提供上下文；不取 `/checks` 总状态冒充 A31。

| 场景 | 本次金额（元） | A31 状态 | 类型化结果 |
| --- | ---: | --- | --- |
| 正常金额 | 10000 | PASS | true |
| 等于本客户场景容量 | 240000 | PASS | true |
| 超过边界一分 | 240000.01 | FAIL | false |
| 缺本次金额 | 未提供 | UNKNOWN | unknown，不补 0 或 true |

正常、边界和超额请求对应不同评估记录。12 条引用按具体实体 ID 和版本回读匹配；方法正文下载 SHA256 与登记值一致；评估记录保存实际输入、计算过程、方法、适用范围和有效期。记录最多有效 15 分钟，报告封存的是当次结果，不宣称保存后的瞬时资格永久有效。

方法文档 `bank-document:policies:financial-payment-capacity-a31-v1`，方法标识 `A31_SCENARIO_NET_PAYMENT_CAPACITY_V1`。24 万元是授权客户的项目场景财务评估容量，不是所有客户的监管阈值。`TEST_ONLY_BANK_RECORDS`、`SCENARIO_ONLY`、`official_original:false`、`bank_verified:false` 及 `businessApproval:false` 原样保留。

完整证据见交付包 `bank-a31/evidence-v2/A31-ACCEPTANCE.json`、方法原文、版本回读及工具记录。

## D12 / D17 与实际运行

D12 为源规则 R61 的财务支付适配组合，引用 A31；D17 为源规则 R66 的理财推荐资格总组合。以下是真实云端执行结果，不是提供方的 105 项静态检查，也不是测试夹具。

| 验证 | 原运行 ID | 执行状态 / 业务状态 | 实际结果 |
| --- | --- | --- | --- |
| 正常金额，确定性 | `90e48ea6-cee9-4b41-a9dc-6ade9ed55619` | COMPLETED / RECOMMENDED | 50 候选；A31、D12 各 50 真；D17：22 真、23 假、5 未知；返回 3 项 |
| 正常金额，真实模型 | `e2e8d9a8-3e23-4ffb-b4a2-1c71508adb8e` | COMPLETED / RECOMMENDED | 同上；实际 DeepSeek 意图解析和叙述共 2 次响应，保留供应商响应 ID |
| 超额，确定性 | `7014a87c-c126-47cb-85ac-363c1078bf89` | PARTIAL / NEED_DATA | A31、D12、D17 各 50 假，返回 0 项；来源目录完整性为 PARTIAL，因此不扩大宣称全市场 NO_MATCH |
| 多轮首轮，真实模型 | `9f5cba3f-b008-4f60-a15a-1dd75be1666b` | PARTIAL / NEED_INPUT | 正确识别 5 万元、90 天以内；补问本金偏好和购买阶段；没有执行取数或 SHACL 引擎检查 |
| 同会话补充，真实模型 | `c11fe118-db8d-42f7-bf79-15013cea0f45` | PARTIAL / NEED_DATA | 保留金额、90 天、接受波动和首次购买；A31/D12 各 50 真；期限等资料不足，返回 0 项 |
| 贷款回归 | `c674243d-42ef-406e-a80f-d9ad43c06560` | COMPLETED / RECOMMENDED | 5 候选，1 项推荐，SHACL 实际检查 1 个目标；贷款走 D27，不套用理财 D12/D17 |

首轮资源权限失败运行 `26de8213-ae54-43ee-a29c-d4b2a0cf12da` 保持 FAILED，未覆盖、删除或冒充同一运行恢复。修复仅针对本次新资源目录：root 所有，平台服务组只读。已用真实服务账号验证可读，再发起新的确定性运行。首次验收脚本把类型化布尔误当裸布尔、读取启动瞬时进程环境的失败也保留在本次证据中；均不修改银行结果或弱化断言。

### 真实模型返回的三项索引

| 顺序 | 产品 ID / 份额 ID | 得分 |
| --- | --- | ---: |
| 1 | PN19000100_A | 69 |
| 2 | PNHY240370_C | 69 |
| 3 | PNHY250098_B | 69 |

得分来自固定域包 `wealth-loan-ranking@1.0.0` 的 `wealth-source-ranking@1.0.0`，配置 SHA256 `8a34c52e4a796026884b599ada59410c494ae24a4db5732dd908104dbbee636e`。当前规则为基础分 50、文件依据 15、风险余量贡献 4；不是模型主观打分，不代表已验证收益率最高。收益/期限/营销示例策略仍未灰度启用。

每次执行分别保存：Skill 指引加载摘要与 `guidanceLoaded`；四个工具的实际执行记录、回执、输入摘要和结果。顺序是 `bank.recommend.prepare` → `semantic.shacl.validate` → `strategy.rank` → `recommendation.deliver`。正常金额 SHACL 实际检查 22 个目标；超额和缺必要信息时是未适用或未执行，零目标不计为通过。

真实模型主运行工件 ID 为 `4f3fa659-d57e-4eef-ae7c-98c333153699`。原始 HTTP 下载文件的 SHA256 和 bytes 在 `ORIGINAL-HTTP-DOWNLOADS.json`；排版后的 JSON 摘要另外记录，不与原 HTTP 字节摘要混用。D12、D17 的逐产品真值、原子来源、条件树轨迹在每个运行的 `D12-D17-traces.json` 与完整原证据中。

## 接线及原运行查询

继续使用已有平台身份和客户绑定。调用者不能提交客户 ID、银行密钥、任意 URL 或覆盖事实；银行应用认证只由服务器处理。

```http
GET /platform/api/banking/capabilities
POST /platform/api/banking/sessions
Content-Type: application/json
Authorization: Bearer <现有平台身份凭据>

{"clientSessionId":"业务系统生成的唯一会话编号","mode":"wealth"}
```

```http
POST /platform/api/banking/sessions/<sessionId>/messages
Content-Type: application/json
Authorization: Bearer <现有平台身份凭据>

{
  "clientRequestId":"本会话唯一请求编号",
  "expectedRevision":1,
  "executionMode":"model",
  "message":"理财咨询，5万元，首次购买，接受本金波动，最晚用款日2027年12月31日。",
  "intent":{}
}
```

`expectedRevision` 必须取创建或查询返回的实际修订值，不固定照抄示例 1。业务意愿应来自本次客户确认；示例不能当作真实客户事实。首次响应后，只查询 `GET /platform/api/banking/runs/<runId>`；报告为 `GET /platform/api/artifacts/<artifactId>`，证据为 `GET /platform/api/artifacts/<artifactId>/evidence`，原运行是 `GET /platform/api/runs/<runId>`。认证、角色和客户范围按已有权限校验。

超时或未知只续查原运行；不能更换请求编号重复生成。相同请求编号与相同请求体的幂等回读已逐运行验证。旧本体 1.0.2 的两条 A31 缺口运行和贷款成功运行也已通过原接口回读，不因新版本改写旧结论。旧版本重新执行需要对应版本模型及执行配置；本次不声称所有历史域包或旧策略试验包可在新全局模型绑定下直接重跑。

工具定义和版本目录继续通过平台资产注册接口查询：`GET /platform/api/registry/assets`；新工具包 ID 为 `bank-data-tools-source-1.2.1`，每个工具版本资产 ID 为原工具 ID 加 `-1.2.1`。79 项输入/输出共 158 份独立 Schema 已校验，本次不宣称 79 个操作全部真实调用验收。

## 验证范围与保留差异

- 新版原件清单、云端文件和平台导入字节比对通过；最新版本来源指针、已发布域包和实际 Worker 目录均回读。
- 现有银行连接器、规则执行、推荐门禁、意图解析和排序专项回归 60 项通过。执行代码没有变化，因此本次未重复前批全量 Core/Worker 回归；新版资产另由上述实际云端业务链验证。
- 浏览器真实登录 → 任务与成果 → 原运行 → 报告 → 结论与证据 → 下载证据，6 项检查通过，无运行时错误；下载内容与 API 原证据一致。Browser 插件不可用，使用本机已安装 Playwright 与 Edge。截图在交付包 `browser/`。浏览器检查不替代银行验收。
- 5 个正常金额候选的决定性未知均为 A21 风险等级映射依据缺失或失效；A31 不再是其缺口。90 天条件的多轮场景另有 30 个候选缺少可判断的本次期限资料，保留未知而不凑卡片。
- 模型自然语言摘要使用现有有限上下文，仍出现“通用 ruleDecisions 为空、需查看原始工具证据”的描述；这不表示领域 D12/D17 没有执行。其真实真值位于独立工具结果和轨迹文件，本次没有改写通用摘要投影。
- 目前来源目录完整性仍为 PARTIAL；确认结果仅在已核验候选中成立，不代表覆盖全部在售产品。正式银行制度、客户正式财务评估、生产适当性认定和购买/贷款审批不在本次验收范围。

## 部署与回退

本次为版本资产及配置更新，现有完整平台发行继续运行，平台 Core 和语义服务未重启。仅推荐 Worker 和 Temporal Worker 为加载新工具路径重启；未改业务数据库结构或其他服务代码。55 个非 UAP 容器身份和 5 份业务网关配置与任务前一致；平台 Core PID 及银行凭据 SHA256 保持。当前 Worker 源码仍是完整发行 `20261112T043552632384Z-product-recommendation-v1`。

受限回退备份在服务器 `/opt/yitong-uap/full/shared/a31-closure-20261112/rollback/profile-before.json`，不含本次新发凭据。必要回退时先确认无活动运行，通过平台部署接口将推荐包切回原 1.1.1（读取当前部署修订再提交），恢复此 profile，移除本次新增的两份 `zzzzzzzzzzzz-a31-assets-v103.conf`，然后仅重载 systemd 并重启这两个 Worker。本体最新来源指针的前版备份是 `/opt/yitong-uap/full/resources/wealth-loan-current-before-v103.json`；固定版本、旧工具和旧源码目录均保留。本次未实际执行回退，也没有删除任何历史本体或运行证据。

实现及复现入口：[a31_closure.py](E:/屹通/项目/通用智能体平台/tools/a31_closure.py)。构建工具 Schema 时使用已有 Worker venv，避免临时安装依赖。完整交接和封存清单见 [交付目录](E:/屹通/项目/通用智能体平台/server/交付/A31与财富推荐-20261112)；运行目录为 `D:/CodexRuntime/yitong-universal-agent-platform/a31-closure-20261112`。Z 盘当前不可用，本地与云端交付均需真实回读后记完成，长期归档状态保留 `PENDING_Z_UNAVAILABLE`。
