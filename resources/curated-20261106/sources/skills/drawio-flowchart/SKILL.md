---
name: drawio-flowchart
description: 生成或修改可编辑流程图、中文业务流程图、泳道图和跨角色工作流。默认采用 Graphviz 固定角色泳道、draw.io 官方 libavoid 避障、边标签避让，并导出 drawio、SVG、PNG 和真实渲染指标。用户说“生成流程图”“画流程图”“泳道图”“把这段流程画出来”时使用。
metadata:
  version: "1.0.1"
---

# 日常流程图入口

把用户提供的自然语言、需求文档或已有流程整理成可编辑 `.drawio`。普通流程图、业务流程和泳道图优先用本技能，直接使用本技能的固定泳道、避障和标签处理脚本。

## 生成与检查

1. 保留原文中的角色、顺序、条件、分支、并行和返工回路。只在影响实际流程的歧义处询问；不得为了好看删除节点、连接、失败路径或标签。自然语言由 Codex 解析，CLI 接收规范化 JSON。
2. 根据 [规格与示例](references/spec.md) 写入新任务的 `spec.json`。有角色时按指定顺序设泳道；没有角色时可省略 `lanes`，使用单条流程带。节点 id、边 id 必须唯一，边可重复端点或形成回路。
3. 使用可靠 Python 和绝对脚本路径，工作目录不影响调用：

   ```powershell
   & 'C:/Users/Xiaoniba/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe' 'D:/codex-home/skills/drawio-flowchart/scripts/run.py' --doctor
   & 'C:/Users/Xiaoniba/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe' 'D:/codex-home/skills/drawio-flowchart/scripts/run.py' 'D:/CodexRuntime/<任务>/spec.json' --out-dir 'D:/CodexRuntime/<任务>/output' --name '业务流程'
   ```

   输出目录须为新建或空目录，脚本拒绝覆盖旧成果。默认依赖位于 `D:/CodexRuntime/drawio-tools`，也可用 `--runtime` 指定已部署目录。
4. 检查 `*.metrics.json` 并打开 PNG 或 SVG 进行视觉复核。退出码 0 表示本次确定性检查通过；退出码 2 表示已生成图但仍需修正，不可称通过。指标检查所有原始节点、中文标签、角色归属、连接 id、方向及连接标签是否保留，同时检查越界、穿节点、标签重叠及断线。
5. 有缺陷时按指标定位，对尺寸、顺序或标签位置作针对性调整，生成新的输出目录再验证。连线交叉数是披露指标，复杂回路不保证为 0；必要时按用户可理解的子流程拆分，保留完整关系。
6. 提供可编辑 `.drawio`、SVG、PNG 和指标路径。运行输入、中间图、失败记录及 manifest 留在任务目录；按当前项目归档规则交付，不把 D 盘临时目录称为已完成正式归档。

## 运行边界

- Graphviz 固定节点布局 → 官方 libavoid 仅调整连接 → 确定性边标签避让。后两步不得移动节点或改变业务结构。
- 当前运行时使用已校验 SHA-256 的官方 draw.io 渲染资源快照；浏览器强制离线，缺少资源即失败，不把流程内容发送至外部网站。捕获版本和当前验证结果记录在运行时 manifest，不把旧横评的零缺陷指标套用于新图。
- 图形使用 BPMN 风格时不等于 BPMN 2.0 可执行模型或语义认证。需要正式 `.bpmn` 时明确另行选择相应工具和校验。
- 编辑现有图时先保存原图，提取并核对其业务关系；局部文字或样式修改不必重排整图。只有用户要求布局调整时才重新生成。
- 依赖与来源见 [运行说明](references/runtime.md)。不要回退到已弃用的自制 `flowchart` 脚本。
