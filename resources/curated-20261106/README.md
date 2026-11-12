# 精选作业资源与清鉴模板

本批资源按平台类型管理：37 项 Skill、1 套清鉴设计规范、8 份模板、2 个按需能力包，共 48 项。固定版本及摘要见 `CLOUD-ASSETS.json`；来源、许可与原件摘要见 `SOURCE-LOCK.json`、`LIBRARY-FILES.json`。原 FDE ZIP 与清鉴输入不覆盖。

## 使用入口

建设工作台 → 创作素材 → 制作与检查。选择作业能力、填写本次要求；使用 PPT 底稿或清鉴模板时再选择固定模板。默认数字员工通过平台内配置的模型整理并调用已绑定工具；高级设置可明确选择直接执行结构化输入。填写底稿只在主动点击后载入。

作业方法包括调研归纳、需求规格、企业文档、界面设计、测试和根因分析。其他选入的 Skill 保持可独立复用；指导文本加载、工具执行和产物检查分别记录。方法输出不能代替实际页面、业务接口或生产验收。

## 制作与检查

| 能力 | 固定执行器 | 检查与边界 |
| --- | --- | --- |
| PDF | `document.pdf.create` | 结构化中文正文生成、文本提取、逐页 PDFium 渲染；不等于任意 PDF 排版或修改 |
| PPT Master | `presentation.ppt-master.create` | 原版署名检查、最终 SVG 门禁、可编辑 DrawingML、LibreOffice 整份转 PDF、逐页渲染；不宣称任意动画或图表重建 |
| 两套 PPT 底稿 | `presentation.template.fill` | 明数科技方案 40 页、工作汇报 11 页；按精确原始文字节点替换，逐部件哈希保留母版、图片及未改内容，再整份渲染 |
| 流程图 | `diagram.drawio.create` | Graphviz、离线官方 draw.io/libavoid、标签避让及真实渲染指标；交付可编辑 draw.io、SVG、PNG |
| 清鉴模板 | `template.qingjian.instantiate` | 六类 HTML 场景、完整静态源码、桌面/平板/手机 Chromium 检查；清收、合同样例保持 TEST_ONLY |
| 图片 | `media.image.generate` | 平台持有模型与凭据，独立图片权限、供应商真实调用、解码与尺寸检查；审美和业务审核另记 |
| OpenSpec | `workflow.openspec.validate` | 显式选用，隔离工作区、固定 CLI 与 strict 验证；不修改真实业务仓库，不成为所有任务前置 |
| Figma | `connector.figma.read` | 仅授权文件与节点的 REST 读取；缺文件或专用凭据时明确拒绝；未实现设计写入 |

制作容器禁止网络，根文件系统只读、非 root，固定 CPU/内存/进程上限，只有本次任务目录可写；供应商凭据不进入制作容器。图片与 Figma 经平台专用调用路径，不开放任意网址、脚本或命令。

## 清鉴资产

设计规范 ID `qingjian-workbench`，六类模板 ID 为 `qingjian-workbench`、`qingjian-list`、`qingjian-detail`、`qingjian-verify`、`qingjian-report`、`qingjian-capture`。规范与模板版本分别固定，运行保存实际绑定快照。原件离线预览、源码包及字体许可通过有权限的版本详情下载。

两套 PPT 底稿 ID 为 `fde-ms-solution`、`fde-work-report`。底稿与完整业务应用模板分开管理；品牌底稿限当前租户授权使用，不推定开放再分发许可。

## 接口与原件

业务 API 基址：`https://124.221.210.78:9443/platform/api/open/v1/design`。

- `GET /capabilities`、`GET /assets`：能力及资产目录。
- `GET /assets/{kind}/{id}/{version}`：固定版本与原件清单。
- `GET /assets/{kind}/{id}/{version}/files/{fileId}`：鉴权下载固定原件。
- `POST /bindings/validate`：权限、格式、版本、依赖及摘要校验。
- `POST /capabilities/execute`：原生 Harness 作业或明确的工具执行。
- `GET /runs/{runId}`、`GET /artifacts/{artifactId}`：原运行与工件。
- `GET /openapi.json`：实际服务生成的 OpenAPI。

请求必须使用实际发布的固定版本，可一并传入 `sha256`。服务端校验授权与绑定，不能用自然语言取代。每次独立业务作业使用唯一 `requestId`；原请求超时、UNKNOWN 或下载失败只续查原运行/续取原件。同请求号改变输入返回冲突，不自动付费重试。

```json
{
  "requestId": "由调用方生成并持久化的唯一编号",
  "projectRef": "调用方项目编号",
  "skillRef": {"id": "fde-pdf", "version": "从实际目录取值", "sha256": "从实际目录取值"},
  "executionMode": "tools",
  "input": {
    "question": "制作本次已授权的资料",
    "toolInput": {"title": "资料说明", "sections": [{"heading": "正文", "paragraphs": ["本次获准使用的内容"]}]}
  }
}
```

不传 `executionMode` 或取 `model` 时由平台内配置模型整理并调用工具；`tools` 模式不声称加载了 Skill 指引或进行了文本模型推理。交付记录区分真实模型、测试夹具、隔离 CLI、实际浏览器及未执行部分。最终发行、运行与下载校验以本批交接回执为准。
