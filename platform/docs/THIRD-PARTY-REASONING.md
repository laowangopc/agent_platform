# 本体解释开源依赖记录

本批继续使用 OWLAPI 5.1.20、HermiT 1.4.5.519、Jena 5.2.0 和 KIE 8.44.0.Final，增加未修改的 `net.sourceforge.owlapi:owlexplanation:5.0.1`，以及其依赖 `telemetry:5.0.0`。不将上游主分支当固定发布版本，不更换现有推理内核。

OWL Explanation 5.0.1 对应上游 commit `714372b6d60c8bb2af724beff6bad1c09c39c9be`。发布 POM 声明 LGPL-3.0；实际源文件另有 LGPL 2.1-or-later 头部声明。本项目保留发布声明、源码头部和上游许可原文，不在本记录中重写或放宽权利条款。完整下载地址、哈希及源文件位置见 `resources/ontology-reasoning/UPSTREAM-MANIFEST.json`。

这两个库以独立、可替换 JAR 保存于 Semantic 主 JAR 旁的 `lib/`，主 JAR 的 manifest classpath 引用它们，未将库代码并入平台自有文件。分发时必须一起保留依赖 JAR、对应未修改源码包、许可原文及本说明。接收者可替换对应兼容库；修改库时须重新核对适用源码交付要求。

上游 5.0.1 POM 使用 OWLAPI 5.5.1。本批排除解释库直接带入的 OWLAPI API/tools，由平台现有 distribution 固定为5.1.20；实际兼容性通过源码构建、HermiT 解释与再验证、隔离 HTTP 和打包后运行检查，而不是只比较版本号。

采用的是结论解释与不一致诊断算法；不引入另一套凭据、模型网关、业务数据库、调度器或插件市场。`telemetry` 是该库的本地度量支持依赖，不向模型或外部遥测服务开放凭据；Semantic 子进程仍移除环境中的凭据变量，远程本体导入禁用。

EVEE 本次只作为逐步推导证明的后续候选，未安装、未集成，也不作为本批已验证能力。当前产品显示的是经过充分性复核的依据图，不是完整证明树。
