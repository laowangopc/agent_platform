# 银承汇票低风险准入 · 本体交付包 v1.1.0

| 项 | 值 |
|---|---|
| domainId | `bank_acceptance` |
| 本体名称 | 银承汇票低风险准入 |
| 版本 | v1.1.0 |
| 分类 | `risk` |
| 图标 | 🏦 |
| 来源运行 | `ontologys/run-20261029-091214` |
| 打包时间 | 2026-11-02 16:09 (Asia/Shanghai) |
| A-Box 实例 | 用户明确选择跳过（见 `audit/abox-decision.json`，`objects/` 为空） |
| 规模 | 19 个类型 / 295 个属性 / 24 条链接 / 85 条规则 / 11 个动作 / 14 个函数 |

## 包内结构

| 路径 | 说明 |
|---|---|
| `ontology/registry.json` | 本体注册表条目（id、名称、图标、分类、schema/rules 相对路径） |
| `ontology/bank_acceptance/metadata/ontology_info.json` | 基本信息：描述、领域范围、3 条能力问题 |
| `ontology/bank_acceptance/schema/ontology_schema.json` | T-Box 0.2：19 类型 / 295 属性 / 24 链接 |
| `ontology/bank_acceptance/rules/rule_clauses.json` | R-Box 0.4：85 条条款化规则 |
| `ontology/bank_acceptance/rules/action_def.json` | 事务性处置动作：11 个 |
| `ontology/bank_acceptance/rules/functions.json` | 自动判定/计算函数：14 个 |
| `ontology/bank_acceptance/objects/` | A-Box 实例目录（本次跳过，空） |
| `audit/tbox-rbox-review.html` | 双 Tab（T-Box / R-Box）审核页，浏览器直接打开 |
| `audit/tbox-rbox-freeze.json` | T-Box/R-Box 冻结确认记录 |
| `audit/tbox-rbox-validation.json` / `audit/validation-report.json` | 冻结前校验与工件校验报告 |
| `audit/source-map.json` | 规则/类型到原文的直接引文定位 |
| `audit/rule-group-decisions.json` | 规则组的可叠加/互斥/完备性判定 |
| `audit/abox-decision.json` | A-Box 跳过决策记录（基准日 2026-10-22） |
| `audit/*-suggestions.json`、`change-log.json`、`adjudication-log.json` | 待确认建议与已应用的变更/裁决记录 |
| `sources/` | 4 份原始输入：材料及专家规则清单.xlsx、签约审批数据.xlsx、实务口径梳理.md、判定口径补充.md |

## 规则分层分布

| 层 | 规则数 |
|---|---|
| `S1_主体资格校验` | 12 |
| `S2_授权与财务校验` | 47 |
| `S3_贸易背景校验` | 16 |
| `S4_保证金校验` | 10 |

## 放回平台使用

解压后把 `ontology/` 放到工作区的 `ontologys/run-<时间戳>/` 下，保持
`ontology/registry.json` 与 `ontology/bank_acceptance/...` 的相对布局，
「本体」菜单即可扫描到该条目。多本体合并时把 `registry.json` 的
`ontologies[]` 条目追加到目标注册表，并保留顶层 `default` 原值。

## 一致性说明

- `manifest.json` 记录包内每个文件的 sha256、字节数与行数，可离线校验完整性。
- 当前工件与冻结记录一致。
