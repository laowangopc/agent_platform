# 用户精选 FDE Skill：本地快照核验与平台映射

日期：2026-11-05（Asia/Shanghai）。状态：**只读核验及候选编目完成，未安装、未发布到云端**。文档模式为Review/Normalize，按ai-docs区分原包声明、实测和未执行项。依据为用户提供的ZIP、本机原文件及当前通用资源v1.1契约。

原包：[FDE-Skills-20261105-20261105T070247Z.zip](D:/codex-home/backups/fde-skills/FDE-Skills-20261105-20261105T070247Z.zip)。SHA256：`7df9a288d36d9a9cf8bfe47562f62d583475b72286f342d4e8798d8583033820`。大小92,372,582 bytes；manifest修订号3。文件名含早期时间戳，内容版本以实际manifest、修订时间与摘要为准。

此目录只保存清单和对接评估，原ZIP继续作为唯一规范副本。没有整包解压、复制node_modules、运行install.py、初始化OpenSpec、调用模型或外部服务，也没有修改本机既有Skill、平台源码、配置及服务器。ZIP内的AGENTS快照、Skill和脚本说明是本次审阅材料，不替代当前用户指令。

## 本次实测

| 检查 | 实际结果 |
| --- | --- |
| ZIP | 15,979个文件均完整读出并检查CRC；解压总字节160,460,634 |
| 全量摘要 | SHA256SUMS中15,978项逐一核验通过，仅校验表自身不自包含 |
| 原文件清单 | manifest中15,969项原输入的字节数与SHA256通过 |
| 用户Skill | 40项；另有3个随Playwright运行依赖附带的Skill，不计作用户精选项 |
| 本机入口比对 | 40个归档SKILL.md均与manifest所指当前本机入口相同；这不证明整套本机依赖均已验证 |
| 模板结构 | 两份原PPTX的CRC与基本OPC结构通过；MS Solution 40页、Work Report 11页；未运行渲染与填充 |
| 许可证据 | 21项存在随包或共享许可文本，1项仅有许可声明，18项无独立许可文本或为用户本地自编；均不等同完成发布权审查 |
| 外部执行 | 模型、Figma、图片、转写、PPT和浏览器工具本轮均NOT_RUN |

原包同名 `.verification.json` 报告了Windows隔离试装、覆盖拒绝、离线流程图、OpenSpec等检查。本轮读取并固定了该回执引用，但没有重跑这些安装或工具测试，也不把它们写成本轮云端平台能力。

## 按任务能力组织

| 能力 | 数量 | 主要资源 | 平台落点 |
| --- | --- | --- | --- |
| 调研与规格 | 5 | interview-script、synthesize-research、write-spec、ai-docs、transcribe | 前四项作业Skill；转写通过既有平台服务适配 |
| UI与Demo | 3 | ui-ux-pro-max、frontend-design、frontend-app-builder | 设计知识、设计作业Skill与可选制作工作流 |
| 工程质量 | 5 | frontend-testing-debugging、playwright、systematic-debugging、vercel-react-best-practices、web-design-guidelines | 规则/方法与实际检查工具分别绑定、留证 |
| PPT/PDF | 5 | ppt-master、pdf、guizang-ppt-skill、两套artifact-template | 能力包/执行器候选、PDF工具、HTML演示及原始PPTX模板分别管理 |
| 图像与流程图 | 5 | drawio-flowchart、baoyu-image-gen、baoyu-infographic、baoyu-article-illustrator、baoyu-cover-image | 内容/设计Skill与确定性渲染、媒体服务分开 |
| Figma | 5 | design-to-code、generate-design、generate-library、code-connect、use | 按需连接器及作业工作流；需独立账户与目标文件授权 |
| OpenSpec | 12 | propose/explore/new/continue/ff/apply/update/sync/verify/archive/bulk-archive/onboard | 共用一套CLI的规格变更工作流，不是12套独立执行引擎 |

本包没有单独的Excel/XLSX制作Skill。不能因为基线Python依赖含XlsxWriter，或设计规则涉及图表，就宣称Excel模板加工与渲染检查已具备。

