# 通用测试 Agent 验证回执

验证日期：2026-11-03，Asia/Shanghai。项目入口：E:/屹通/项目/通用智能体平台/。本轮完成首个通用测试 Agent 的模型响应、HTTP 工具调用与持久化记录闭环。

以下为本机 r1 基线记录。后续服务器 API r2 部署与实际接口验收见 SERVER-DEPLOYMENT.json 和 server/API-接入说明.md；两轮验证分别保留，不将本机真实模型结果替代服务器模型出网验证。

## 已取得的结果

| 范围 | 实际结果 | 证据 |
| --- | --- | --- |
| 原始导入源码 | 767 文件按原 SOURCE-MANIFEST.json 核验通过；原清单未改写 | [初始摘要核验](D:/CodexRuntime/yitong-universal-agent-platform/evidence/source-20261103T122230617768Z.json) |
| 模拟模型测试 | 正常取数 SUCCEEDED；工具 HTTP 503 和未绑定工具调用分别保留 PARTIAL；三场景验证通过 | [最终模拟测试报告](D:/CodexRuntime/yitong-universal-agent-platform/evidence/agent-smoke-20261103T123913163434Z/REPORT.md) |
| 真实指定模型 | DeepSeek 返回的模型名为 deepseek-flash；两次模型 HTTP 响应、一次本机只读工具 HTTP 请求；运行 SUCCEEDED，完成条件 satisfied | [最终运行](D:/CodexRuntime/yitong-universal-agent-platform/evidence/configured-agent-20261103T123913636254Z/run.json)、[事件](D:/CodexRuntime/yitong-universal-agent-platform/evidence/configured-agent-20261103T123913636254Z/events.json)、[链路核验摘要](D:/CodexRuntime/yitong-universal-agent-platform/evidence/configured-agent-20261103T123913636254Z/summary.json) |
| 记录持久化 | 已关闭数据库、重新打开，核对运行状态和全部事件相同 | 同批 summary.json 的 checks |
| 相关回归 | 200 项通过、14 项子断言通过、2 项跳过，0 失败、0 错误 | [测试日志](D:/CodexRuntime/yitong-universal-agent-platform/evidence/post-fix-integration-20261103T123746741Z/pytest.log)、[JUnit](D:/CodexRuntime/yitong-universal-agent-platform/evidence/post-fix-integration-20261103T123746741Z/junit.xml) |

最终真实模型运行编号：`run_81194f7cb6984ca9acaacec6dceb467e`。模型实际读取 GENERIC-001，回答 value=7，并标记 SYNTHETIC_TEST_ONLY。服务返回的两轮总用量为 1378 tokens；未配置费率，未把估算值或 token 数冒充实际账单。

回归范围是现有 integration_mvp 模块及本项目新增的配置服务测试入口。JUnit 中 216 包含 200 个普通通过项、14 个通过子断言和 2 个跳过项；不是 Core、Semantic、Studio 和银行业务的全量验收。

两项原有跳过保留：本机缺少指定桌面原件，未做实物导入校验；当前 Windows 身份不能创建符号链接，未执行该符号链接测试。没有取消或弱化这两个测试。

## 首轮问题、修复与版本

首次真实运行的技术链路成功，但模型将完成条件中的平台资产编号 generic-read 误解为另一项未提供的工具，最终回答与平台执行记录矛盾。因此，该轮只保留为原始发现，不作为修复后的回答验收结果。原运行及回答见 [首轮 run.json](D:/CodexRuntime/yitong-universal-agent-platform/evidence/configured-agent-20261103T123246241283Z/run.json)。

根因是执行引擎把基于资产编号的完成条件发给模型，却未给出资产编号与实际可调用函数名的对应关系。修复在模型上下文中加入固定绑定的 kind、assetId、version 与 functionName，完成判断继续由实际执行证据决定。

已先增加回归并取得原实现失败，再做最小修改；[原失败日志](D:/CodexRuntime/yitong-universal-agent-platform/evidence/capability-name-mapping-fix-20261103/red.log)、[修复后专项](D:/CodexRuntime/yitong-universal-agent-platform/evidence/capability-name-mapping-fix-20261103/green.log)、[修改前源码备份摘要](D:/CodexRuntime/yitong-universal-agent-platform/evidence/capability-name-mapping-fix-20261103/baseline.json) 均保留。

原导出提交为 0eb47d5b4a195df41dc5a01e9ce7710ce1a0cf4e；本地导出包不含 Git 历史。该次本机修订为 20261103-capability-name-mapping-r1，仅修改 platform/worker/integration_mvp/runtime.py 与其现有 test_runtime.py。765 个产品文件保持导入字节，2 个修订文件的摘要与当轮清单保留在 r1 归档。该次 767 文件聚合摘要为 `738995b28ac82918c304a74ae8b5586bbb3973d386c3db887b9bbdfcd8e365eb`；当前修订另见 SOURCE-REVISION.json。

## 运行入口与配置

在项目目录的 PowerShell 中执行：

```powershell
.\Test-Agent.ps1
.\Test-Agent.ps1 -Mode live
```

第一条使用明确标记的模拟模型；第二条使用用户指定的真实模型服务。配置与密钥文件位于 D:/CodexRuntime/yitong-universal-agent-platform/private/，由当前 Windows 用户及系统账户访问；源码与公开示例只包含密钥文件引用。现有 Store 对运行库内的凭据加密，分享用运行记录另做密钥泄漏检查。

首次环境安装因继承的 127.0.0.1:7890 代理拒绝连接失败。已实际验证该端口不可达、直连依赖源 HTTP 200，再用 Setup-TestRuntime.ps1 -DirectNetwork 完成锁定依赖安装。未改系统代理、依赖版本或原锁文件；[失败安装记录](D:/CodexRuntime/yitong-universal-agent-platform/evidence/setup-20261103T201838910+0800.log) 与成功记录都保留。

## 交付边界与未完成项

- 真实模型参与了执行；工具数据仍是明确标记的合成输入，工具服务是本机只读 HTTP 服务，没有接入真实银行业务或调用业务写入。
- 本轮核验通用测试链路及该样例回答，不构成模型业务质量、银行规则、业务批准或生产部署验收。
- 测试脚本运行期间提供临时 HTTP 夹具，结束后停止；运行与事件记录持久化在 D 盘。不把此入口描述成已启动的完整平台网页。
- 原 Studio/Core/Semantic/Worker 工作台、身份服务、旧机器快捷启动器及生产部署仍需后续恢复和验证。本轮未伪造其旧验证门禁，也未修改原历史状态说明。
- 启动阶段 Z: 未挂载；结束复核时已恢复为共享盘。归档目标是 Z:/屹通/项目/通用智能体平台/20261103-通用测试Agent闭环-r1/，归档完成以该目录 ARCHIVE-READBACK.json 逐文件摘要回读结果为准。
- 测试脚本生成的早期摘要包含归档待完成的阶段备注，不能替代交付时的回读回执；后续测试脚本只记录自身未执行归档，不推断盘符状态。
- D 盘本轮新建运行根约 178.77 MiB，其中环境 143.52 MiB、证据 33.28 MiB、运行数据 1.96 MiB；共享缓存没有事前独占快照，不虚报其本次增长量。运行环境和数据库继续在 D 盘；归档不包含真实密钥、活动凭据库或依赖副本。
- 修改前源码、失败证据、测试临时工作区和日志保留。当前没有执行删除，临时工作区在归档与引用关闭后才可另行回收；空间明细与引用见 SESSION-MANIFEST.json。
