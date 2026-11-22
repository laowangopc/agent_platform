# 通用智能体平台项目约定

- 2026-11-22 目录调整：`server/` 已整体移到 `legacy/`（只读归档，Python 包名 `legacy`）；下文历史条目中的 `server/...` 路径按此对应到 `legacy/...`，线上主机发行目录布局不变。银行扩展已拆为 `platform/core-banking`，标准 Core 镜像不带，部署用 `--banking` 选用。

- 2026-11-08 图文操作手册：操作手册不得只交付纯文字或缺少相对图片的Markdown。1.3版固定35张当前云端界面，图注区分真实空目录和未保存示例；PDF与离线HTML内嵌图片，ZIP包含原文及图片。手册、图片、PDF摘要不匹配时前端构建拒绝；维护指南按原实际步骤同步。实际发布、浏览器、PDF及微信发送以`D:/CodexRuntime/yitong-universal-agent-platform/manual-illustrated-20261108/FINAL-HANDOFF.json`为准；截图不是模型或业务执行证明。


- 2026-11-08 操作手册同步：产品菜单、表单、操作和帮助发生变化时，同步维护`platform/docs/操作手册-业务人员与平台管理员.md`，不能只更新DESIGN或交接记录。原文是线上阅读与下载唯一来源，由`studio/manualPlugin.mjs`随完整前端构建生成；`manualSections.mjs`为两个工作台所有固定入口绑定章节，缺章构建失败。原1.1版本按原字节保存在`platform/docs/history/`；本次实际文档/浏览器/服务保护及发布结果以`D:/CodexRuntime/yitong-universal-agent-platform/manual-refresh-20261108/FINAL-HANDOFF.json`为准，不把文档自查当成独立用户或业务验收。


- 2026-11-08 全局组件一致性：`studio/designSystem.mjs`为Ant Design、普通控件及内嵌Shadow DOM唯一公共参数来源，适配`component-system.css`与内嵌样式。普通40/紧凑32/手机44px；颜色、选中/悬停/错误焦点、弹窗、表格与状态统一，中文按钮不自动插空格，同范围刷新仅一处。160前端、127候选浏览器检查通过；实际整套Studio发行、线上复核与归档以`D:/CodexRuntime/yitong-universal-agent-platform/component-consistency-20261108/FINAL-HANDOFF.json`为准。模型/真实业务写入0；交接`server/全局组件一致性-20261108.md`。


- 2026-11-08 会话分区空状态：会话列表为空时“继续对话/处理进度/记忆笔记”保持可点击，显示新建会话引导，不再用灰色禁用控件隐藏下一步。真实认证浏览器检查通过，模型调用/业务写入0，其他业务服务不变。交接 `server/会话分区空状态修复-20261108.md`，证据 `D:/CodexRuntime/yitong-universal-agent-platform/session-tabs-20261108/FINAL-HANDOFF.json`。


- 2026-11-08 运行记录标题与摘要：工作空间首页不再把缺少 `title` 的平台运行统一显示为“工作任务”。从真实运行记录的 `kind`、`result.summary`、`status`、`sourceMode` 和短运行编号生成可区分标题与摘要；详情仍查询原运行。实际 `/data/runs` 首页检查通过，上一版编辑器分型发行作为回退基线保留；本次不调用模型、不写业务数据，55其他业务容器、6后台unit与身份保持。交接 `server/运行记录标题与摘要修复-20261108.md`，证据 `D:/CodexRuntime/yitong-universal-agent-platform/run-records-20261108/FINAL-HANDOFF.json`。

- 2026-11-08 全部配置编辑器分型：Studio 44 个 `JsonEditor` 入口全部声明为契约表单、结构化条目列表、业务字段表单、明确自定义值或技术源码入口；原来31个隐式通用键值入口不再默认生成文本框。页面查询、字段映射、规则常量、验收用例、制作文档/PPT/流程图、本体文件和Schema均按真实字段结构编辑；自定义值新增前先选类型，unknown/null/false/zero和草稿原值保持。实际发行 `20261107T174957256691Z-workspace-focus-v1`，修订 `20261108-typed-editors-v1`；157项前端自动化、224项线上浏览器/接口检查通过，真实业务写入/模型调用0；55其他业务容器、6后台unit与身份保持。交接 `server/全部配置编辑器分型-20261108.md`，证据 `D:/CodexRuntime/yitong-universal-agent-platform/typed-editors-20261108/FINAL-HANDOFF.json`，云端/Z以最终回执为准。