## 采用顺序与边界

**P1：11项方法与规范优先候选。** 访谈、研究归纳、write-spec、ai-docs、UI知识、frontend-design、前端制作方法、前端测试方法、根因分析、React工程规则、Web规范审查。候选优先级描述业务价值，不表示已获发布权或已安装。现有平台已能加载固定版本指引；脚本校验、浏览器和媒体操作仍需受控工具映射。

**P2：12项模板、渲染或媒体候选。** PPT Master、PDF、HTML演示、两份PPT模板、流程图、四项图片资源、Playwright和转写。采用时分别固定输入、工具链、权限、资源上限和检查证据。优先复用当前平台的模型、媒体和隔离浏览器，避免把原Skill中的供应商密钥、宿主插件或任意Shell流程直接带入Agent权限。

**P3：17项按需连接与项目工作流。** 5个Figma入口与12个OpenSpec入口按项目选择；本轮不连接账户、不建立Figma写权限，也不因包中有OpenSpec而给普通任务增加计划审批或创建规格项目。

已上线的GitHub参考资源与这份本地包分别锁定来源。`frontend-design`同名不意味着它等同于 `gh-anthropic-frontend-design` 的原文；ui-ux-pro-max知识表也按文件摘要比较，不静默覆盖已有916行固定知识与旧Run绑定。精确比较结果见D盘 `EXISTING-RESOURCE-COMPARISON.json`。

本地包中对应8张UI知识表合计861条，当前平台固定来源为916条；8张表解析后的记录均有差异，不只是换行不同。其中styles为84/88条、ui-reasoning为161/192条、ux-guidelines为99/119条。记录更多或包名“更新”都不能单独证明哪份内容更适合；后续按来源与规则内容对比，保持两份固定版本，不静默覆盖。

## 重点适配差异

- **PPT Master**：包中声明6.8.0，保留原许可、版权、赞助署名与归属校验。它应当成为受控PPT制作能力候选；现有平台尚未验证这套工具的生成、字体、转换与渲染。本次没有运行或绕过其校验脚本。
- **两套PPT底稿**：原文件和预览属于模板输入，宿主Presentations调用属于工具依赖。备份不改变品牌和模板权利，不能直接转为共享商用模板。
- **归藏PPT**：交付目标为HTML网页演示，与可编辑PPTX分开验收。
- **图像/转写**：原指引中的OpenAI或其他供应商配置不自动成为本平台配置；按用户此前指定的实际服务及凭据机制适配。
- **流程图**：包中包含Graphviz WASM、libavoid、Playwright Core及离线渲染资源，但不包含Python、Node或Chrome二进制；Windows迁移回执不能替代云端隔离运行验收。
- **连接器**：CONNECTORS中的 `~~category` 是工具类别占位，不能算已接通日历、邮件、Figma或项目跟踪系统。

## 文件与复现

- [CATALOG.json](E:/屹通/项目/通用智能体平台/resources/local-fde-20261105/CATALOG.json)：40项逐条分类、摘要、来源层级、许可证据、依赖与待适配边界。
- [SOURCE-LOCK.json](E:/屹通/项目/通用智能体平台/resources/local-fde-20261105/SOURCE-LOCK.json)：原ZIP摘要、入口与模板文件摘要、许可引用。
- [VERIFICATION.json](E:/屹通/项目/通用智能体平台/resources/local-fde-20261105/VERIFICATION.json)：本轮实际完整性结果及执行边界。
- D盘证据：[local-fde-skill-audit-20261105](D:/CodexRuntime/yitong-universal-agent-platform/local-fde-skill-audit-20261105)，保留独立审阅脚本、逐文件清单、40项入口UTF-8回读、模板结构及原试装回执引用。

缺口不是当前核验阻塞：线上导入、工具安装与实际任务执行均未进行；具体来源/发布范围缺失项已逐项标记。Z盘不可用，本地结果和manifest已保存，不虚报云端启用或Z归档。
