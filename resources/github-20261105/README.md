# GitHub 通用资源库：调研、适配与使用交接

## 文档元信息

- 日期：2026-11-05（Asia/Shanghai）；版本：20261105.1。
- 编制模式：Create，使用 ai-docs 的来源、产品定义与验证结构。
- 依据：用户本轮要求优先调研 GitHub，尤其 Claude 生态，把高质量公开资源收集用于通用智能体平台。
- 读者：平台产品、资源管理员、Agent 配置和执行器开发人员。
- 状态：首批调研、资源适配与本地隔离验证完成；线上平台未导入本资源包，未执行新供应商模型调用。
- 文件范围：本资源包、独立本地证据与项目调研文档；现有后台、控制台发行版、身份、凭据和产研服务均未改动。

## 业务背景与业务目标

设计规范、模板、Skill、连接器、知识、本体和插件均按通用能力组织。本资源库将公开成果映射到现有平台资产和运行机制，保留来源、固定版本、权限及实际证据。Web Demo 是首个实测场景；其他作品和连接器按类型适配。

这是一批有边界的精选资源，包含 48 个仓库的公开信息和固定 commit。热门程度按本次 GitHub API 的星标快照记录，不代表质量排序或生产保证。选择同时考虑适用性、来源、许可证据、维护状态、依赖成本和可验证性，不承诺穷尽 GitHub。

## 角色定义

| 角色 | 本资源库中的职责 |
|---|---|
| 平台资源管理员 | 核对来源与许可，按现有权限导入、发布、停用和更新资产 |
| Agent 配置人员 | 为具体任务选择少量适用的固定资产及工具，核验依赖与授权 |
| 业务使用者 | 提交任务与输入，按需选择规范或模板，查看成果与反馈 |
| 验证与交付人员 | 检查实际运行及工件证据，分别记录本地、模型与线上状态 |

## 已交付结果

| 项目 | 本次实际结果 |
| --- | --- |
| 仓库目录 | 48 个；每项包含固定 commit、星标观察值、维护时间、许可与采用决策 |
| 已适配来源 | 8 个仓库；具体文件与完整许可证据保存在 SOURCE-LOCK.json 和 upstream/ |
| 平台格式资产 | 38 份：19 个通用作业 Skill、10 套跨媒介主题指引、9 套 Web 主题适配 |
| 设计知识 | 8 张 CSV，共 916 行；已提供按关键词检索的本地工具 |
| 固定源码与许可文件 | 55 个；逐个通过字节数与 SHA256 回读 |
| 平台兼容 | 现有 Store／AssetRegistry 实际导入 38 份资产，固定绑定及三项拒绝验证通过 |
| 浏览器 | Edge／Chromium，1440×900；9 套主题 × 3 类既有布局，27／27 通过 |
| 模型与工具 | 供应商模型调用 0；导入 Skill 的模型上下文注入与自动工具执行 NOT_RUN；本地浏览器实际执行单独记录 |
| 线上与归档 | 线上启用未执行；Z: 未挂载，正式归档待完成 |

## Claude 官方与社区资源的区别

本批采用的是 Anthropic 官方公开 Skill 中许可允许的设计作业方法和 Theme Factory 主题，不将其等同于 Claude 产品完整设计系统或内部运行时。适配后的资源继续由当前平台的模型、Agent 和工具使用。

已按具体目录读取许可证：frontend-design、theme-factory、canvas-design、webapp-testing、web-artifacts-builder、mcp-builder 具有本次固定源码中的 Apache-2.0 文本。docx、pdf、pptx、xlsx 目录使用不同的受限条款，未复制进交付包，未制作衍生资产。品牌规范、字体和图片也没有随同导入。

Impeccable、UI UX Pro Max、Taste 等属于社区资源；分别保留来源和许可，不标为 Anthropic 官方。社区收集站的许可不自动覆盖其引用的品牌资源；所谓 Claude Design 复刻也不作为官方源码或已获完整权利的证明。

## 功能清单与功能规格补充

功能编号：F-RESOURCE-001。关键词：GitHub 资源、Claude Skill、设计系统、通用模板、资源采用、来源锁定。