- 2026-11-08 权限与执行检查专用表单：对象policy与动作policy禁止使用任意键值新增代替专用配置。`ObjectPolicyForm/ActionPolicyForm/policyFormModel`按当前Core/Worker契约提供角色、已有字段限制、状态流转与检查条件。未配置、显式空角色拒绝、指定角色分别保留；选角色未完成阻止保存；未知/异常原值在源码保留并提示，不删除、转换或扩权。自由映射称“添加配置项”，与业务字段定义区分；null/否/零与源码草稿保持。整套Studio实际发行 `20261107T165705537879Z-workspace-focus-v1`，修订 `20261108-policy-forms-v1`，152前端及213线上浏览器/GET检查通过。真实认证与GET、浏览器TEST_ONLY保存夹具分别留证，真实业务写入/模型0；55其他容器、6后台unit与身份保持。交接 `server/权限与检查专用表单-20261108.md`，证据 `D:/CodexRuntime/yitong-universal-agent-platform/policy-forms-20261108/FINAL-HANDOFF.json`，云端/Z以最终回执为准。

- 2026-11-08 表单默认值：真实缺省值必须回显，示例不能代替默认；原保存值/否/零/空值优先。配置编辑采用只读投影，业务输入的显示、校验、提交共用解析；只读/遮蔽字段不得补造事实，嵌套对象与列表沿用只读约束。Worker预算由安全白名单快照生成并在激活前比对；原生执行区分新建预设与执行器缺省。整套Studio实际发行 `20261107T162822479019Z-workspace-focus-v1`，源码修订 `20261108-form-defaults-v2`；144前端、182线上浏览器/接口检查通过，业务保存为TEST_ONLY浏览器夹具，真实业务写入/模型调用0。55其他业务容器、6后台unit与身份保持；前一已验证发行与失败证据保留。交接 `server/表单默认值回显-20261108.md`，最终证据 `D:/CodexRuntime/yitong-universal-agent-platform/form-defaults-20261107/FINAL-HANDOFF.json`；云端与Z盘归档以最终收据为准。

- 2026-11-07 文本域与示例问题：多行输入在公共填写/Schema详情/动态业务表单/应用维护/内嵌配置中独占一行，不能与短输入并排半宽。`TextListEditor`统一创建与维护的 `businessApp.samplePrompts`，它是自由文本列表而非字典；新增空项、逐项增删、每页10条，换行/顺序/源码值保持，不静默拆分或去重。异常列表类型保留并走原源码修正门禁。此配置及接口输出不证明业务端快捷提问已接线。整套Studio发行 `20261107T150214750628Z-workspace-focus-v1`；133前端、27线上专项、63同类表单及45创建/14真实只读回归通过；业务写入/模型调用0，原后端/55其他业务容器/6unit保持。交接 `server/文本域布局与示例问题-20261107.md`，最终证据 `D:/CodexRuntime/yitong-universal-agent-platform/textarea-prompts-20261107/FINAL-HANDOFF.json`，云端/Z以最终封存收据为准。

- 2026-11-07 同类表单统一：`EditorModal flow`通过14套 `formFlows` 稳定配置覆盖复杂创建/编辑的基础、依赖、内容与最后核对；短表单保持直接填写并沿用公共必填、条件/格式、错误定位与单飞校验。`formFlowLayout`按稳定key重新组织原控件，不能把错误反馈插入当成重建源码草稿。材料来源二选一、用户身份成对、日程业务Schema及指标计算字段按真实条件校验，不增加业务授权/默认值；0/false有效，数值越界不静默夹取。核对摘要不输出秘密值，已发布指标保持只读。内嵌静态 `worker/integration_mvp/web/forms.js`仅改模型地址/编号基础展示、引用必填与隐藏错误展开，运行执行器未变。实际整套Studio发行 `20261107T142934691116Z-workspace-focus-v1`；133前端、78同类表单、45前批创建回归、14真实只读检查通过。53声明的梳理不等于所有历史分支实际验收；浏览器成功/拒绝及依赖数据夹具与真实GET分别记录，模型/业务写入0。55其他业务容器与6后台unit保持。交接 `server/同类表单统一优化-20261107.md`，最终证据 `D:/CodexRuntime/yitong-universal-agent-platform/form-consistency-20261107/FINAL-HANDOFF.json`，云端/Z封存以最终收据为准。

- 2026-11-07 分步创建：新建应用改为“基本信息→使用入口→填写项目→核对创建”，三个真实必填（名称/编号/版本）集中第一步；每步校验、未来步不可跳，返回修改后前进重检，只有末步能创建。源码先检查再核对，条件必填自动展开，原定义与未知字段保持，提交单飞且失败不自动重试。已有应用维护继续分区；前批四分区创建属于历史。`FormWizard/PackageCreateModal/packageWizardModel`实现，避免在输入捕获阶段清除错误导致首次受控输入被旧值覆盖。实际整套Studio发行 `20261107T131535030020Z-workspace-focus-v1`；126前端、45线上专项与14真实GET回归通过；创建成功/409为浏览器隔离夹具（真实业务写入/模型调用0），不能混作真实数据库验收。55业务容器、6后台unit与身份保持；交接 `server/分步创建与必填校验-20261107.md`，最终证据 `D:/CodexRuntime/yitong-universal-agent-platform/create-wizard-20261107/FINAL-HANDOFF.json`，云端与Z归档以最终收据为准。

