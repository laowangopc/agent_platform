---
name: artifact-template-ms-solution
description: "Create a presentation using the 明数科技方案介绍 MS Solution template and its retained reference file. Use when the user selects this template, names 明数科技方案介绍 MS Solution, or explicitly invokes $artifact-template-ms-solution. 基于明数科技与维知视觉规范，创建结构清晰、逻辑连贯、具有高级科技感的客户方案介绍PPT，适用于数智化、智能体、运营服务与企业技术服务场景。"
---

# 明数科技方案介绍 MS Solution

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
