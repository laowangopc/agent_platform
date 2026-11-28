# 通用智能体平台项目约定

- 2026-11-28 当前状态见 [docs/CURRENT.md](docs/CURRENT.md)（当前发行、入口、版本、已知缺口）。2026-11-03～11-22 按日期记录的发布与交接条目已原样归档到 [docs/history/AGENTS-历史条目-20261103至20261122.md](docs/history/AGENTS-历史条目-20261103至20261122.md)；其中的约束继续有效，以原文为准，新旧条目冲突时以较新的为准。下面只保留仍在使用的长期约定原文。

- 2026-11-22 目录调整：`server/` 已整体移到 `legacy/`（只读归档，Python 包名 `legacy`）；下文历史条目中的 `server/...` 路径按此对应到 `legacy/...`，线上主机发行目录布局不变。银行扩展已拆为 `platform/core-banking`，标准 Core 镜像不带，部署用 `--banking` 选用。

- 2026-11-08 图文操作手册：操作手册不得只交付纯文字或缺少相对图片的Markdown。1.3版固定35张当前云端界面，图注区分真实空目录和未保存示例；PDF与离线HTML内嵌图片，ZIP包含原文及图片。手册、图片、PDF摘要不匹配时前端构建拒绝；维护指南按原实际步骤同步。实际发布、浏览器、PDF及微信发送以`D:/CodexRuntime/yitong-universal-agent-platform/manual-illustrated-20261108/FINAL-HANDOFF.json`为准；截图不是模型或业务执行证明。

- 2026-11-08 操作手册同步：产品菜单、表单、操作和帮助发生变化时，同步维护`platform/docs/操作手册-业务人员与平台管理员.md`，不能只更新DESIGN或交接记录。原文是线上阅读与下载唯一来源，由`studio/manualPlugin.mjs`随完整前端构建生成；`manualSections.mjs`为两个工作台所有固定入口绑定章节，缺章构建失败。原1.1版本按原字节保存在`platform/docs/history/`；本次实际文档/浏览器/服务保护及发布结果以`D:/CodexRuntime/yitong-universal-agent-platform/manual-refresh-20261108/FINAL-HANDOFF.json`为准，不把文档自查当成独立用户或业务验收。

- 2026-11-06 整体体验规则以用户最新决定为准：示例、用途和格式从字段问号按需查看，禁止常驻示例段落或示例占位值。两工作台及内嵌配置使用客户工作名称和中文主界面；技术编号、原资源名称与协议值保持，必要细节按需查看。公共 `FieldHelp`、`pageHelp.ts`、`experience-system.css` 及内嵌样式统一帮助、步骤、视觉和反馈，减少动效偏好沿用。规范以 `platform/studio/DESIGN.md` 当前版为准；交接 `server/双工作台整体体验优化-20261106.md`；实际发布与证据 `D:/CodexRuntime/yitong-universal-agent-platform/enterprise-experience-20261106/FINAL-HANDOFF.json`。参考图不是业务事实，也不是可点击页面；保留原路由、权限、模型执行边界、失败记录和回退路径。身份主题与后台执行器不因本轮静态界面升级而改动。

本目录是用户于 2026-11-03 指定的项目工作根目录。本聊天后续读取、开发、验证和交付以此目录为入口，继承 E:/屹通/AGENTS.md 及用户全局约定。

- 目标：构建用户自己的通用智能体平台，驱动业务 Agent，并提供方便复现、诊断和比对的测试联调能力。
- 用户已选择首个联调对象：通用测试 Agent，先打通模型、工具调用和运行记录。
- 直接续用 platform/ 中的现有实现；SOURCE-MANIFEST.json 和 SOURCE-DELIVERY.md 是导入基线，保留原内容，不将历史测试记录视为本机验证。
- 本项目修订通过 SOURCE-REVISION.json 记录受影响文件及摘要；原文件备份和失败复现分别保留。修订清单不是正式发布门禁，也不替代测试回执。
- platform/ 是当前项目内的产品源码；tools/ 和 examples/ 是本项目的开发联调入口。原源码中旧机器的路径、发布门禁和身份服务约定需要逐项适配，不能通过伪造门禁或历史回执启动。
- 活动环境、依赖、数据库、日志及临时输出在 D:/CodexRuntime/yitong-universal-agent-platform/。共享下载缓存复用 D:/CodexRuntime/_shared-cache/uv/；可写运行环境使用复制安装。
- 首个测试闭环使用明确标记的 TEST_ONLY 模拟模型、本机 HTTP 工具和真实持久化记录；与真实模型、真实业务接入、完整平台启动及业务验收分别报告。
- 真实模型配置只使用用户为本项目指定的服务和密钥，不搜索或复用其他项目凭据；密钥不进入源码、示例、控制台输出或可分享证据。
- 用户已于 2026-11-03 指定 DeepSeek Flash；当前配置使用 deepseek-flash，服务和密钥文件引用在 D 盘私密配置中。公开示例不含密钥，模型标识和参数须按官方当前文档及实际服务响应核验。
- generic-agent 指定真实 DeepSeek；generic-self-test 是明确标记的本机 TEST_ONLY 模型，只验证接口链路。不得用后者冒充真实模型出网验证。
- 业务规则和客户数据通过独立领域资产、Agent、Skill 和连接接入；不把某一银行或业务判断固化到通用内核。
- 正式成果按全局约定归档到 Z: 对应项目目录；Z: 不可用时保留本地成果和证据，明确记录归档待完成。
- 2026-11-04 用户改选聊天 `01a1a40a-f1bb-7133-af20-3ac6f4ab9b1a` 的 `124.221.210.78`，明确“当前的中间件服务尽量复用，但不要改动业务服务”。新目标的最新事实与约束见 `server/SHARED-HOST-DEPLOYMENT.json` 和 `server/中间件复用与业务保护.md`；已使用新安装包独立部署 UAP，并经 SSH 隧道和严格 TLS 取得在线验证；公网 9443 直连、企业 DNS、模型代理及正式业务验收仍待完成。此目标不运行旧机 r2/r3 升级脚本。
- 新目标复用现有 Docker/Compose 服务、systemd 和系统 Python；使用平台独立依赖目录。Caddy 只复用已缓存镜像到平台专用实例，当前不改已有 Caddy 配置、容器端口和证书。业务所属 PostgreSQL/Redis 不当作共享池，当前 SQLite MVP 不迁移到它们，不读取其业务凭据。现有业务容器、镜像版本、网络、卷、数据库、账户、证书与启动方式均保持原样；不重启 Docker、不做全局清理或升级。变更范围仅可包含新增 UAP 资源。平台已独立部署，32 项 API 与 10 项 TEST_ONLY 新业务原件交付检查通过；不能冒称公网通路、真实模型或正式业务已验收。

入口见 [README.md](E:/屹通/项目/通用智能体平台/README.md)。