- 2026-11-07 表单层级专项：新建应用按“基本信息/使用入口/填写项目/高级设置”分区，一次一类配置。业务Schema必须用 `SchemaDefinitionForm/schemaEditorModel`，不能将properties当任意字符串键值编辑；共用SchemaFields与工作技能输入输出同源。字段列表分页10项，详情一次一项；名称/类型/必填集中，说明与接口校验按需展开。表单/源码往返保留分区、当前填写项与展开状态；未完成编号不得静默离开，隐藏错误通过 `uap-reveal-editor` 定位所在分区。未知配置/否/零/组合规则保留，不自动修复原异常。实际整套Studio发行 `20261107T124457445383Z-workspace-focus-v1`，122前端、47线上专项与14真实GET回归通过；55业务容器和6后台unit保持，业务写入/模型调用0。交接 `server/表单分区与填写项编辑-20261107.md`，证据 `D:/CodexRuntime/yitong-universal-agent-platform/field-hierarchy-20261107/FINAL-HANDOFF.json`；云端和Z归档以最终收据为准。下条“版本与使用入口在更多设置”属前批，当前以四分区为准。

- 2026-11-07 表单精简：模式切换统一编辑区顶部右侧；新建应用内嵌设置用 `JsonFormFields`，禁止再套第二组模式切换或按当前模式的DOM有无改变对齐。字段保留必填星号与按需问号，去掉重复“可选/必填”、常驻默认操作、泛化参考提示和重复配置计数；恢复默认在问号内主动触发，不能静默清空未配置/否/零/未知字段。共用 `structured-editor-modal` 中部滚动、标题与操作始终可达。实际静态发行 `20261107T120636851345Z-workspace-focus-v1`，116前端测试和51项线上浏览器检查通过；只更新UAP网关静态挂载，55其他业务容器与6后台unit保持，无业务写入/模型调用。交接 `server/表单精简与编辑切换修复-20261107.md`，最终证据 `D:/CodexRuntime/yitong-universal-agent-platform/form-focus-20261107/FINAL-HANDOFF.json`；本次Z盘恢复，归档状态以该收据为准，不沿用前轮未挂载结论。

- 2026-11-07 刷新入口去重：工作台标题栏与模块不能各自重复显示同范围“刷新”。当前 `PageRefreshProvider/usePageRefresh/PageRefreshButton` 将实际当前模块/可见子分区读取绑定到标题栏，模块独立使用时保留原入口；禁止通过重挂载丢弃草稿/筛选。忙碌时单飞禁用、可访问名固定，历史保留规则dirty沿用禁用门禁，详情“刷新进度”等独立作用保留。实际Studio发行 `20261107T114205786535Z-workspace-focus-v1`，只更新UAP静态网关，07日登录主题与后台/身份不重启；116前端、78线上浏览器夹具及14真实GET复核通过，55业务容器和6后台unit保持。交接 `server/双工作台刷新入口去重-20261107.md`、证据 `D:/CodexRuntime/yitong-universal-agent-platform/refresh-controls-20261107/FINAL-HANDOFF.json`。会话失败/草稿/延迟是明确浏览器TEST_ONLY夹具，真实只读API另记；模型/业务写入0，Z归档待挂载。

- 2026-11-07 登录控件专项：语言消息统一 `locale_zh-CN=简体中文`、`locale_en=English`，`login-controls-v1.css` 仅隐藏Edge原生密码显隐，保留继承的Keycloak按钮/ARIA/键盘行为。实际主题发行 `20261107T021735489921Z-login-controls-v1`，只切换本平台Keycloak主题挂载；Studio仍为GitHub增量r2，后台/网关不改。77项真实中英/三屏宽检查、12项实际登录回归通过；其他59容器和6项unit、账号/凭据/角色/客户端不变。交接 `server/登录页语言与密码按钮修复-20261107.md`，证据 `D:/CodexRuntime/yitong-universal-agent-platform/login-controls-20261107/FINAL-HANDOFF.json`；发布前夹具、早于就绪的失败探测与实际上线验证分别保留。新独立CSS可正常刷新获取；Z归档待挂载。

