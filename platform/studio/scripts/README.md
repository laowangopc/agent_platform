# 双角色前端集中验收

`dual_role_browser_acceptance.py` 已准备，编写时未执行浏览器或调用 API。它使用项目已有的 Python Playwright 和本机 Chrome，不安装依赖、不重启服务。

集中测试启动服务、准备合成数据应用后执行：

```powershell
& D:/CodexRuntime/universal-agent-platform/venv/Scripts/python.exe D:/CodexRuntime/universal-agent-platform/src/studio/scripts/dual_role_browser_acceptance.py --package-id <合成验收应用标识>
```

凭据仅从 `UAP_BROWSER_BUILDER_TOKEN`、`UAP_BROWSER_OPERATOR_TOKEN` 或受保护的本地启动状态文件读取，不将令牌写入命令行。未提供普通业务用户令牌时，该角色的隔离验收明确记为 SKIP。没有指定 `--package-id` 时，只验证基本入口，不创建资产或会话。

脚本覆盖业务默认入口、普通业务用户的导航和接口访问、业务表单、会话创建及关闭、记忆笔记添加及删除、独立资产绑定候选包、全局导航未保存保护与放弃修改。它只创建独立草稿资产及会话，不修改已发布领域包；合成草稿和已关闭会话保留为验收记录。

`--execute-turn` 会额外执行一次会话任务，只允许无写动作、无需填写必填表单的确定性合成应用，不发送模型请求。默认不执行会话任务。该脚本不替代双人发布、模型质量、长任务恢复、撤权、外部写入和失败路径的专项测试。

结果写入新的 `evidence/dual-role-browser-*` 目录，包含 PASS／FAIL／SKIP、合成资产标识和截图；不覆盖旧证据。执行结束后，应将证据及对应源码一起交由集中验收归档。

补充：对 `browser-business-*` 且 classification=SYNTHETIC_ACCEPTANCE 的隔离应用，浏览器脚本会真实新建、编辑、删除自己的合成对象，并通过业务 facade 核对值和修订号；原始合成记录不修改。其他应用不执行对象写入。Ant Design 按钮名保留图标与中文间距的可访问性处理，下拉框使用实际选择器外层交互。
