---
name: bank_acceptance_review
version: 1.5.4-candidate
entry: scripts/generate_report.py
requires: []
---
# 银承审核 Skill 1.5.4-candidate

这是从原1.5.3受控衍生的开发候选，未测试、未启用、未业务审核。
固定依赖 bank_acceptance / v1.1.1-candidate，执行适配器 bank-acceptance-family-v1；本体使用方式 rules。
只使用本次平台question、固定业务连接和MVP_MANAGED_TOKEN；无内置Token、文件/历史环境凭据兜底，不落明文密钥。
缺失材料默认unknown。没有真实响应字段到TBox事实的显式映射时不得宣称完成本体闭环。
实际运行须先由管理员提供入口、信任、固定本体库版本、连接和业务事实映射；建议配置见candidate-config.json。