- 2026-11-06 GitHub增量去重：用户要求继续全网/GitHub收集，禁止与今天资源重复。已扩充18个仓库的固定commit调研，仅新增6项ghx资产（3项受控工具Skill、1项评测用例方法、1个XLSX底稿、1份数据契约知识），均平台版本1；原188创作资源版本及全部原资产行经发布前SQLite与在线逐行核对未变化。最终发行 `20261106T114630759746Z-curated-resources-v1`，增量工具运行时 `runtime/github-incremental-20261106-r2` 只读复用原curated基础，不重复安装或复制今天PPT/清鉴输入。实际交接 `server/GitHub增量资源-去重与云端交接-20261106.md`，资源 `resources/github-incremental-20261106/`，证据 `D:/CodexRuntime/yitong-universal-agent-platform/github-incremental-20261106/FINAL-HANDOFF.json`。实际2个DeepSeek作业、纯工具正反例/PARTIAL及原Excel长行问题和修正Run分开保留。promptfoo只是方法未跑CLI，OWASP及其他候选未安装；静态axe检查不宣称全WCAG/交互/人工或业务验收。其他55容器与4项受保护服务不改，Z归档待挂载。

- 2026-11-06 精选资源与清鉴模板：实际发行 `20261106T102045667109Z-curated-resources-v1`，整套 Studio/Worker/Core 已更新。37 Skill、1 规范、8 模板、2 按需包按固定版本治理；19 个真实技术验收 Run、191 份原件分别留证，9 个文字模型作业与一次图片模型调用不混同纯工具或夹具。Core 仅补固定原件下载与流式响应安全头竞态处理；身份、原 API、其他 55 个容器及 4 项受保护服务保持。PPT/PDF/流程图/清鉴为有界受控制作；OpenSpec 只选用方法与隔离 CLI 校验，Figma 缺目标文件/专用凭据、未连通且无写入。来源包 `resources/curated-20261106/`，交接 `server/精选资源与清鉴模板-云端交接-20261106.md`，实际验收与清理 `D:/CodexRuntime/yitong-universal-agent-platform/resource-absorption-20261106/FINAL-HANDOFF.json`。原失败记录和来源许可保留；不因登记、方法输出、原生对象或生成成功宣称全 Office、审美或生产业务验收。Z 归档仍待挂载。

- 2026-11-06 长页面体验：当前任务分区使用 `PageSections`，首次访问挂载，切换保留草稿、页码与各自滚动位置。两工作台统一内容区滚动；应用、任务、资源维护和连接发现使用独立详情层，保留原权限、修订和未保存确认。实际静态发行与测试见 `D:/CodexRuntime/yitong-universal-agent-platform/page-layers-20261106/FINAL-HANDOFF.json`，不能将任务中说明作为已上线证明。本批只更新整套 Studio 静态资源；Core/Worker、身份与其他业务服务沿用上一批已验证发行。

- 2026-11-06 整体体验规则以用户最新决定为准：示例、用途和格式从字段问号按需查看，禁止常驻示例段落或示例占位值。两工作台及内嵌配置使用客户工作名称和中文主界面；技术编号、原资源名称与协议值保持，必要细节按需查看。公共 `FieldHelp`、`pageHelp.ts`、`experience-system.css` 及内嵌样式统一帮助、步骤、视觉和反馈，减少动效偏好沿用。规范以 `platform/studio/DESIGN.md` 当前版为准；交接 `server/双工作台整体体验优化-20261106.md`；实际发布与证据 `D:/CodexRuntime/yitong-universal-agent-platform/enterprise-experience-20261106/FINAL-HANDOFF.json`。参考图不是业务事实，也不是可点击页面；保留原路由、权限、模型执行边界、失败记录和回退路径。身份主题与后台执行器不因本轮静态界面升级而改动。

- 2026-11-06 填写引导与分层：结构化配置按实际契约补齐未配置的常用字段，默认基础设置，低频项进入高级设置。公共 `FieldLabel` 和 `formGuidance.ts` 提供目的、格式与示例；示例不自动写入。业务 Schema 用 `description`、`examples`、`x-ui-level` 显示引导，必填优先可见，折叠保留输入。内嵌执行表单同步调整静态界面，不改 Worker 执行器。交接 `server/填写引导与基础高级分层-20261106.md`，实际状态和验收以 `D:/CodexRuntime/yitong-universal-agent-platform/form-guidance-20261106/FINAL-HANDOFF.json` 为准。不能将有表单、有示例或资源登记说成模型／工具已执行；已有语言正文、权限和版本门禁保持。