- R-RESOURCE-001（MUST）：目录记录稳定来源、固定 commit、许可与依赖；已发布资产引用具体文件与摘要，不执行上游一键安装器。
- R-RESOURCE-002（MUST）：区分“发现、原文核验、源文件取得、适配、导入、指引加载、工具执行、结果检查、上线启用”，不得相互替代。
- R-RESOURCE-003（MUST）：复用现有资产版本、授权、模型、运行和工件机制；框架、Claude 特定命令、外部账号和部署动作按现有平台适配，不能随指引自动授权。
- R-RESOURCE-004（MUST）：模板与字体／图片依赖逐项检查；模板预览对应实际版本，组件库或工具库不能直接登记成已可运行的完整模板。
- R-RESOURCE-005（MUST）：更新上游先取得新固定版本与变化证据，再验证兼容性；保留旧绑定和原运行，不自动覆盖、定时更新或引入第二套调度。

| 场景编号 | GIVEN | WHEN | THEN |
| --- | --- | --- | --- |
| S-RESOURCE-001 | 已取得许可与固定文件的设计指引 | 以平台格式校验并导入隔离 Store | 元信息与指引可查，版本和摘要固定，工具执行保持未执行 |
| S-RESOURCE-002 | 同一原生布局与多个外部主题适配 | 实际浏览器渲染并执行关键动作 | 主题值及计算样式匹配，交互通过，截图和检查证据可回读 |
| S-RESOURCE-003 | 无授权资产、错误摘要或不兼容媒介 | 服务端绑定校验 | 实际拒绝，且没有供应商模型请求 |
| S-RESOURCE-004 | 仅找到目录或依赖未适配的工具／模板 | 查询资源状态 | 明确显示候选与缺口，不宣称工具、模板或线上能力已可用 |

## 仓库目录与采用边界

以下星标数为 2026-11-05 本次读取的观察值，会变化。完整 commit 和证据路径以 catalog.json 为准。“远程原文已读／本机原件待取”表示通过 GitHub 原文核对了许可，但本机未取得原始 Git 文件字节；不作为直接导入的来源文件。

