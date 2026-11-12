# GitHub 增量资源与接入说明

日期：2026-11-06（Asia/Shanghai）。模式：Normalize/Create，按 ai-docs 区分来源、登记、执行和验收。对象为平台资源管理员、Agent 配置人员与接口开发人员；本批不是全网资源穷尽清单。

## 与已有资源的关系

已读取云端 116 个稳定标识、188 个版本，并对照 20261105 GitHub 调研目录、FDE 原件和 20261106 已发布 48 项。新增调研 18 个未列入旧48仓库目录的来源；不新增同名 Skill，不升级旧资产，不重新导入清鉴、PPT、图片或已有设计主题。XlsxWriter 已是已有制作镜像的依赖，本次只复用其已安装版本，增加此前没有的报表入口、固定底稿与独立检查，不重复安装旧版本。

去重按仓库规范名称、固定 commit/版本、原件 SHA256、稳定资产 ID、已安装工具及实际工作目的检查。与旧能力相似但方法或执行对象不同的条目保留差异说明；同仓库新版本应列升级候选，不能换个名字重复导入。本批没有替换旧版本。

## 本批采用

| 资产 ID | 平台类型 | 实际作用 |
| --- | --- | --- |
| ghx-tabular-validation | Skill / 受控工具 | 通过 Frictionless 检查内联数据的类型、必填、唯一性、主键、范围等；无效数据返回 PARTIAL并保留错误 |
| ghx-xlsx-report | Skill / 受控工具 | 生成 XLSX 明细与汇总，显式选择求和列，独立回读单元格、公式及缓存值，再用 Calc/PDFium 检查整份 |
| ghx-static-accessibility | Skill / 受控工具 | 静态 HTML/CSS 的实际 axe-core 和 Chromium 检查、问题节点与截图；发现问题保持 PARTIAL |
| ghx-llm-evaluation-cases | 作业 Skill | 根据 promptfoo 测试用例/断言文档形成中文评测方法；没有安装 promptfoo CLI或自动调用评委模型 |
| ghx-xlsx-ledger | 通用模板 | 平台自编明细/汇总工作簿底稿；只对本次明确的数值列汇总，不自动求和编号，不是完整业务应用模板 |
| ghx-tabular-contract-reference | 知识参考 | 基于 Data Package 概念整理数据资源、字段Schema、主键、来源与原件交付参考；不是业务制度 |

三项工具继续走平台冻结 Skill/工具绑定、Harness、运行记录和工件协议。模型与供应商凭据由平台管理；结构化 tools 模式不声称指引已加载或文字模型已调用。没有新建调度层或执行任意仓库脚本。

## 固定版本与许可

研究 commit 和实际执行包版本分开。实际依赖为复用 XlsxWriter 3.2.9、新增 Frictionless 5.18.1、openpyxl 3.1.5、axe-core 4.11.0；完整镜像摘要、Python包和系统包锁以运行时回执为准。研究 HEAD 不自动等于镜像安装包的源码 commit。

XlsxWriter BSD-2-Clause、Frictionless MIT、Data Package Unlicense、promptfoo MIT 的原件许可随 `upstream/` 保留。axe-core 原始发行包和原件 MPL-2.0 许可保留，分发 JavaScript 未修改，其源码和发行来源分别固定；不把它标成 MIT。OWASP LLMTOP10 使用 CC-BY-SA 的内容没有纳入本次资产；它仍为许可与任务适配候选。其他读取库、向量/评测/扫描框架仅编目，不因热门就安装第二套运行栈。

## 输入与调用

整站：`https://124.221.210.78:9443/platform/`。入口：建设工作台 → 创作素材 → 制作与检查。API 沿用 `/platform/api/open/v1/design`，详情见服务实时 `/openapi.json`。

数据检查及 Excel 输入为 `title`、`schema.fields`、`rows`，可选 `schema.primaryKey`。字段编号须是英文字母开头的技术编号，展示标题由 `title` 指定。支持 string/integer/number/date/boolean，最多12列、200行；数据是本次授权的内联输入，不接受网址或路径。Excel 的 `aggregateFields` 明确要汇总的数值列，默认没有汇总列；用户文本按字面写入，不自动转成公式/超链接，编号建议string。只有平台生成有界SUM公式。

静态页面检查输入 `title/html/css`；禁止外网，脚本禁用，不接受页面URL。此接口不检查完整线上应用、交互脚本、所有WCAG条款或人工可访问性。`incomplete`表示须人工复核，不能仅凭零violations宣称完整合规。

```json
{
  "requestId": "调用方持久化的唯一编号",
  "projectRef": "项目编号",
  "skillRef": {"id": "ghx-xlsx-report", "version": "从实际云端目录获取"},
  "designTemplateRef": {"id": "ghx-xlsx-ledger", "version": "从实际云端目录获取"},
  "executionMode": "tools",
  "input": {
    "question": "根据本次授权数据制作报表",
    "toolInput": {
      "title": "TEST_ONLY 内部报表",
      "schema": {"fields": [{"name": "record_id", "title": "记录编号", "type": "string"}, {"name": "amount", "title": "金额", "type": "number"}]},
      "rows": [{"record_id": "A001", "amount": 1200.5}],
      "aggregateFields": ["amount"]
    }
  }
}
```