- 2026-11-06 配置双模式：新建／导入领域包默认基本信息表单，公共 JSON 配置提供表单／源码同值编辑、嵌套对象与混合列表、新增字段和无效源码保存门禁；设计资产仍创建新草稿。`WorkspaceNavigationView.tsx` 是导航组件，`workspaceNavigation.ts` 保留稳定路由配置，避免 Windows 同名模块解析冲突。交接 `server/表单与源码双模式编辑-20261106.md`；实际构建、浏览器夹具、真实独立草稿存取、静态发行和受保护服务证据以 `D:/CodexRuntime/yitong-universal-agent-platform/form-source-editor-20261106/FINAL-HANDOFF.json` 为准。语言正文保持专用编辑，不能宣称任意源码均已可视化；本轮不调用模型或修改其他业务。不得将早期浏览器定位或静态资源映射失败计入通过项。

- 2026-11-05 通用资源v1.1：本轮用户定义为Skill作业方法、连接器接入、本体语义、知识依据、设计规范约束、模板原始输入、工作流执行组织、插件能力封装。稳定kind与v1路径保留；新增固定 `knowledge` 参考记录和受限 `resourceRefs`，按格式/模板兼容/覆盖及caller权限前置校验。已导入38份GitHub适配资产及8张知识表916条记录，共46项；不是任意插件安装或所有媒介已可执行。直接Harness指引任务和Web真实执行分别留证；原首个Web检索排名缺口、修正与新验收Run保留。交接 `server/通用资源与能力-v1.1-接入说明-20261105.md`，证据 `D:/CodexRuntime/yitong-universal-agent-platform/generic-capabilities-20261105/FINAL-HANDOFF.json`；发行 `20261105T122557589486Z-generic-capabilities-v1` 更新自身Worker和Studio，不改产研服务、Core/身份或其他业务。原业务caller不改，独立product-design仅扩展已发布资源授权。非Web模板执行器、产研接线与正式业务验收分别报告；Z不可用本地/云端保存不阻碍交付。

- 2026-11-05 布局与顶栏：用户要求减少旁白与首页右侧空白、统一两个工作台右上角。当前通用控件 `WorkspaceHeaderActions`，顺序为指南、工作台切换、账户，退出在账户菜单、刷新在页面标题行；手机同序。概览和应用目录流式宽度，首页最多四项并优先有数据的列表，说明按需打开。UI发行 `20261105T070922095161Z-workspace-focus-v1`，只更新网关静态挂载；身份主题仍为登录恢复发行、业务后台不重启。交接 `server/双工作台布局与顶栏-20261105.md`，证据 `D:/CodexRuntime/yitong-universal-agent-platform/workspace-chrome-20261105/FINAL-HANDOFF.json`；历史封存不覆盖，Z归档待挂载。

- 2026-11-05 登录会话恢复：Cookie缺失/失效页通过明确服务端消息判断，回固定同源 `/platform/?reauth=1`，重新发起Code+S256 PKCE并显示登录表单；同页签一分钟最多自动恢复一次，持续失败/存储禁用保留手动入口，不复用旧授权码或重放业务写入。工作台 `uap-auth-expired` 同样重新登录。源码 `20261105T063126322198Z-login-recovery-v1` 只替换Studio和本平台主题，原Keycloak用户/角色/客户端和业务后台保持。交接 `server/登录会话恢复修复-20261105.md`，最终证据 `D:/CodexRuntime/yitong-universal-agent-platform/login-recovery-20261105/FINAL-HANDOFF.json`；旧已封存目录不可覆盖，Z归档待挂载。

- 2026-11-05 加载反馈补充发行：最终UI源 /opt/yitong-uap/full/releases/20261105T060946482704Z-workspace-focus-v1，最终证据 `D:/CodexRuntime/yitong-universal-agent-platform/information-architecture-20261105-r2/FINAL-HANDOFF.json`。设计资产首次读取、失败、真实空结果分开显示；当前目录重取不创建运行。首轮双工作台封存发行及证据保留。仅更新Studio静态挂载，不重启后台或身份。

- 2026-11-05 双工作台信息架构：用户明确“两个平台”指业务工作台与建设工作台。当前导航与页面约定见 `platform/studio/DESIGN.md`，交接 `server/双工作台信息架构-20261105.md`，实际验收 `D:/CodexRuntime/yitong-universal-agent-platform/information-architecture-20261105/FINAL-HANDOFF.json`。建设24个原入口归6组，业务10个原入口归3组，先按原角色过滤再搜索；草稿与原报告状态不能因分层丢失。UI发行 `20261105T054033205490Z-workspace-focus-v1` 仅挂载整套Studio；身份主题仍来自上一轮统一登录，后台源码不切换、不重启，其他业务禁止修改。真实服务读取与浏览器内存TEST_ONLY夹具分别报告；Z归档待挂载。

