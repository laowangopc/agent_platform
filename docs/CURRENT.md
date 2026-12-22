# 当前状态（CURRENT）

本文件回答四个问题：**当前发行是什么、从哪里进入、各组件是什么版本、还有哪些已知缺口**。
它是项目"当前状态"的唯一入口；按日期记录的历次发布与交接条目已原样归档到 `docs/history/`，其中的约束继续有效。

最后更新：2026-12-09。版本表由脚本从源文件生成，CI 会校验它与源码一致；其余内容手工维护，每次发布或期次状态变化时同步更新。

## 1. 现状：两条线

| | 重构后的私有化交付（仓库 main） | 线上 124.221.210.78（重构前的发行） |
| --- | --- | --- |
| 是什么 | `platform/deploy` 的 Docker Compose 交付，`uapctl` 安装、升级、备份、恢复、回退、离线包 | 2026-11-04 起部署在共享主机上的完整平台：Core、Studio、Worker、Semantic、Temporal worker、独立 PostgreSQL、Keycloak、OPA、MinIO、Super-agent 与 DSH Team |
| 状态 | **尚未正式发布，也没有部署到任何服务器。** 第 1～3 期（可观测性部分）和第 5 期的大部分已在源码中完成并通过测试；正式发布还差人工版权审查（见第 4 节）；性能基线 2026-12-12 复测已达标（门禁 `measuredCapacity` PASSED），其余门禁证据要在正式发版时用同一批镜像重新产出 | 据仓库记录，最后一次后台发行是 `20261112T043552632384Z-product-recommendation-v1`（`legacy/交付/产品推荐-20261112/FINAL-HANDOFF.json`）；Studio 静态界面的最后记录是 2026-11-08 的各项修订（`docs/history/` 中的 AGENTS 条目）。**本文件没有在线核验线上状态** |
| 切换 | 按用户决定（2026-11-28）：正式发布之后，才把线上切换到重构后的交付形态 | 切换前不改线上 |

重构的目标模型和各期范围见 [重构总体方案](重构总体方案-20261113.md)；架构决策见 [ADR 索引](adr/README.md)。

## 2. 入口

| 内容 | 位置 |
| --- | --- |
| 私有化交付手册（安装、升级、备份恢复、离线包、门禁、CI、对象存储、银行扩展、可观测性） | [docs/私有化交付手册-20261113.md](私有化交付手册-20261113.md) |
| 业务人员与平台管理员操作手册 | [platform/docs/操作手册-业务人员与平台管理员.md](../platform/docs/操作手册-业务人员与平台管理员.md) |
| 架构决策 ADR 0001～0007 | [docs/adr/](adr/README.md) |
| 重构总体方案与各期状态 | [docs/重构总体方案-20261113.md](重构总体方案-20261113.md) |
| 统一调用接口 `/api/v1` | [docs/智能体统一调用接口与渠道迁移-20261113.md](智能体统一调用接口与渠道迁移-20261113.md) |
| 本地全量验证 | `python3 platform/local/central_verify.py --profile full` |
| 持续集成 | `.github/workflows/ci.yml`（各 job 与本地步骤的对应关系见交付手册 §7.1.1）；编排组件契约 `.github/workflows/orchestration-contract.yml` |
| 源码修订记录 | `docs/source-revisions/` |
| 重构前的旧运行栈（只读归档） | `legacy/`，说明见 `legacy/LEGACY.md`；历史证据在 Git LFS 中 |
| 线上入口（重构前的发行） | `https://124.221.210.78:9443/platform/`；Core API `/platform/api`；OIDC `/identity/realms/uap`。账号与口令不写入仓库 |

## 3. 版本

<!-- BEGIN GENERATED: versions (platform/scripts/current_versions.py --write) -->
### 交付镜像（Compose 文件中固定的标签）

