---
name: artifact-template-work-report
description: "Create a presentation using the 工作汇报 Work Report template and its retained reference file. Use when the user selects this template, names 工作汇报 Work Report, or explicitly invokes $artifact-template-work-report. 为扬州鑫焱电商设计团队创建的管理层工作汇报模板，适用于月度、季度、年中及年终复盘；用于呈现作图指标完成情况、重点工作落地成果、未达标项、流程卡点、协作问题、下阶段优化目标、落地举措与工作安排。视觉参考运动品牌电商调性，强调红黑白运动感、女性电商设计语境和常用图表表达。"
---

# 工作汇报 Work Report

Create a new presentation from this template. Keep the reference file unchanged.

## Workflow

1. Read `artifact-template.json` and resolve its paths relative to this skill directory.
2. Load [@presentations](plugin://presentations@openai-primary-runtime) and invoke its reference/template workflow with the retained file.
3. Treat the user's prompt and available sources as the content input. Do not invent facts merely to fill a template slot.
4. Clone or import the reference instead of replacing its visual system with generic defaults.
5. Render and verify the finished presentation, then return the final artifact.

## Fidelity

Preserve source slides, layouts, masters, typography, geometry, images, charts, tables, and recurring slide chrome.

User instructions control requested content and explicit deviations. The retained reference controls layout and formatting where the user has not requested a change.