- 2026-11-05 统一登录入口：用户要求登录页与首页合并，已通过 Studio 自动授权入口和 Keycloak `uap-unified-v1` 主题实现，入口仍 `/platform/`；普通访问无中间“账户登录”点击，已有SSO自动恢复，失败/退出可重试。不得改为SPA收集密码、开放password grant或取消PKCE。源码 `platform/identity/themes/uap-unified-v1` 和 Studio auth/App，UI发行 `20261105T050732673008Z-unified-login-v1`；Core/Worker/DSH/旧API仍用前轮后台发行，不能据UI路径认为后台已切换。交接 `server/统一登录首页-20261105.md`、`D:/CodexRuntime/yitong-universal-agent-platform/unified-login-20261105/FINAL-HANDOFF.json`。默认admin和原用户ID/角色保持，其他业务禁止修改；23项实际浏览器/语言键盘检查、79项前端测试，Z归档待挂载。

- 2026-11-05 最新续接：用户指定初始登录名 admin，口令已在本轮受限配置设置；同一 Keycloak 用户ID及角色/项目归属保留，master/其他业务账户不变。旧四个产研 Agent 已迁入 Harness：research@4、requirements@5、demo@5、materials@3；原 `/api/open/v1` 和caller/token/严格输出保持。当前发行 `20261105T043142381374Z-harness-v1`，实际交接 `server/平台续接-账号与旧Agent迁移-20261105.md`、`D:/CodexRuntime/yitong-universal-agent-platform/platform-followup-20261105/FINAL-HANDOFF.json`。下文“旧四 Agent 未迁移”是前轮历史。账户密码不写入源码/公开交接；登录引用保持 private/full-platform-12422121078/platform-login.json。非Web模板、产研新增接线、外部知识嵌入与完整灾备/容量分开验收；SQLite隔离恢复不代表全栈恢复。其他业务不得修改。

- 2026-11-05 用户正式选择并冻结分层方案 `FRZ-UAP-20261105-001 v1.0`：`docs/技术方案冻结-Harness分层执行架构-20261105-v1.0.md`。平台统一治理；Super-agent 维持项目协调；新 Web 插件/直接 Skill 使用 Harness 原生 Registry/AgentLoop/工具，确定性检查继续复用 Python/浏览器。改造续接 `server/Harness分层改造-上线与接入交接-20261105.md` 和 `D:/CodexRuntime/yitong-universal-agent-platform/harness-unification-20261105/`。新默认 `uap-web-demo@2`，显式 v1 和旧四 Agent 保持兼容，不声称已全量迁移。供应商凭据不进入 Harness；总修复一轮，主运行模型/工具计数持久化，UNKNOWN 只续查，不自动重发或换执行器。原发布、失败与中断记录保持不可改写。只更新 UAP 自身，产研新增接线、非 Web 执行器、生产恢复和 Z 归档分开报告。

- 2026-11-05 最新：设计资产与 Web Demo 插件已部署于整站 `https://124.221.210.78:9443/platform/`，新业务基址 `/platform/api/open/v1/design`；实际发布与 A01～A10、S-GENERIC-001～006 以 `server/设计资产与Demo开发插件-产研接入说明.md`、`server/DESIGN-PLUGIN-DELIVERY.json` 及 `D:/CodexRuntime/yitong-universal-agent-platform/design-assets-demo-plugin-20261105/FINAL-HANDOFF.json` 为准。四个真实 DeepSeek 生成样例与实际 Chromium/交互证据可查；TEST_ONLY 故障/通用 Schema 夹具及模型审美自评 NOT_RUN 分开。原 answer 严格三字段、已发布版本不可覆盖、未知/下载失败只续查原件；总格式与设计修复一轮。通用资产支持媒介元信息和独立固定引用，PPTX/XLSX 等本批没有新增模板执行器。仅操作 UAP 自身 Core/Studio/Worker 与隔离浏览器 broker，其他 55 个受保护容器/业务网关配置保留；未修改产研源码、服务、业务库或业务模板。新增产研插件接线及 Z 正式归档待完成，不能冒称已完成。下文为历史记录，不按旧网络/媒体状态重做已接线能力。

