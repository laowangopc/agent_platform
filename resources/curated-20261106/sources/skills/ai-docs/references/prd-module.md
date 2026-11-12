# PRD Module

Use this module for PRD, SRS, product requirements, feature specs, OpenSpec-style behavior, acceptance criteria, data dictionaries, and product changes.

## Required Structure

Prefer `assets/prd-templates/prd-template.md` for complete documents.

Use the parts that matter to each feature; explicitly mark a material dimension inapplicable rather than inventing UI, rules, or APIs for a backend-only or document-only request. A short feature brief does not need a full PRD shell.

Each implementation-ready feature should include:

- 功能编号: `F-{MODULE}-{NUMBER}`
- 功能名称
- 所属模块
- 适用端
- 适用角色
- 关键词
- 功能说明
- 业务规则
- OpenSpec-style Given/When/Then scenarios
- 页面交互
- 数据字段
- 权限规则
- 状态流转
- 异常处理
- 验收标准

For product decisions, also distinguish user problem and evidence, intended outcome, in/out of scope, priority, dependencies, success measurement, and rollout/rollback conditions when applicable. Separate must-have behavior from optional scope; do not invent targets or analytics baselines.

## Writing Rules

- Use `MUST`, `SHOULD`, `MAY`, and `MUST NOT` for enforceable behavior.
- Give every important rule an `R-{MODULE}-{NUMBER}` ID.
- Give every scenario an `S-{MODULE}-{NUMBER}` ID.
- Keep business rules separate from UI interaction and interface fields.
- Add keywords and aliases for knowledge-base retrieval.
- Give acceptance criteria `AC-{MODULE}-{NUMBER}` IDs; specify observable result, conditions, and evidence. Cover applicable denial, missing-data, boundary, retry/concurrency, state, and integration failures alongside the happy path.
- Define an ID once using a leading heading (`### F-DEMO-001 Name`, `##### S-DEMO-001 Scenario: Name`) or a list such as `- AC-DEMO-001: observable result`. Tables may index these IDs without redefining them. Refer explicitly to separately defined scenarios/acceptance if a feature is split across files.
- Given/When/Then scenarios are a behavior notation. Use an OpenSpec project's actual schema/workflow only when that toolchain is present and requested; do not call ordinary Markdown an OpenSpec installation.

## Validation

For Markdown PRDs, run:

```bash
python scripts/validate_prd.py path/to/prd.md --report checks.json
python scripts/validate_prd.py path/to/feature.md --profile feature
python scripts/validate_prd.py prd.md rules.md --trace traceability.json --format json
```

Profiles: `prd` checks the full document headings; `feature` checks feature/scenario/acceptance links without requiring a PRD shell; `document` checks IDs and declared traceability only. Pass all files sharing an ID namespace together. Document references outside the supplied files in `external_ids` with their location/reason; external IDs do not satisfy scenario/acceptance coverage.

The checker ignores fenced examples and HTML comments. It checks duplicate definitions, unresolved IDs, each scenario's nonempty Given/When/Then and order, feature-to-scenario/acceptance links, and optionally traceability completeness and local source hashes. It does not determine whether expected results are correct, conflict-free, sufficient, or approved. Exit `0` means no detected errors (warnings may remain), `1` means defects (or warnings under `--strict`), `2` means invalid input/tool failure. Do not use `--strict` as a claim of semantic validation.
