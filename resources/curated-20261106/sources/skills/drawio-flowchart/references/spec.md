# 输入规格

自然语言解析由 Codex 完成，不要求用户重写为表格或 JSON。把已知信息整理为以下格式，再运行 CLI：

```json
{
  "title": "需求变更处理",
  "lanes": [
    {"id": "customer", "label": "客户"},
    {"id": "fde", "label": "FDE / 交付"},
    {"id": "engineering", "label": "研发与测试"}
  ],
  "nodes": [
    {"id": "start", "lane": "customer", "label": "提交需求变更", "type": "event"},
    {"id": "clarify", "lane": "fde", "label": "澄清影响范围与验收条件"},
    {"id": "decision", "lane": "fde", "label": "需求证据充分？", "type": "gateway"},
    {"id": "supply", "lane": "customer", "label": "补充样例及异常场景"},
    {"id": "build", "lane": "engineering", "label": "实现并执行回归验证"},
    {"id": "done", "lane": "customer", "label": "确认结果", "type": "event"}
  ],
  "edges": [
    {"from": "start", "to": "clarify"},
    {"from": "clarify", "to": "decision"},
    {"from": "decision", "to": "supply", "label": "否"},
    {"from": "supply", "to": "clarify", "label": "补充完成"},
    {"from": "decision", "to": "build", "label": "是"},
    {"from": "build", "to": "done"}
  ]
}
```

- `lanes`：数组顺序即从上至下的角色顺序；单角色流程可以省略。
- `nodes`：必填、非空。`id` 和 `label` 为字符串。`lane` 必须指向已有角色，单泳道时可省略。
- `type`：`task`（默认）、`gateway`、`event`、`subprocess`、`note`。
- `width`、`height`：可选像素尺寸，40–3000；默认按中文长度估算。长文本应使用完整原文并调整尺寸，不应静默截断。
- `order`：可选、有限数字，用于同角色输入顺序的布局提示。它不增加业务连接。
- `edges`：`from`、`to` 均须存在。`label` 默认为空，可指定唯一 `id`；不指定时按输入次序生成 `edge-1` 等。`dashed: true` 可设置虚线关系。
- 所有角色、节点、边 id 共用命名空间，不得重复，也不得使用 `0`、`1` 或 `__` 前缀。
- 支持重复端点的不同边、循环、空泳道和无边节点。原始节点和连接的数量、文字与语义必须保持完整。

只检查输入，不生成：

```powershell
python 'D:/codex-home/skills/drawio-flowchart/scripts/run.py' spec.json --validate-only
```

输出包括 `*.spec.json`、`*.dot`、`*.layout.drawio`、最终 `.drawio` / `.svg` / `.png`、真实渲染状态、指标和 `manifest.json`。