| 镜像 | 使用它的 Compose 文件 |
| --- | --- |
| `pgvector/pgvector:0.8.0-pg16` | compose.yaml |
| `uap/semantic:1.0.0` | compose.yaml |
| `uap/worker:1.0.0` | compose.yaml, compose.worker-host.yaml |
| `uap/dsh-host:1.0.0` | compose.yaml |
| `uap/core:1.0.0` | compose.yaml |
| `uap/studio:1.0.0` | compose.yaml |
| `temporalio/auto-setup:1.27.2` | compose.yaml |
| `temporalio/ui:2.36.0` | compose.yaml |
| `quay.io/keycloak/keycloak:26.3.4` | compose.yaml, compose.production-observability.yaml |
| `openpolicyagent/opa:1.4.2-static` | compose.yaml, compose.worker-host.yaml |
| `uap/objectstore:2025-04-22` | compose.yaml |
| `alpine:3.21.3` | compose.yaml |
| `uap/core-banking:1.0.0` | compose.banking.yaml |
| `uap/banking-mock:1.0.0` | compose.mock.yaml |
| `nginx:1.28.0-alpine` | compose.multi-host.yaml, compose.production.yaml, compose.worker-host.yaml |
| `otel/opentelemetry-collector-contrib:0.128.0` | compose.observability.yaml |
| `jaegertracing/jaeger:2.6.0` | compose.observability.yaml |
| `prom/prometheus:v3.4.1` | compose.observability.yaml |
| `prom/alertmanager:v0.28.1` | compose.observability.yaml |
| `grafana/grafana:12.0.2` | compose.observability.yaml |
| `uap/worker-pdf:1.0.0` | compose.pdf.yaml |
| `quay.io/oauth2-proxy/oauth2-proxy:v7.12.0` | compose.production-observability.yaml |
| `uap/worker-query:1.0.0` | compose.query.yaml |

### 平台镜像的运行基础镜像（各 Dockerfile 最后一个 FROM）

| Dockerfile | 基础镜像 |
| --- | --- |
| `Dockerfile.banking-mock` | `python:3.12.12-slim-bookworm` |
| `Dockerfile.core` | `eclipse-temurin:21.0.9_10-jre-jammy` |
| `Dockerfile.dsh` | `node:24.11.1-bookworm-slim` |
| `Dockerfile.objectstore` | `debian:bookworm-slim` |
| `Dockerfile.semantic` | `eclipse-temurin:21.0.9_10-jre-jammy` |
| `Dockerfile.studio` | `nginx:1.28.0-alpine` |
| `Dockerfile.worker` | `python:3.12.12-slim-bookworm` |
| `Dockerfile.worker.pdf` | `python:3.12.12-slim-bookworm` |
| `Dockerfile.worker.query` | `python:3.12.12-slim-bookworm` |

### 组件与关键依赖

| 组件 | 版本 | 来源 |
| --- | --- | --- |
| Core | 1.0.0（spring-boot-starter-parent 3.5.16） | `platform/core/pom.xml` |
| Semantic | 1.0.0 | `platform/semantic/pom.xml` |
| Worker | 1.0.0；temporalio 1.34.0、fastapi 0.161.1、uvicorn 0.54.0、psycopg 3.3.6、pydantic 2.14.1、httpx 0.28.1、opentelemetry-sdk 1.45.2 | `platform/worker/uv.lock` |
| Studio | react 19.2.0、antd 5.27.6、vite 7.1.12、typescript 5.9.3 | `platform/studio/package-lock.json` |
| DeepSeek Harness | 0.2.3-alpha.4（运行时 `deepseek-harness@0.2.3-alpha.4/uap-v1`，Node 24.11.1） | `platform/collaboration/orchestration.lock.json` |
| Super-agent | `deepseek-ai/dsh-superagent-prototype` 提交 `8c32a9dc5d72c033816c6a8110b37f40cf94fba4`（适配器 `superagent-8c32a9d`） | `platform/collaboration/orchestration.lock.json` |
<!-- END GENERATED: versions -->

## 4. 已知缺口

