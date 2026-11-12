# 理财贷款本体1.0.2云端更新

2026-11-12。用户指定`E:/屹通/项目/通用智能体平台/resources/wealth-loan-bank12-20261112/`为本次更新原件，并要求覆盖上传云端。已将1.0.2设为平台最新来源版本，保留1.0.0的固定内容和历史运行绑定。

- 平台本体：`wealth-loan@1.0.2`，DRAFT，摘要`4f4486e58569a00050f62eae5d7fb05743e347a254ead4ce148795128a0ea5f7`。
- 平台目录资产：`wealth-loan-source-1.0.2`。
- 云端资源根目录：`/opt/yitong-uap/full/resources/wealth-loan-1.0.2-20261112/`。
- 当前来源指针：`/opt/yitong-uap/full/resources/wealth-loan-current.json`。
- 原始ZIP：上述云端目录的`originals/wealth_loan-ontology-package-v1.0.2-20261112.zip`。
- ZIP SHA256：`8017a7584e0410385d4f4b7a4235cb1edcc72a20f9f14a715229bbe6d317879f`。

本次重新检查87个ZIP条目、86项manifest文件的长度和摘要，并回读验证云端92份文件。包内88项检查是来源已有报告，本次没有重新运行其业务验证器，也没有把该报告当作推荐端到端验收。

现有平台单个本体定义限制8MB。70份本体文件按原字节及摘要附入平台，共7,641,315字节；作为辅助契约的1,510,141字节银行OpenAPI单独保存在云端unpacked原路径，且在definition.source.supportingFiles保留路径、长度及摘要。完整原ZIP、全部87个条目均上传并验证，没有删改源包或放宽平台门禁。

源快照、TEST_ONLY_BANK_RECORDS、场景依据、DRAFT和函数设计状态均保留。静态银行实例仅作为上传来源，不载入活动银行事实；没有将构建时快照当成当前授权事实。

**本次仅更新本体来源。当前推荐能力包仍为`wealth-loan-recommendation-runtime@1.0.0`，运行适配器未切换到1.0.2。** 新版销售台账优先、政策分支选择、A94等规则调整尚未由本次上传进行执行器适配和真实模型验收。不得据“最新来源已上传”声称这些新行为已经运行生效。

当前平台API：`https://124.221.210.78:9443/platform/api`。`GET /ontology-bundles/wealth-loan`返回最新1.0.2及固定历史版本；指定`/versions/1.0.2`读取本次版本；`/versions/1.0.0`仍与更新前完全一致。管理入口为建设工作台“连接数据→业务概念与规则”。

实际回执见[cloud-receipt.json](E:/屹通/项目/通用智能体平台/resources/wealth-loan-cloud-20261112-v102/cloud-receipt.json)。173条已有目录资产、55个其他容器和5份业务网关配置不变；模型调用0、银行事实请求0、服务重启0。Z盘不可用，正式Z归档仍待完成。
