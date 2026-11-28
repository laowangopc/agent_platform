# 通用智能体平台

操作说明：[当前业务人员与平台管理员操作手册](platform/docs/操作手册-业务人员与平台管理员.md)。云端两个工作台右上角“使用指南”提供当前章节与原文下载；在线内容由同一份手册随前端构建生成。

当前状态（当前发行、入口、版本、已知缺口）见 [docs/CURRENT.md](docs/CURRENT.md)。2026-11-03～11-06 按日期记录的部署与交接段落已原样归档到 [docs/history/README-历史-20261103至20261106.md](docs/history/README-历史-20261103至20261106.md)。

项目工作根目录：E:/屹通/项目/通用智能体平台/。

用户目标是构建自己的通用智能体平台，驱动业务 Agent，方便测试和联调。2026-11-03 已选择先用通用测试 Agent 打通模型响应、工具调用和持久化运行记录。项目直接续用 platform/ 中的导入源码。

## 当前可运行的测试入口

在本目录的 PowerShell 中执行：

```powershell
.\Setup-TestRuntime.ps1
.\Test-Agent.ps1
```

安装脚本按 platform/worker/uv.lock 创建 D 盘隔离环境，复用共享下载缓存。测试脚本调用现有 integration_mvp 执行引擎，以真实本机 HTTP 请求访问模拟模型和只读数据工具，验证调用反馈、异常状态和关闭数据库后重新读取运行记录。

若继承的本机代理端口不可用且网络允许直连，执行 `.\Setup-TestRuntime.ps1 -DirectNetwork`。该选项仅在本次安装进程中移除代理变量，结束时恢复，不更改系统代理或依赖锁文件。

默认包含正常取数、工具服务失败、模型选择未绑定工具三种场景。后两种场景预期产生 PARTIAL，保留原失败事件，不改写成执行成功。所有模型回答均由 TEST_ONLY 夹具生成，不代表真实模型推理或业务质量。

样例数据在 [input.json](E:/屹通/项目/通用智能体平台/examples/generic-test-agent/input.json)。运行结果保存在 D:/CodexRuntime/yitong-universal-agent-platform/evidence/ 下的独立批次，包括 summary.json、REPORT.md、运行与事件 JSON。

## 工程与验证边界

| 内容 | 入口与范围 |
| --- | --- |
| 产品源码 | platform/；原导出提交与逐文件摘要见 SOURCE-DELIVERY.md、SOURCE-MANIFEST.json |
| 源码核验 | tools/verify_source.py；核验导入基线、SOURCE-REVISION.json 中显式修订的文件摘要和目录内容 |
| 现有平台说明 | platform/README.md、platform/UNIFIED_PROJECT.md；其中运行地址和旧机器路径需在本机重新验证 |
| 模型与工具测试 | tools/agent_smoke.py；复用现有执行引擎，不启动第二套产品工作台 |
| 活动运行根 | D:/CodexRuntime/yitong-universal-agent-platform/ |
| 正式归档 | Z:/屹通/项目/通用智能体平台/20261103-通用测试Agent闭环-r1/；完成状态见 VERIFICATION.md 与归档回读回执 |

当前测试入口不证明完整 Studio/Core/Semantic/Worker 平台已经启动。原快捷启动器指向缺失的 D:/CodexRuntime/PRJ-202611-001/ 环境；其构建、身份服务和集中验证门禁需单独恢复。当前实测结果及首轮问题见 [VERIFICATION.md](E:/屹通/项目/通用智能体平台/VERIFICATION.md)。

## 指定模型服务联调

用户已指定 DeepSeek Flash。当前私密配置位于 D:/CodexRuntime/yitong-universal-agent-platform/private/model-config.json，指向 deepseek-flash；公开结构见 examples/generic-test-agent/deepseek-flash.example.json。密钥文本保存在项目源码外的本机文件中，不填入 JSON 或命令行。切换服务时可参考通用 model-config.example.json，并填写服务提供的确切模型名。

```powershell
.\Test-Agent.ps1 -Mode live
```

该入口调用配置的 Chat Completions 服务；远程地址要求 HTTPS，HTTP 仅接受本机地址。它使用同一执行引擎、只读合成数据工具和持久化存储，单次最多三轮模型请求，不自动重试失败调用。是否能调用工具、提供完整用量及满足完成条件，以实际运行记录为准。

parameters 可按服务支持填写；若服务要求 max_tokens 或 max_completion_tokens，按其契约选其一。未知字段不会被静默忽略。未配置地址、模型名或密钥文件时返回 NOT_RUN，不发起模型请求。密钥由现有 Store 加密落盘，导出的运行记录另做泄漏核验。
