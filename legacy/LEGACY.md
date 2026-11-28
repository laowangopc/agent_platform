# legacy/（原 server/）：现网过渡用，不随私有化交付

本目录是 124.221.210.78 共享主机现网部署所用的脚本和服务，**不是**交付给客户的部署方式（ADR 0001、0002）。私有化交付以 `platform/deploy`（Docker Compose）为准；`uapctl` 在重构第 2 期实现。

| 内容 | 说明 |
| --- | --- |
| `app.py`、`gateway.py`、`bank_external.py`、`product_app.py`、`business.py`、`workbench.py`，以及 `yitong-*.service`、`shared_host/` | 旧 MVP 独立服务 `yitong-uap-api`（`/api/open/v1`）。手机银行 BFF 和产研平台迁移到 Core 的 `/api/v1` 并经过观察期后停用，迁移步骤见 `docs/智能体统一调用接口与渠道迁移-20261113.md` |
| `activate-*.py`、`full-platform-*.py`、`write-*.py` 等 | 针对现网主机的一次性发行激活脚本，已执行过的保留为历史记录 |
| `orchestration-runtime.py`、`orchestration_deploy_remote.py` | 编排组件运行时的安装与切换工具（ADR 0005）；第 2 期并入 `uapctl` |
| 各 `*.md`、`*-DELIVERY.json`、`交付/` | 历史交接记录与证据，第 5 期移出 Git，仓库中只保留引用和摘要 |

新功能不要再加到本目录。

**2026-11-22**：本目录已从 `server/` 整体移到 `legacy/`，作为只读归档，不随平台发布。
- Python 包名随之改为 `legacy`（如 `from legacy.gateway import application`）。根目录 `tests/` 中引用它的测试已同步修改。
- 线上 124.221.210.78 上已有的发行目录仍是 `server/` 布局，没有改动。`tools/` 中的现网发布工具读取本目录的文件，但打包和远程执行时仍使用 `server/` 路径，所以与现网布局一致；`activate-*.py`、`*.sh` 等在远端执行的脚本原样保留。
- 历史交接文档和证据中的 `server/` 路径对应本目录。

**2026-11-28：`交付/` 改由 Git LFS 保存**
- 范围：共 568 个文件，约 400 MB，主要是 JSON 证据和 zip。
- 现在仓库里存的是 LFS 指针；清单 `legacy/交付-MANIFEST.sha256.json` 不走 LFS，记录每个文件的路径、大小和 SHA256。内容原样保留，所以已有修订记录里的摘要仍然有效。
- 历史提交没有改写：2026-11-28 之前的提交里还是普通文件，`.git` 的大小不变。
- 只想要源码时，克隆前设 `GIT_LFS_SKIP_SMUDGE=1`，只拿到指针。需要某一份证据时，按目录拉取：`git lfs pull --include "legacy/交付/<目录>/**"`。
- GitHub 免费版 LFS 额度为存储 1 GB、带宽每月 1 GB，所以 CI 检出时不拉取这些文件。