- 2026-11-04 完整平台上线：用户已明确授权开发后整套发布，当前整站入口 `https://124.221.210.78:9443/platform/`，根地址重定向到整站；Core API `/platform/api`，OIDC `/identity/realms/uap`。Core/Studio/Worker/Semantic、Temporal worker、独立 PostgreSQL/Keycloak/OPA/MinIO、Super-agent Engine 与 DSH Team 均实际部署，非 API-only。最新交接见 `server/完整平台上线与项目协作-20261104.md` 与 `D:/CodexRuntime/yitong-universal-agent-platform/full-platform-20261104/REAL-MODEL-ACCEPTANCE.json`；最终清单以同目录 FINAL-HANDOFF.json/ACCEPTANCE.json 为准。四段真实 DeepSeek Team 技术联调通过，产物和历史 Run 真实可查；输入是合成项目任务，不是银行生产数据或业务验收。npm 实际 0.2.2-alpha.3 仍为 experimental Team/spawn_teammate，不能使用旧 Git 快照的新包名描述实际运行。DSH 只挂 Team 与受控文件工具，无 shell/Git/浏览器；独立复核绑定文件 SHA256。普通任务依赖在执行成功后放行，业务验收另记；重试/集中答复均新 Run，旧记录不覆写。原 API、产研及两项银行 TEST_ONLY 实例维持既有路径，不能把新全栈配置覆盖到旧 current。新资源只在 `/opt/yitong-uap/full` 与 `yitong-uap-full-*`，不操作其他业务。知识嵌入服务、真实 Git/CI/合入及正式恢复/容量等范围仍单列，Z 归档待完成。


- 2026-11-04 页面整体优化续接：当前UAP API发行版 `20261104T105109563778Z-product-r1`，功能验收沿用下文媒体/材料记录，新增界面验收见 `D:/CodexRuntime/yitong-universal-agent-platform/ui-refinement-20261104/ACCEPTANCE.json`。界面规范 `server/web/DESIGN.md`，独立外壳样式在server/web，分组导航/搜索/引导在platform/worker/integration_mvp/web/experience.js；仅features.standaloneShell开启独立侧栏，嵌入式Studio不重复外壳。Vite workbenchPlugin必须保留experience.js装配。展示改动不改变模型、授权或业务完成条件；调用方默认只显示当前版本、可显式展开历史。浏览器本地44项+线上16项+嵌入式兼容通过；当前无Browser插件，使用已有Playwright/Edge。无内置生图工具，本次未调用其他供应商生成设计稿，不冒称生图设计一致性验证。Z归档继续待完成。

- 2026-11-04 15:27 CST最新续接入口：`server/产研接入与硅基流动扩展-20261104.md`、`D:/CodexRuntime/yitong-universal-agent-platform/siliconflow/FINAL-HANDOFF.json`。当前UAP API发行版 `20261104T071949146496Z-product-r1`；图片模型 `siliconflow-image-com@1`、音频 `siliconflow-audio-cn@1` 已真实调用并下载校验，媒体模型引用存现有SQLite workspace policy。供应商密钥只通过管理接口加密入库；服务器无新增SiliconFlow明文Key文件。保留ProtectSystem=strict，只更新UAP API，不重启网关、产研或银行服务。产研当前同机9444，Word/PPTX/HTML真实UI闭环通过；图片/平台转写UI尚未接线，不因本地存在适配器方法而当成已交付。下文旧76/74、尚未上云、附加材料不可用等为历史，不据其重新探测或部署。公司模板、图片型幻灯片/专用信息图、银承缺事实及Z归档继续保留缺口。

- 2026-11-04 DSH/Super-agent项目协作融合仅输出Draft设计：`DEEPSEEK-HARNESS-SUPER-AGENT-PROJECT-COLLABORATION-DESIGN-20261104.md`。上游固定源码快照见 `D:/CodexRuntime/yitong-universal-agent-platform/dsh-superagent-integration-20261104/UPSTREAM-SOURCES.json`。未安装 npm 包、未部署 DSH/Super-agent、未改云端服务；当前云端依然只是UAP Agent API和TEST_ONLY实例，Core/Studio/Semantic/项目任务适配未部署。禁止将方案或源码能力说成已接通/验收。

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
- 用户于同日要求部署到聊天 01a19b5e-1572-7721-9654-784560dddf96 指定的 192.168.0.76，并明确“先部署服务，模型出网稍后处理”。本轮服务器目标是当前 Agent 执行与接入 API；完整 Studio/Core/Semantic 未纳入已完成声明。部署状态和续接检查点见 SERVER-DEPLOYMENT.json。
- generic-agent 指定真实 DeepSeek；generic-self-test 是明确标记的本机 TEST_ONLY 模型，只验证接口链路。不得用后者冒充真实模型出网验证。
- 2026-11-03至11-04按用户要求补充MVP缺口：先记录差异再实施，原需求和原资产保留。服务器上次核验为 `20261103T155606Z-r3`；2026-11-04 01:57至02:23 CST SSH 22 不可达，8443/8088 最近在 02:17 探测也不可达。r3.1 `20261103T175457Z-r3.1` 已本机打包，尚未上传；该条是旧机历史；用户于2026-11-04后续明确192.168.0.76已停用且数据已清除，禁止据此重试旧机升级或恢复。升级前会备份平台及业务 SQLite 数据库，不重复首装或覆盖旧运行。
- 业务规则和客户数据通过独立领域资产、Agent、Skill 和连接接入；不把某一银行或业务判断固化到通用内核。
- 正式成果按全局约定归档到 Z: 对应项目目录；Z: 不可用时保留本地成果和证据，明确记录归档待完成。
- 2026-11-04 用户改选聊天 `01a1a40a-f1bb-7133-af20-3ac6f4ab9b1a` 的 `124.221.210.78`，明确“当前的中间件服务尽量复用，但不要改动业务服务”。新目标的最新事实与约束见 `server/SHARED-HOST-DEPLOYMENT.json` 和 `server/中间件复用与业务保护.md`；已使用新安装包独立部署 UAP，并经 SSH 隧道和严格 TLS 取得在线验证；公网 9443 直连、企业 DNS、模型代理及正式业务验收仍待完成。此目标不运行旧机 r2/r3 升级脚本。
- 新目标复用现有 Docker/Compose 服务、systemd 和系统 Python；使用平台独立依赖目录。Caddy 只复用已缓存镜像到平台专用实例，当前不改已有 Caddy 配置、容器端口和证书。业务所属 PostgreSQL/Redis 不当作共享池，当前 SQLite MVP 不迁移到它们，不读取其业务凭据。现有业务容器、镜像版本、网络、卷、数据库、账户、证书与启动方式均保持原样；不重启 Docker、不做全局清理或升级。变更范围仅可包含新增 UAP 资源。平台已独立部署，32 项 API 与 10 项 TEST_ONLY 新业务原件交付检查通过；不能冒称公网通路、真实模型或正式业务已验收。

