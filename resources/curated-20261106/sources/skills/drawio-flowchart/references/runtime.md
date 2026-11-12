# 本机运行时与来源

- 全局入口：`D:/codex-home/skills/drawio-flowchart`。
- 共享运行时：`D:/CodexRuntime/drawio-tools`，其中 npm 锁定文件管理 Graphviz WASM 2.36.0 和 Playwright Core 1.64.0。
- draw.io：官方 `app.diagrams.net` 页面静态资源及 libavoid，已在部署时完整捕获，版本和 HAR SHA-256 见 `renderer-info.json`。运行时只从此快照重放，强制离线。
- 浏览器：本机 Chrome；可用 `DRAWIO_CHROME` 指定其他 Chrome 可执行文件。
- `run.py --doctor` 检查依赖、浏览器和渲染快照哈希；它不代表新案例已经绘制或验收。

增强脚本从 2026-11-03 的固定泳道 / 官方 libavoid / 标签避让横评中提取并参数化，运行时不引用横评工作目录，也不覆盖横评输入或结果。默认入口独立运行，不依赖 Agents365 原版技能或其启动包装器；2026-11-05 用户已决定停用原版。

历史横评曾使用 Agents365-ai/drawio-skill v3.4.2（提交 `701e72833273525c17abe5511e544da2db51265d`）作为对照。保留历史来源说明不代表它仍是日常依赖。官方 draw.io 渲染器及其第三方代码按其原始许可使用，保留在本机运行依赖中，不把快照当作自制实现。