| 仓库 | 类别 | 星标快照 | 许可证据 | 采用方式与限制 |
| --- | --- | --- | --- | --- |
| [anthropics/skills](https://github.com/anthropics/skills) | claude-official | 187508 | 见具体文件；分目录混合条款 | 已适配资源包；采用官方 frontend-design、theme-factory、canvas-design、webapp-testing、web-artifacts-builder、mcp-builder 的开放许可部分；四类办公 Skill 按目录受限条款排除。 |
| [anthropics/claude-plugins-official](https://github.com/anthropics/claude-plugins-official) | claude-official | 46162 | Apache-2.0；远程原文已读／本机原件待取 | 候选／原件待取；官方能力包组织与分发参考；外部插件逐项核验，不自动装入 Claude 插件运行时。 |
| [agentskills/agentskills](https://github.com/agentskills/agentskills) | skill-standard | 26953 | Apache-2.0；已取得许可文本 | 适配候选；Skill 规范与跨运行时元信息参考，适配既有平台模型。 |
| [pbakaus/impeccable](https://github.com/pbakaus/impeccable) | design-skill | 103119 | Apache-2.0；已取得许可文本 | 已适配资源包；采用 11 项设计作业方法，保留 Apache 许可和 NOTICE；未导入其全局配置、安装器或委派机制。 |
| [nextlevelbuilder/ui-ux-pro-max-skill](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill) | design-skill | 145357 | MIT；已取得许可文本 | 已适配资源包；采用通用设计选用方法及 8 张开源 CSV；不接入推广、付费版或外部生图后端。 |
| [vercel-labs/agent-skills](https://github.com/vercel-labs/agent-skills) | engineering-skill | 33559 | 见具体文件；Skill 内许可声明 | 适配候选；React、组合模式、Web 指南候选；按 Skill 的 license 声明核验，部署类 Skill 本批不执行。 |
| [obra/superpowers](https://github.com/obra/superpowers) | engineering-skill | 312585 | MIT；已取得许可文本 | 适配候选；工程子流程参考；不覆盖用户现有工作约定，不默认触发计划审批、自动委派或提交。 |
| [Leonxlnx/taste-skill](https://github.com/Leonxlnx/taste-skill) | design-skill | 110199 | MIT；已取得许可文本 | 已适配资源包；采用界面构图方法的项目适配版；保留现有技术栈、媒体供应商及工具边界。 |
| [google-labs-code/design.md](https://github.com/google-labs-code/design.md) | design-knowledge | 28730 | Apache-2.0；已取得许可文本 | 适配候选；设计知识组织参考；品牌、字体和示例资产需单项来源核验。 |
| [nexu-io/open-design](https://github.com/nexu-io/open-design) | design-workflow | 105997 | Apache-2.0；已取得许可文本 | 适配候选；新增调研快照单列；保留先前任务固定版本与证据，不以本快照替换已发布资产。 |
| [shadcn-ui/ui](https://github.com/shadcn-ui/ui) | design-system | 127389 | MIT；已取得许可文本 | 已适配资源包；采用固定 Slate HSL 语义色并转换 HEX；React 组件仅收集参考，未作为静态运行依赖安装。 |
| [radix-ui/themes](https://github.com/radix-ui/themes) | design-system | 8815 | MIT；已取得许可文本 | 适配候选；完整主题与组件用法候选；本批实际色彩来源单独固定为 radix-ui/colors。 |
| [radix-ui/colors](https://github.com/radix-ui/colors) | design-tokens | 1731 | MIT；已取得许可文本 | 已适配资源包；采用固定浅色阶并显式映射两套 Web 主题，实际渲染已验。 |
| [radix-ui/primitives](https://github.com/radix-ui/primitives) | design-components | 19470 | MIT；已取得许可文本 | 适配候选；交互语义与可访问性组件候选；不把原语库当成完整视觉设计系统。 |
| [ant-design/ant-design](https://github.com/ant-design/ant-design) | design-system | 100082 | MIT；已取得许可文本 | 已适配资源包；采用种子色与字号到平台契约的适配；未宣称实现全部 Ant Design 组件。 |
| [microsoft/fluentui](https://github.com/microsoft/fluentui) | design-system | 20390 | NOASSERTION；已取得许可文本 | 适配候选；企业设计体系候选；实际使用时继续区分代码、文档、图标与商标许可。 |
| [carbon-design-system/carbon](https://github.com/carbon-design-system/carbon) | design-system | 9603 | Apache-2.0；已取得许可文本 | 适配候选；企业组件、密度与状态规则候选；依赖需在平台构建阶段固定。 |
| [adobe/react-spectrum](https://github.com/adobe/react-spectrum) | design-system | 16011 | Apache-2.0；已取得许可文本 | 适配候选；组件可访问性与设计规范候选；品牌及字体分别核验。 |
| [mantinedev/mantine](https://github.com/mantinedev/mantine) | design-system | 31909 | MIT；已取得许可文本 | 适配候选；数据操作与表单组件候选，需构建与运行时适配。 |
| [chakra-ui/chakra-ui](https://github.com/chakra-ui/chakra-ui) | design-system | 40712 | MIT；已取得许可文本 | 适配候选；设计 token 与组件状态候选，需构建与依赖固定。 |
| [argyleink/open-props](https://github.com/argyleink/open-props) | design-tokens | 5564 | MIT；已取得许可文本 | 已适配资源包；采用固定灰阶与 Indigo 色阶；未将未取得的尺寸文件冒充已导入。 |
| [tabler/tabler](https://github.com/tabler/tabler) | html-template | 42003 | MIT；已取得许可文本 | 适配候选；后台布局与模板候选；需要收齐具体模板构建依赖后才能作为可运行模板发布。 |
| [themesberg/flowbite](https://github.com/themesberg/flowbite) | html-template | 9378 | MIT；远程原文已读／本机原件待取 | 候选／原件待取；开源核心模板与组件候选；商业 Pro 模板不在本次导入范围。 |
| [slidevjs/slidev](https://github.com/slidevjs/slidev) | presentation-tool | 49367 | MIT；已取得许可文本 | 适配候选；Markdown 演示工作流候选；按实际输出格式验收，不默认等同可编辑 PPTX 模板。 |
| [marp-team/marp-core](https://github.com/marp-team/marp-core) | presentation-tool | 1164 | MIT；已取得许可文本 | 适配候选；演示主题与渲染工具候选；格式转换与编辑能力须分别验证。 |
| [gitbrent/PptxGenJS](https://github.com/gitbrent/PptxGenJS) | office-tool | 6352 | MIT；远程原文已读／本机原件待取 | 候选／原件待取；可编辑 PPTX 制作工具候选；库本身与公司的 PPT 模板分别管理。 |
| [exceljs/exceljs](https://github.com/exceljs/exceljs) | office-tool | 15511 | MIT；已取得许可文本 | 适配候选；XLSX 制作与模板加工工具候选；公式、图表、字体及渲染结果独立验收。 |
| [python-openxml/python-docx](https://github.com/python-openxml/python-docx) | office-tool | 5758 | MIT；已取得许可文本 | 适配候选；DOCX 读写工具候选，不替代文档排版模板及实际渲染检查。 |
| [scanny/python-pptx](https://github.com/scanny/python-pptx) | office-tool | 3581 | MIT；已取得许可文本 | 适配候选；PPTX 读写工具候选；最初错误仓库地址的 404 保留，已纠正为实际来源。 |
| [lucide-icons/lucide](https://github.com/lucide-icons/lucide) | icon-library | 25579 | ISC AND MIT；远程原文已读／本机原件待取 | 候选／原件待取；图标候选；固定许可记录同时保留 ISC 与 Feather 衍生部分 MIT，未导入品牌图标或字体。 |
| [apache/echarts](https://github.com/apache/echarts) | chart-library | 67681 | Apache-2.0；远程原文已读／本机原件待取 | 候选／原件待取；看板图表工具候选；依赖、第三方声明、离线静态打包和交互检查一起验收。 |
| [chartjs/Chart.js](https://github.com/chartjs/Chart.js) | chart-library | 67779 | MIT；已取得许可文本 | 适配候选；图表工具候选；按项目需要选择，避免与其他图表库重复装配。 |
| [motiondivision/motion](https://github.com/motiondivision/motion) | motion-library | 34917 | MIT；已取得许可文本 | 适配候选；动效工具候选；只评估公开许可范围，按 reduced-motion 和交互结果检查。 |
| [modelcontextprotocol/servers](https://github.com/modelcontextprotocol/servers) | connector | 91803 | NOASSERTION；已取得许可文本 | 适配候选；MCP 参考连接器；按操作范围、凭据、文件访问及副作用授权后逐个接入。 |
| [modelcontextprotocol/registry](https://github.com/modelcontextprotocol/registry) | connector | 7438 | NOASSERTION；已取得许可文本 | 适配候选；连接器发现与登记机制参考，目录存在不等于对应服务可信或已安装。 |
| [modelcontextprotocol/python-sdk](https://github.com/modelcontextprotocol/python-sdk) | connector-sdk | 24766 | MIT；已取得许可文本 | 适配候选；Python 连接器协议适配候选，复用平台现有凭据和审计。 |
| [modelcontextprotocol/typescript-sdk](https://github.com/modelcontextprotocol/typescript-sdk) | connector-sdk | 13708 | NOASSERTION；已取得许可文本 | 适配候选；TypeScript 连接器协议适配候选，复用平台现有凭据和审计。 |
| [github/github-mcp-server](https://github.com/github/github-mcp-server) | connector | 34239 | MIT；已取得许可文本 | 适配候选；GitHub 工具连接器候选；不借本次公开调研读取私有仓库或创建外部内容。 |
| [upstash/context7](https://github.com/upstash/context7) | connector | 64213 | MIT；远程原文已读／本机原件待取 | 候选／原件待取；开发文档检索连接器候选；服务账号、网络和数据发送须实际配置。 |
| [microsoft/playwright-mcp](https://github.com/microsoft/playwright-mcp) | browser-tool | 39192 | Apache-2.0；远程原文已读／本机原件待取 | 候选／原件待取；浏览器工具候选；本次验证复用已有 Playwright，不安装新的 MCP 浏览器服务。 |
| [run-llama/llama_index](https://github.com/run-llama/llama_index) | knowledge-runtime | 52814 | MIT；已取得许可文本 | 适配候选；知识摄取与检索适配候选，模型和嵌入继续由平台管理。 |
| [langchain-ai/langchain](https://github.com/langchain-ai/langchain) | knowledge-runtime | 149051 | MIT；已取得许可文本 | 适配候选；检索与工具适配候选；不引入第二套主调度、凭据或运行治理。 |
| [microsoft/graphrag](https://github.com/microsoft/graphrag) | knowledge-runtime | 36563 | MIT；已取得许可文本 | 适配候选；图知识索引与检索候选；成本、外部模型、索引更新及来源证据单独验证。 |
| [RDFLib/rdflib](https://github.com/RDFLib/rdflib) | ontology-tool | 2547 | BSD-3-Clause；已取得许可文本 | 适配候选；RDF 本体读写候选；不将库安装当作业务本体已经建设。 |
| [RDFLib/pySHACL](https://github.com/RDFLib/pySHACL) | ontology-tool | 368 | Apache-2.0；已取得许可文本 | 适配候选；SHACL 约束校验候选；须绑定实际本体、数据与规则版本。 |
| [linkml/linkml](https://github.com/linkml/linkml) | ontology-tool | 687 | Apache-2.0；已取得许可文本 | 适配候选；本体／Schema 建模与转换候选；保持领域规则资产与工具分别管理。 |
| [bergside/awesome-design-skills](https://github.com/bergside/awesome-design-skills) | discovery-only | 3509 | MIT；已取得许可文本 | 仅发现参考；仅作为发现索引；所列品牌和资源不继承索引自身许可。 |
| [coffeegrind123/claude-design-skill](https://github.com/coffeegrind123/claude-design-skill) | unofficial-claude-reference | 0 | 见具体文件；已取得许可文本 | 仅发现参考；非官方社区资源；原始权利与来源不足，本批不导入或作为 Claude 产品源码使用。 |

## 使用方法

资源包内的 library.py 只提供本地目录、检索、完整性检查和显式新建的隔离导入。它不会连接云端、读取供应商密钥、安装插件或更改生产库。

```powershell
& 'D:/CodexRuntime/yitong-universal-agent-platform/venv/Scripts/python.exe' -X utf8 'E:/屹通/项目/通用智能体平台/resources/github-20261105/library.py' catalog --category design-system
& 'D:/CodexRuntime/yitong-universal-agent-platform/venv/Scripts/python.exe' -X utf8 'E:/屹通/项目/通用智能体平台/resources/github-20261105/library.py' search '金融 看板 配色' --limit 5
& 'D:/CodexRuntime/yitong-universal-agent-platform/venv/Scripts/python.exe' -X utf8 'E:/屹通/项目/通用智能体平台/resources/github-20261105/library.py' validate
```

需要独立导入时，使用 `import-local --runtime-root` 并指定 D:/CodexRuntime 下一个全新目录；命令会拒绝已有目录，防止覆盖当前运行。具体导入内容是 assets.json 中的 kind、id、config；本地版本由现有 Store 返回。

平台管理员后续可将每条资产的 config 交给现有 `POST /platform/api/admin/design/assets/{kind}/{id}` 管理入口，先按实际发布策略处理状态并核验服务端返回版本与 SHA256，再授予指定 caller／Agent 固定引用。已发布版本不能原地覆盖，线上返回的版本必须回填绑定，不能假定一定为 1。没有在本侧会话执行这些线上操作。

开源设计知识属于参考资料，不能据此确定银行制度、业务阈值或其他领域规则；例如金融涨跌配色须按目标地区和项目规范适配。

先启用指定任务需要的几项 Skill 和设计规范，避免把 19 个指引全部塞进每次模型上下文。跨媒介主题可直接作为设计知识；PPTX、XLSX、DOCX 的制作与检查要继续使用平台已有或后续验收的媒介执行器。新的连接器必须另行配置实际工具、网络、凭据和权限。

## 验收标准与实际证据

本次实际运行的是资源导入和浏览器验证，没有重新进行真实模型生成。三个布局来自平台现有合成 fixture；主题数据来自本包固定上游文件，映射和补充角色记录在每份资产的 upstreamMapping，不能把这些本地样例冒充模型创作。

| 检查 | 结果与范围 |
| --- | --- |
| 55 个源码／许可文件完整性 | PASS；全部 bytes／SHA256 回读一致 |
| 38 份平台资产 Schema 与隔离导入 | PASS；实际 Store／AssetRegistry |
| 两个消费引用固定复用 | PASS；相同资产摘要、不同消费绑定；不是两次真实 Agent 模型执行 |
| 无授权／摘要错误／媒介不兼容 | PASS；分别返回 ASSET_NOT_FOUND、ASSET_DIGEST_MISMATCH、ASSET_MEDIA_INCOMPATIBLE |
| 27 组实际浏览器 | PASS；身份与内容、横向溢出、实际 token 及组件颜色、交互结果、控制台与外部请求检查 |
| 19 个 Skill 的实际模型使用与自动工具执行 | NOT_RUN；当前交付作业指引适配，不伪造注入或工具记录 |
| 全量审美评分／完整无障碍审计 | NOT_RUN；仅记录实际检查范围，不外推全部状态、移动端或完整 WCAG 合规 |
| 新连接器／办公执行器安装 | NOT_RUN；工具来源候选与实际接通分别管理 |
| 线上资产导入与默认绑定 | NOT_RUN；当前线上发行版、现有默认主题和 Agent 均未改动 |

首轮浏览器证据目录：`D:/CodexRuntime/yitong-universal-agent-platform/github-resource-survey-20261105/validation-attempts/20261105T152226723911`。
结果与原运行、工件、bytes、SHA256：`VALIDATION-CURRENT.json`。工件逐个通过现有 Store 原件读取接口复核。

| 主题 | 台账本地验证 runId | 实际截图 |
| --- | --- | --- |
| gh-radix-blue | run_789fef839f744da6826046f61d88eab9 | D:/CodexRuntime/yitong-universal-agent-platform/github-resource-survey-20261105/validation-attempts/20261105T152226723911/isolated-store/runs/run_789fef839f744da6826046f61d88eab9/output/initial.png |
| gh-radix-jade | run_1a1bc3ab217d4176940174fe48fb829f | D:/CodexRuntime/yitong-universal-agent-platform/github-resource-survey-20261105/validation-attempts/20261105T152226723911/isolated-store/runs/run_1a1bc3ab217d4176940174fe48fb829f/output/initial.png |
| gh-web-ocean-depths | run_08e38b758c9342aa8e264a29f6df10c8 | D:/CodexRuntime/yitong-universal-agent-platform/github-resource-survey-20261105/validation-attempts/20261105T152226723911/isolated-store/runs/run_08e38b758c9342aa8e264a29f6df10c8/output/initial.png |
| gh-web-forest-canopy | run_8449a50b957c4f4d8d35cfd1d715c9ba | D:/CodexRuntime/yitong-universal-agent-platform/github-resource-survey-20261105/validation-attempts/20261105T152226723911/isolated-store/runs/run_8449a50b957c4f4d8d35cfd1d715c9ba/output/initial.png |
| gh-web-modern-minimalist | run_aba03a16f99c45279ab2413a50320844 | D:/CodexRuntime/yitong-universal-agent-platform/github-resource-survey-20261105/validation-attempts/20261105T152226723911/isolated-store/runs/run_aba03a16f99c45279ab2413a50320844/output/initial.png |
| gh-web-tech-innovation | run_72bcd0bdbd59435197539373bd6d13bd | D:/CodexRuntime/yitong-universal-agent-platform/github-resource-survey-20261105/validation-attempts/20261105T152226723911/isolated-store/runs/run_72bcd0bdbd59435197539373bd6d13bd/output/initial.png |
| gh-shadcn-slate | run_9e73730b734b4a8ebca10631df617221 | D:/CodexRuntime/yitong-universal-agent-platform/github-resource-survey-20261105/validation-attempts/20261105T152226723911/isolated-store/runs/run_9e73730b734b4a8ebca10631df617221/output/initial.png |
| gh-openprops-indigo | run_d631d07d33b04bdf8f51f2fba0ec055f | D:/CodexRuntime/yitong-universal-agent-platform/github-resource-survey-20261105/validation-attempts/20261105T152226723911/isolated-store/runs/run_d631d07d33b04bdf8f51f2fba0ec055f/output/initial.png |
| gh-ant-enterprise | run_73743d9d81614370b296a3f459f1d7fa | D:/CodexRuntime/yitong-universal-agent-platform/github-resource-survey-20261105/validation-attempts/20261105T152226723911/isolated-store/runs/run_73743d9d81614370b296a3f459f1d7fa/output/initial.png |

实际浏览器已目视核对 Ocean Depths 与 Forest Canopy 的台账截图：前者深色背景、青色强调和无衬线标题，后者浅色背景、深绿强调和衬线标题；布局和数据相同，关键交互均通过。原主题字体未下载；Web 版本明确使用本机系统字体回退。

## 平台资产标识与固定摘要

以下版本和摘要来自本次隔离 Store 的实际返回；线上启用后以线上返回重新固定。`adoptionState` 的准备状态与本次验证结果分别保留，验证回执不会原地改写已导入资产内容。

| 资产 ID | 本地版本 | 类型 | 内容 SHA256 | 当前采用范围 |
| --- | --- | --- | --- | --- |
| gh-anthropic-frontend-design | 1 | skill | `95f6ebaf70865b570e7a96effd0aeeafe33f0c39292f0a2906f40fc5df7166b3` | 作业指引，工具未执行 |
| gh-anthropic-theme-factory | 1 | skill | `41f4a46c8a10410863d4f1477de0219e02f4354e158eaba17f24fae7793ea165` | 作业指引，工具未执行 |
| gh-anthropic-canvas-design | 1 | skill | `f3f105362cd4e72232eeea95d835ecff6aa9b80f458c1772739fa7ad7f73d2ba` | 作业指引，工具未执行 |
| gh-anthropic-webapp-testing | 1 | skill | `97f19f4f3d6367a4ab6757139cd18f84180f90b9867d5bbb087ef83b65f9cd9e` | 作业指引，工具未执行 |
| gh-anthropic-web-artifacts-builder | 1 | skill | `db36dd2b67f94f38fb84dfe5bd35ed5a19dd3b2489c591d14e3c6e206981df92` | 作业指引，工具未执行 |
| gh-anthropic-mcp-builder | 1 | skill | `1ed90925553245a0cdad07d0334b2ad011fa377ae2852c78fabbc719496f6c4f` | 作业指引，工具未执行 |
| gh-impeccable-audit | 1 | skill | `cc2640bcaceafca9b85165e75a79dc8fd2590f1aedce62741efd7b39f91f7d3f` | 作业指引，工具未执行 |
| gh-impeccable-critique | 1 | skill | `6c6f709b5b90437edf8a30e364940539c932cd027169b3514e50f1cf388212f8` | 作业指引，工具未执行 |
| gh-impeccable-polish | 1 | skill | `39839f106ef01d0cf6094aa915c3aaab1a425fa95a271ac2ab16fa4a2c8ac2c0` | 作业指引，工具未执行 |
| gh-impeccable-typeset | 1 | skill | `14d383038e13064db5b810622a4f4a6578ca4743dc565fff18fe113da2483408` | 作业指引，工具未执行 |
| gh-impeccable-layout | 1 | skill | `518f8b66e780993f5d7a403b291752af22d46a9e6066fb7ad841e9f3b2145357` | 作业指引，工具未执行 |
| gh-impeccable-colorize | 1 | skill | `6280f9e2961c535883cb6a127bd03c0caff79ad8938548bddd5ff9b07721977a` | 作业指引，工具未执行 |
| gh-impeccable-animate | 1 | skill | `d1b6bc15b5964d3c2534e11831acf3225017fc17077081071fdfbdc0081ec5b2` | 作业指引，工具未执行 |
| gh-impeccable-harden | 1 | skill | `9e42f3f535d2d69fe2167b10ddc990f4731168652bf88e14dec96f2b242ca8ad` | 作业指引，工具未执行 |
| gh-impeccable-onboard | 1 | skill | `adbf8f05beb915604fff9c3e1cda86d27d09c0b7b2096f48bd49d4fe3ca1f13e` | 作业指引，工具未执行 |
| gh-impeccable-adapt | 1 | skill | `c9059c747a20fb81aa6bbb9b885143894c350c89206479cc0fd1b1248655b9fb` | 作业指引，工具未执行 |
| gh-impeccable-craft-floor | 1 | skill | `ca33dcde4901a676a4c861299edf23e842db6e3c676703b155b25b663ecd87e2` | 作业指引，工具未执行 |
| gh-uiux-design-selection | 1 | skill | `1c0a234ca3bb3075b439eb80a083e8c518a2a18a36a073b0cd6751de43a75433` | 作业指引，工具未执行 |
| gh-taste-interface-design | 1 | skill | `ae452e87c74b16afd9bf14c0738332295e43c9966b5be3e75b3a187244b98e79` | 作业指引，工具未执行 |
| gh-theme-arctic-frost | 1 | design-system | `4a05d88fcdffb9c0730c2fc0e400d1d957bf22717fbc09605c219d8515f2848d` | 跨媒介主题指引，媒介执行器另验 |
| gh-theme-botanical-garden | 1 | design-system | `5668222c664298f8a2a5e23c244d415262d80db1cce612a70c1ff1e1a5b5458f` | 跨媒介主题指引，媒介执行器另验 |
| gh-theme-desert-rose | 1 | design-system | `f2d9d18ea8933823bb8d9e8372e3967668cd13d8a1a0641c3e205fdaf38f4e5f` | 跨媒介主题指引，媒介执行器另验 |
| gh-theme-forest-canopy | 1 | design-system | `6f3c0957d7e2b860720056691892c4520da0114b6568f46193b6e09e58736266` | 跨媒介主题指引，媒介执行器另验 |
| gh-theme-golden-hour | 1 | design-system | `f0231ef1f3ad1d018f037668dad5616f2e5f0ce57fb67dbf46bdb569c7d1f736` | 跨媒介主题指引，媒介执行器另验 |
| gh-theme-midnight-galaxy | 1 | design-system | `cd0575f050d8ac8c823664b3e4b2bd2f5e82eacfb1442da667b6309b6be56c07` | 跨媒介主题指引，媒介执行器另验 |
| gh-theme-modern-minimalist | 1 | design-system | `26f4fbdf57a62b2768bec405ba2509c1cf9725b779069374b5af762770048b6a` | 跨媒介主题指引，媒介执行器另验 |
| gh-theme-ocean-depths | 1 | design-system | `4acc77ec9a8c25d5b77aa18796b84e110b2362ecadde8819ab366e69cdc49df6` | 跨媒介主题指引，媒介执行器另验 |
| gh-theme-sunset-boulevard | 1 | design-system | `8b177f77f4d49d527bc0a7c5602abd526621cf9ba74548798391e79704fb01a5` | 跨媒介主题指引，媒介执行器另验 |
| gh-theme-tech-innovation | 1 | design-system | `d87e77001c8d437fba36e13f99bafa336c00a9de7fef3e03efc246dba894797b` | 跨媒介主题指引，媒介执行器另验 |
| gh-radix-blue | 1 | design-system | `dface7a1c34507e8b2d06a692694549dc5c51144fc07277f8c3406aa9e6fe6a2` | 本地 Web 主题适配，浏览器已验 |
| gh-radix-jade | 1 | design-system | `87824009d958392d051f642429ee07cee8f7fe7a69b01799e242c3af30d75535` | 本地 Web 主题适配，浏览器已验 |
| gh-web-ocean-depths | 1 | design-system | `604e5baf38f70c7b716bf6c5156f722239880fe41a69567ddb07b0092f04bed3` | 本地 Web 主题适配，浏览器已验 |
| gh-web-forest-canopy | 1 | design-system | `b3d34fdf718307cd31ae477cf1aacd2a794e0dfd32f30f66c93c60d854527d91` | 本地 Web 主题适配，浏览器已验 |
| gh-web-modern-minimalist | 1 | design-system | `cc6fbd2146216fa2c4b7143cf1045c0a862542b99f161bd5cec1777df8d9d05d` | 本地 Web 主题适配，浏览器已验 |
| gh-web-tech-innovation | 1 | design-system | `b5c0bfe6e4363ba60d6ea347a45efda54a6b5152b9b211bd671864c4fdb31420` | 本地 Web 主题适配，浏览器已验 |
| gh-shadcn-slate | 1 | design-system | `d2994dcef94f99f646ddec6f831c81366f1012cd9704aa5bf4f319bc4fe0d8f3` | 本地 Web 主题适配，浏览器已验 |
| gh-openprops-indigo | 1 | design-system | `5a6a143a6950d6f44ac940ac75c2713f857e4dfd987efc652651d872ce710d0e` | 本地 Web 主题适配，浏览器已验 |
| gh-ant-enterprise | 1 | design-system | `38ab86c8abd012370c1c25dbc580c026ef8d2c0474b79d28f24f4941580c1551` | 本地 Web 主题适配，浏览器已验 |

## 未完成项与归档

本次不缺用户输入即可完成资源调研、适配和本地验证。后续线上导入及 Agent 默认绑定尚未执行；办公、图表、连接器、知识与本体工具候选须按实际任务补充适配和执行验收。部分来源仅取得许可文本或远程原文，完整构建依赖未收齐；这些缺口已逐项保留，不用候选目录冒充已安装。

下载曾遇到 raw.githubusercontent.com DNS 失败、Git 连接超时以及 GitHub API 限流。已分别使用固定 Git 对象、GitHub blob API 和固定版本网页原文核验；HTML 文本提取明确标注，未冒充原始 Git 字节。原失败记录及错误仓库地址 404 保留在 D: 工作区。

正式 Z: 归档待挂载。本地源证据、失败回执、隔离数据库及截图保留；未清理已有项目依赖、历史证据或其他工作区。空间与文件清单见 DELIVERY.json 及 D: TASK.json。

## 变更记录

| 版本 | 日期 | 变化 |
| --- | --- | --- |
| 20261105.1 | 2026-11-05 | 首批 GitHub 调研与固定来源；适配 38 份资产及 8 张知识表；现有平台隔离导入和 27 组浏览器验证 |
