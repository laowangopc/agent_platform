# GitHub 完整项目与文档入口

本次按用户要求将通用智能体平台的完整项目和操作文档同步至现有私有仓库 `laowangopc/agent_platform`，延续原 `main` 提交历史。GitHub 源码同步与云端部署、真实业务验收分别记录。

## 主要入口

| 内容 | 仓库内路径 |
| --- | --- |
| 项目说明 | [README.md](../README.md) |
| 当前操作手册 | [业务人员与平台管理员操作手册](../platform/docs/操作手册-业务人员与平台管理员.md) |
| 带截图的 PDF 手册 | [manual.pdf](../platform/docs/manual-downloads/manual.pdf) |
| 手册截图及摘要 | [manual-images](../platform/docs/manual-images/manifest.json) |
| 平台源码与模块说明 | [platform/README.md](../platform/README.md) |
| 已冻结的执行架构 | [Harness 分层执行方案](./技术方案冻结-Harness分层执行架构-20261105-v1.0.md) |
| Agent 对外调用 | [agent-chat API](../agent-chat-API接入文档.md) |
| 银行业务接口 | [手机银行智能体接口](../server/手机银行智能体对外接口-20261112.md) |
| 全部客户读取与验证 | [22 位客户接入交接](../server/全部银行客户读取接入-20261112.md) |
| 设计资产与 Demo 插件 | [产研接入说明](../server/设计资产与Demo开发插件-产研接入说明.md) |
| 其他交接及实际证据 | [server/交付](../server/交付/) |
| 逐文件上传快照 | [GITHUB-EXPORT.json](../GITHUB-EXPORT.json) |

手册当前为 1.9 图文版，保留 Markdown 原文、44 张引用截图、PDF 及摘要清单。PDF 与截图均按实际字节验证；截图本身不证明模型调用或银行业务验收。

## 上传范围

完整平台的 Core、Studio、Worker、Semantic、Identity、Collaboration、接口契约、领域包、测试、示例、构建与部署脚本均在本次源码范围。`docs/`、`platform/docs/`、`server/` 下的技术方案、操作说明、接口文档、历史交接及可分享验证证据一并保留。

`resources/` 中已采用的 Skill、设计规范、模板、本体、工具定义、固定来源版本与许可文件保留原分类及许可证据。仓库保持私有，不据此增加第三方资产的公开分发许可。

## 不进入 Git 的运行内容

- 实际访问密钥、私钥、登录会话、受限配置及运行数据库。
- `node_modules`、虚拟环境、编译输出与缓存；依赖通过已有锁定文件恢复。
- `resources/bank-all-customers-20261112/yitong-bank-data-1.2.1-all-customers-20261112.zip`：该包包含银行服务的运行 SQLite 数据库，留在原本地资源目录及既有受限交付位置；授权说明、摘要和验证文档继续入库。

上述内容不从本地删除。公开 CA 证书保留，私钥不上传。实际排除项和摘要见 `GITHUB-EXPORT.json`；这份仓库是完整工程与文档来源，不是携带生产凭据和数据库的运行环境镜像。

## 版本与验证边界

提交时对实际 Git 对象固定快照并记录 SHA256、字节数与 Git blob 摘要，再读取远端提交树核对。对于其他聊天正在维护的文件，只读取当时的版本，不修改、覆盖或替其宣布验收。相关活动认领按快照记录在导出清单中；后续工作需要再次提交才会出现在仓库。

历史文档中的旧服务器地址、未完成状态及旧验收结果保持其原始日期和范围。当前线上行为以对应最新发行、原运行与实际回执为准，不把一次源码上传当成重新部署、全量回归或银行正式验收。