| 缺口 | 现状 | 出处 |
| --- | --- | --- |
| 性能基线 | **2026-12-12 复测已达标**（沙箱 4 vCPU、15 GB，Mock，100 个已认证的 BUSINESS_USER 账号、20 个在线、100 个任务并发 5，确定性应用、不调用模型）：任务提交 `POST /api/business/apps/{id}/tasks` p95 294 毫秒（p50 79 毫秒，最大 5815 毫秒，出现在开头并发新建快照时），读接口 p95 18～129 毫秒，事项状态 `GET /api/business/tasks/{id}` p95 52 毫秒，失败 0；门禁 `measuredCapacity` 为 PASSED。改法：数据没变时复用最近的 READY 业务快照（同租户、包、版本、内容摘要；复用前按当前本体复核重新判定控制门禁），100 次提交只新建 5 份快照。对照：2026-12-11 首测任务提交 p95 3117 毫秒，未达标。复用条件：快照由与当前相同的 Core 构建（Core jar 及扩展 jar 的摘要）、语义引擎构建和引擎快照存储投影，跨 Core 重启、跨同版本的多个 Core 实例都能复用；任一构建升级或引擎数据卷更换后，第一次提交重新投影；构建未知时（不是从交付镜像的 jar 运行，或读不到引擎 `/health`）只复用本进程建的快照。2026-12-12 已在完整 Compose 栈（交付镜像、PostgreSQL、两个 Core 副本）上实测：14 次提交只投影 1 份快照，重启 Core、扩到两个副本、重启语义引擎后都按构建复用。这是沙箱数字，客户现场要在自己的硬件上复测。**2026-12-21 核对第 3 期“索引、连接池、目录缓存”**：索引补了 6 个（迁移 V33：`agent_runs` 按提交人、状态、快照、更新时间，协作事件和文件按任务；PostgreSQL 上用 EXPLAIN 核对查询计划走了索引）；连接池全部显式配置（Core Hikari 池 `uap-core`，取连接超时 10 秒；PostgreSQL `max_connections` 调到 250；Keycloak 池从默认 100 收到 20；`uapctl check` 按 Worker 副本数核对连接总数；知识库请求和 Harness 检查点原来每次新建连接，同日改为每个 Worker 进程各一个连接池）；目录缓存评估后不做（理由见重构方案第 3 期）。这次没有重跑容量测试，下次发版复测时一并验证 | 重构方案第 3 期；交付手册 §8.3.1、§11 第 1 条；`docs/source-revisions/20261211-performance-baseline-v1.json`、`20261212-snapshot-reuse-v1.json`、`20261212-snapshot-reuse-build-identity-v1.json`、`20261221-phase3-db-performance-v1.json`、`20261221-worker-async-pools-v1.json` |
| 业务用户只开放了提交、跟进本人事项、智能助理、三项只读功能和本人的变更与工单 | 2026-12-12 起，只有 BUSINESS_USER 角色的账号可以查看已授权应用、提交一次性事项、跟进本人事项并下载成果；2026-12-16 起还可以使用智能助理（本人会话，发问按 `business.submit` 检查，不放开 `harness.manage`）；2026-12-17 起可以只读使用自助查询、应用内业务页面和项目协作（只列出 ADMIN 已把本人加入的项目），这三项的写操作仍返回 403；2026-12-18 起可以在"变更与工单"发起本人的事项，经他人审核后本人执行，并在"待对账"跟进（业务用户的事项至少一级审核；查询源系统回执仍由 ADMIN 处理；审核和材料登记不开放）；同日起银行应用也对业务用户开放：银行参考本体 1.0.2 与领域资产 1.1.3 只在读取角色中增加 BUSINESS_USER，OPA 给业务用户 `ontology.read`，Core 为这类账号已获授权的运行解析应用自带的连接绑定时不再要求 `connection.read`（该权限仍不开放），已部署 1.1.2 的环境要先发布本体 1.0.2 再部署 1.1.3 应用（§8.9）。OPA 默认策略与 Core 的接口白名单共同限定这一范围。2026-12-21 起，银行扩展的理财与贷款助手也对业务用户开放：只在智能助理中使用，按 `business.submit` 检查（员工仍按 `run.manage`），客户范围由银行接入配置中的 `subjectCustomers` 登记决定，`/api/banking/*` 仍不开放。使用自定义 OPA 策略的客户需要补规则（`business_user_reads` 共 13 项，含 2026-12-17 新增的 `analytics.read`、`analytics.query`、`collaboration.read` 和 2026-12-18 新增的 `ontology.read`），并加上 2026-12-18 新增的写入规则：审核通过且 `changeRequestVerified` 为真的变更申请 | 交付手册 §8.9；`docs/source-revisions/20261212-business-user-access-v1.json`、`docs/source-revisions/20261216-business-user-assistant-v1.json`、`docs/source-revisions/20261217-business-user-readonly-v1.json`、`docs/source-revisions/20261218-business-user-change-v1.json`、`docs/source-revisions/20261218-business-user-bank-apps-v1.json`、`docs/source-revisions/20261221-business-user-bank-assistant-v1.json` |
| 人工版权审查 | 需要法务签署，包括 MinIO（AGPL v3.0）和 Grafana（AGPL v3.0，只在 `--observability` 叠加层中）的结论 | 交付手册 §11 第 1、3 条；`docs/法务审查材料-镜像与组件许可证-20261119.md` |
| 正式发布 | 上面两项完成前，只能用 `uapctl drill` 演练，不能产出正式包 | 交付手册 §11 第 1 条 |
| 可观测性告警阈值 | 告警阈值是初始值，要在性能基线建立后按客户调整。Grafana、Jaeger 的生产入口（网关子路径 + Keycloak 登录 + 仅平台管理员）已于 2026-12-11 完成，见交付手册 §8.5 | 交付手册 §11 第 5 条 |
| Worker 多实例 | 2026-12-16 起支持同一台主机多个副本（`UAP_WORKER_REPLICAS`，1～8）：取消请求跨副本送达、防重复检查跨副本串行、调用节点耗时按数据库时钟、Core 每 10 秒重新解析 Worker 地址。2026-12-21 起副主机可以只运行 Worker（`--multi-host` / `--worker-host`）：`worker-data` 放在客户的 NFS v4.1 共享目录，Core 按 `UAP_WORKER_URLS` 轮流分发，只在连接没建立时换下一台；只支持 Live 和标准 Worker 镜像，没有在真实多主机和 NFS 上演练。同日起主机之间全部走双向 TLS：客户集群 CA 给每台主机签一张证书，`cluster-gateway` 转发 Temporal、MinIO、Core、语义服务和副主机 Worker，PostgreSQL 自己要求 TLS 和集群证书，`check` 在内存里握手核对证书；所有端点按客户提供的 CRL 拒绝已吊销的证书，`uapctl cluster-refresh` 不重启容器更新 CRL，CRL 过期会中断主机之间的连接，不支持 OCSP | 交付手册 §8.3、§8.3.2、§11 第 4 条；`docs/source-revisions/20261216-worker-replicas-v1.json`、`docs/source-revisions/20261221-worker-multi-host-v1.json`、`docs/source-revisions/20261221-cluster-tls-v1.json`、`docs/source-revisions/20261221-cluster-crl-v1.json` |
| 依赖漏洞 | 2026-12-09 逐个评估：已升级 pypdf、soupsieve、pgjdbc、ws，语义引擎 jackson-databind 升到 2.18.12，Core 与银行扩展的 Spring Boot 升到 3.5.16；复扫 trivy 严重级 0 个、高危 4 个，pip-audit（OSV）0 个，npm audit 0 个。剩余 4 个 DSH 运行时 undici 已于 2026-12-12 随 DeepSeek Harness 升到 0.2.3-alpha.4 消除（新适配器 `dsh-0.2.3`，团队运行时移植到 subagent 接口），trivy 高危 0 个；另有 temporalio 内置的 Rust zip 只能随 temporalio 升级 | 交付手册 §7.1.1 |
| 评测集自动回归 | 已完成两层（2026-11-28）：规则黄金用例 352 条（`ci.yml` 的 `eval-rules`；同一 job 中，`PackageOntologyIT` 经 Core 校验 `examples/` 和 `banking/packages/` 的本体，2026-12-10 加入），确定性执行用例（`delivery-build.yml` 的 `domain-evaluation`，3 个领域 8 个应用）。模型回答质量评测仍只在发版时用真实模型执行。2026-12-18 查明 `domain-evaluation` 中 Core 反复被 1500m 上限强杀的原因：新内核（7.0，cgroup v2）上 JDK 21.0.9 识别不到容器上限，堆上限按整机算到 10 GB；现在 Core 和语义服务经 `deploy/jvm-entrypoint.sh` 把容器上限传给 JVM，修复后 CI 中 Core 峰值 972 MB | 交付手册 §1、§7.1.1；`docs/source-revisions/20261218-jvm-container-limit-v1.json` |
| 业务资产化与策略治理 | 第 4 期进行中。第 1～3 块已完成：推荐规则的条件绑定已移入领域包资产；排序去掉营销分，结果补齐被拒绝和未知的候选，并支持多样性约束；排序策略改由 Core 策略注册表管理，须独立审批、签名，在生效期内启用，可回滚（推荐包 1.1.6；2026-12-21 工具门禁迁到 PostgreSQL 后为 1.1.7，规则与 1.1.6 相同，交付手册 §8.6）。多样性约束需要发行机构或产品族数据：2026-12-21 起，发行机构按银行数据契约读取（登记产品的 `issuer_id`，没有时取产品的 `issuer`），但现有银行数据中这两个字段都为空；产品族契约里还没有，需要银行扩展。所以基线策略还没有启用这项约束。策略注册表在建设工作台有“推荐策略”页面（登记、提交、另一人复核、启用、回滚、退役，操作手册 3.16），只有业务人员（OPERATOR）角色的账号切换到建设工作台后只看到这一页，用于启用和回滚；2026-12-21 起签名改为 Ed25519，私钥只在 Core，Worker 只拿公钥，银行可以用公钥和 openssl 离线核验（交付手册 §8.6），旧的 HMAC 签名版本仍可查看但须重新审批；签名密钥可以轮换（`uapctl init --rotate-strategy-key`），旧公钥在过渡期内仍被信任，运维移除后，旧密钥签的版本须重新审批。第 4 块（本体相关，5 项）已完成：② SHACL 按严重级别判定、① 关系一等对象与 OWL 关系公理（语义引擎统一生成）、③ 推理依据中的关系公理翻成中文、⑤ WrenAI 受控问数（可选镜像，`--governed-query`，交付手册 §8.7；第一期只执行 PostgreSQL）、④ 从数据源起草对象模型（PostgreSQL、SQLite、CSV；数据核实只返回汇总数字；交付手册 §8.8）已完成；离线生成脚本和 3 个领域包已改用同一生成器，9 个关联字段显式声明为 `relationships[]`（领域资产 1.1.2、银行包 1.0.2、示例包 1.0.1，旧版本保留），CI 检查提交的包与生成器输出一致。第 4 期第 4 块全部完成 | 重构方案第 4 期 |
| 银行推荐工具的门禁数据 | 2026-12-21 起在 PostgreSQL（`uap_worker` 库 `gates` 表），每个阶段跨进程、跨主机只认领一次；旧 SQLite 文件首次启动时一次性导入。用户选择共享文件系统做跨主机后推翻了之前“留在 SQLite”的决定；门禁代码摘要被推荐包固定，所以发布推荐包 1.1.7 | 交付手册 §8.3 |
| 旧运行栈回归测试 | `legacy` CI job 只出报告（ADR 0002）。2026-12-11 起全部通过（135 通过、4 跳过）：`test_live_agent` 的 2 个失败是因为联调脚本要求 `platform/` 与 2026-11-03 导入基线逐字节一致，改为只检查运行前后源码摘要不变；另一个测试不再在 Linux 上生成相对的 `D:/` 目录 | `.github/workflows/ci.yml` |
| 产研平台迁到 `/api/v1` | 2026-12-21 起，`/api/v1` 有产研适配器 `product-studio`：产研以登记的渠道身份调用 4 个产研智能体，执行仍在 Worker 的产研引擎中，输出契约和工件封存与旧接口相同；渠道 id 须与 Worker 中的调用方 id 相同；提供新旧接口对照脚本 `product_channel_compare.py`。还没有用真实产研服务和真实模型做对照，产研侧也还没有切换，旧入口 `/api/open/v1` 保持不变 | `docs/智能体统一调用接口与渠道迁移-20261113.md` 第 4 节；交付手册 §8.10；`docs/source-revisions/20261221-product-studio-channel-v1.json` |
| Z 盘正式归档 | 多轮交付的 Z 盘归档仍待挂载后完成 | `docs/history/` 中的 AGENTS 条目 |

## 5. 怎么更新本文件

- 第 3 节只能由脚本生成：`python3 platform/scripts/current_versions.py --write`。CI（`lint-changed` job）运行 `--check`，与源码不一致时挡合并。
- 第 1、2、4 节手工维护：发布、部署、切换或期次状态变化时同步修改，并在修订记录中注明。
- 不在本文件里写账号、口令、密钥或客户数据。