默认 model 模式由平台内模型整理输入并执行唯一获授权工具；明确不足时保留缺口，不能擅填业务事实。requestId幂等，超时、UNKNOWN和下载失败只续查原Run/续取原件，不重新生成。资产授权、固定版本和摘要仍由服务端校验，产研项目/版本/最终预览/审核边界不变。

## 来源与验证状态

18个来源见下表；固定commit及许可明细在 `catalog.json`、`SOURCE-LOCK.json`。对应方法和定义在 `assets.json`。`DEDUPLICATION.json`保存导入前基线和新增差异。发布后的实际版本、Run、文件sha/bytes和旧资产未变化证据以本批云端交接回执为准，不能用静态文字代替已上线证明。

隔离CLI已执行数据正反例、Excel公式注入字面值与全份渲染、无障碍正反例五项。方法Skill、真实模型、平台工作流、实际浏览器、合成数据与未执行项继续分别记载。质量异常产生PARTIAL，不静默修正数据；检查技术通过不证明业务事实或银行生产验收。

| 仓库 | 固定 commit | 采用决定 |
| --- | --- | --- |
| jmcnamara/XlsxWriter | `af5927c110cf01571046a3138600f63b256ea89a` | ADAPTED_CONTROLLED_SUBSET |
| frictionlessdata/frictionless-py | `c08fa29cb0708427ae65bb689ded8e2691078a82` | ADAPTED_CONTROLLED_SUBSET |
| frictionlessdata/datapackage | `da3526c4ed19563620d6a5e33ea55db6234cc411` | METHOD_OR_REFERENCE_ONLY |
| frictionlessdata/tableschema-py | `75d2accb985c3bfe2e72fc6ee987b6b16628d295` | CANDIDATE_NO_INSTALL |
| dequelabs/axe-core | `c50bf8e8933eba8cdb7a0d8e744a6c0ec691cdd6` | ADAPTED_CONTROLLED_SUBSET |
| pa11y/pa11y | `5c3b4182f752cd145849f5b0fafd5cbbaa4f3da6` | CANDIDATE_NO_INSTALL |
| w3c/aria-practices | `0f765e4dc33e966026114ac12a8380db1de3b787` | CANDIDATE_NO_INSTALL |
| w3c/wcag | `d1e063920a1574d7fb67823d9343e12bb6cf6829` | CANDIDATE_NO_INSTALL |
| promptfoo/promptfoo | `414645ff0f8b52ad78bc427f9d5ca2ec23bd3725` | METHOD_OR_REFERENCE_ONLY |
| openai/evals | `8eac7a7de5215c907fbddc30efdaf316913eccdd` | CANDIDATE_NO_INSTALL |
| confident-ai/deepeval | `696248fd7f8b4db1aa0d4f05cee22c3d2cc5857b` | CANDIDATE_NO_INSTALL |
| explodinggradients/ragas | `298b68274234c060deacab3cf5fb52aa3a20e885` | CANDIDATE_NO_INSTALL |
| microsoft/markitdown | `7482c092d9c0074a89803c9fdb63a969e7fe17fc` | DEFER_OVERLAPPING_DOCUMENT_INPUT_OR_EXTRA_MODEL_DEPENDENCIES |
| Unstructured-IO/unstructured | `29bafea9467377812510ed83c24a0520655dbf57` | DEFER_OVERLAPPING_DOCUMENT_INPUT_OR_EXTRA_MODEL_DEPENDENCIES |
| docling-project/docling | `c715294cd774ef0a59dd8e5c8a63ae3432cd611e` | DEFER_OVERLAPPING_DOCUMENT_INPUT_OR_EXTRA_MODEL_DEPENDENCIES |
| OWASP/www-project-top-10-for-large-language-model-applications | `99f4395589bdbd120ae961f9cd179e79d7f9b27f` | LICENSE_REVIEW_CANDIDATE_CC_BY_SA_NO_CONTENT_ADAPTED |
| NVIDIA/garak | `42badcdef40d569a7ce53db0286e3e6f177a0607` | CANDIDATE_NO_INSTALL |
| great-expectations/great_expectations | `379684f5236206d464fcb7fd6eb99eedb1b41707` | CANDIDATE_NO_INSTALL |

## 未执行边界

仅有目录的剩余仓库未安装。promptfoo没有实跑CLI、多供应商评委或自动红队扫描；文档解析框架未整包安装，避免与既有文档能力重复及引入额外模型。Figma继续等待已有任务的文件/凭据配置，本批不重复建连接器。审美完整人工审核、全WCAG、银行生产验收均未执行。Z未挂载，正式Z归档待完成。

本机raw域名DNS、服务器部分下载和树查询超时记录保留；已取得原件使用固定GitHub contents/blob对象或固定提交URL校验；未取得的文件不会冒称原件已验证。所有上游脚本和README只是研究输入，不替代当前平台权限或用户指令。