入口见 [README.md](E:/屹通/项目/通用智能体平台/README.md)。

- 当前专用入口为 `https://124.221.210.78:9443`；本机回环 SSH 隧道为 `127.0.0.1:19443`。接入及签发命令见 `server/124.221.210.78-接入说明.md`。当前已准备的 bootstrap 与私密凭据不可重新生成覆盖；新装脚本发现已有平台根目录即拒绝重复首装。首次网关 EPERM 的日志、配置备份及只保留 NET_BIND_SERVICE 的修复回执继续保留；不要改已有业务网关来规避新机网络缺口。

- 2026-11-04产研接入已实施：当前API以独立发行目录运行 `20261104T034335115976Z-product-r1` 的 server.product_app，两项既有业务实例仍用原current，不能用旧升级脚本覆盖。三个真实模型产研Agent及product-studio独立Token/Schema/固定产物运行器按 server/产研平台-接入交接.md 续接；不拿generic取数或TEST_ONLY替代。
- 用户已明确允许124.221.210.78的产研模型直连DeepSeek，仅 product-studio-network 的 explicit-direct-allowlist 生效，保留授权引用和无回退证据。旧银承/业务网络策略不变。用户指定OpenVPN资料仅为本轮直接授权网络核验来源，仍不加入知识索引；本轮新增探测VPN容器已停止，原业务VPN不动。
- 当前公开CA为 server/certs/124.221.210.78-product-ca.pem，已补齐SKI/AKI；本机Python3.14公网严格TLS通过，实际产研机网络仍BLOCKED，交接PARTIAL。不能把本机公网通过写成产研UI已闭环。平台固定输出校验/封存是实际平台编排，Skill指南仅指引加载，不冒充模型自主调用浏览器、图片或文档执行器。

- 2026-11-04用户进一步纠正：产研原192.168.0.76已停用、数据已清除，停止对其探测／联调／部署，不把历史超时继续作为当前待修复项。当前用户称“74服务器”为纯内网，完整地址、源码、数据和部署状态尚未核验；本聊天不操作74，也不假定其为空环境。
- 用户正在考虑产研上云。本聊天仅完成124.221.210.78只读容量复查，资源支持增设当前联调环境的判断；产研云端未部署，端口仅观察未预留，未迁移或删除数据。最新目标变更见 server/PRODUCT-DEPLOYMENT-TARGET.json；产研负责人继续负责代码、版本、数据库、浏览器、预览及模板审核，同机部署不合并业务库。


- 2026-11-04 用户在侧会话明确只清理平台新增的服务器 VPN、代理及复制的凭据。已删除 yitong-uap-product-vpn、yitong-uap-product-proxy、yitong-uap-egress、服务器 /opt/yitong-uap/shared/product-vpn 与本机 private/product-studio-vpn；原 Windows 客户端、公司原始资料、其他业务 VPN 和共享镜像保留。历史 VPN 安装源码／日志仅作复现证据，不得因旧交接中的“已停止”描述自动重建。清理核验见 D:/CodexRuntime/yitong-universal-agent-platform/openvpn-retirement-20261104/evidence/verification.json，Z 归档待完成。
