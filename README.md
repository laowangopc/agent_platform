# 通用智能体平台

用于业务 Agent 执行、工具与 Skill 调用、运行诊断和测试联调的源码仓库。

## 目录

| 路径 | 内容 |
| --- | --- |
| `platform/worker/integration_mvp/` | Agent 执行、工具调用、资产、凭据、运行记录及工作台模块 |
| `platform/core/`、`platform/studio/`、`platform/semantic/` | 导入平台的 Core、Studio、Semantic 源码 |
| `server/` | Agent API、HTTPS 网关、独立业务模板和部署脚本 |
| `tools/`、`examples/`、`tests/` | 联调工具、合成样例和回归测试 |
| `SOURCE-MANIFEST.json`、`SOURCE-REVISION.json` | 产品源码基线及本项目显式修订摘要 |

这是源码快照。运行数据库、依赖环境、真实密钥、私密配置、服务器现场回执未入库。
导入源码的历史 Git 提交仅作为来源记录保留，本仓库从当前快照建立独立历史。
详细导出范围见 `GITHUB-EXPORT.json`。第三方来源与现有许可证文件保留；未新增开源授权。

## 本地测试

Python 版本要求见 `platform/worker/pyproject.toml`；依赖按 `uv.lock` 锁定。
在独立运行目录创建环境，避免向源码目录写入运行数据库或秘密：

```powershell
$runtime = 'D:/CodexRuntime/yitong-uap-github-test'
$env:UV_PROJECT_ENVIRONMENT = "$runtime/venv"
uv sync --project ./platform/worker --locked --no-install-project --python 3.12
$env:PYTHONPATH = (Resolve-Path ./platform/worker).Path
$env:TEMP = "$runtime/tmp"
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Path $env:TEMP -Force | Out-Null
& "$runtime/venv/Scripts/python.exe" -B -m pytest ./platform/worker/integration_mvp/tests ./tests
```

测试包含明确标记的 `TEST_ONLY` 模拟模型、合成业务资料和真实本地 HTTP/脚本执行。
指定原件不存在或 Windows 无法创建符号链接时，用例可能按已声明条件跳过；保留实际结果。
真实模型调用及银行业务验收另行验证，不能用测试夹具替代。

## 配置与部署边界

实际 API Key、Token 和业务实例管理员口令由本机受限配置提供，禁止写入 Git。
文档中的访问 Token 已改为占位符，使用前按实际服务签发。
项目 CA 证书为公开验证材料，未包含 CA 私钥或服务器私钥。

`server/upgrade-r3*.sh` 和相关工具包含原部署发行版、主机与目录约束，不能直接用于新服务器。
新服务器需单独准备 Python 运行时、私密配置、主机名/证书和安装流程。
本源码推送不代表服务器已部署、真实模型已连通或完整 Studio/Core/Semantic 已验收。
