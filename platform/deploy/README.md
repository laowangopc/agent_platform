# Deployment and operations

## Observability (ADR 0007)

* Instrumentation is always in the services; nothing is exported without `--observability`.
  * Core: server spans, client spans for its JDK-HttpClient calls (Worker, Semantic, OPA), `X-Request-Id` on every
    response (kept when well formed, otherwise generated) in logs and error bodies.
  * Worker: FastAPI, httpx, Temporal (`TracingInterceptor`), Harness nodes, model calls, tool calls.
  * Semantic: a server span joining the caller's trace (OpenTelemetry SDK, OTLP metrics).
  * DSH host: no SDK; Core stores the creating request's `traceparent` with each collaboration task and the host
    sends a child of it on its calls back to Core.
* Metrics on the internal port 9464 in every deployment: Core `/actuator/prometheus`, Worker and temporal-worker
  `/metrics`. Never routed by the gateway or published.
* `--observability` (`compose.observability.yaml`, configuration in `deploy/observability/`) adds the OpenTelemetry
  Collector, Jaeger (7 days), Prometheus (15 days, 10 alert rules), Alertmanager (optional webhook
  `UAP_ALERT_WEBHOOK_URL`) and Grafana (3 dashboards, AGPL-3.0: see the legal review material). UIs bind to
  `UAP_BIND_IP` only (ports 8183-8186). `UAP_OTLP_FORWARD=otlp` + `UAP_OTLP_FORWARD_ENDPOINT` also forwards to the
  customer's own OTLP endpoint (needs `--egress`). It is a site overlay: an upgrade can add or drop it. Its data is
  diagnostic and not in platform backups.
* `--production --observability` also selects `compose.production-observability.yaml`: Grafana and Jaeger under
  `https://<Studio host>/observability/` behind oauth2-proxy (MIT; Keycloak sign-in with the confidential client
  `uap-observability`, which the one-shot `observability-client` container creates or updates on every start) and a
  per-request Core check (`/api/observability/access`, platform ADMIN only). Grafana uses auth proxy with the platform
  user id Core returns, Viewer role, and trusts only `UAP_GATEWAY_IP`, reached through the backend-only alias
  `grafana-gateway`; other containers get addresses from `UAP_BACKEND_DYNAMIC_RANGE`. Secrets:
  `UAP_OBSERVABILITY_COOKIE_SECRET`, `UAP_OBSERVABILITY_CLIENT_SECRET`. The loopback ports stay as break-glass entry.
* Not in any span: prompts, model output, tool arguments, credentials, headers, URL query strings. Two filters:
  the Worker's `SafeSpanExporter` allow-list and the Collector's redaction processor.

## Banking extension is a separate module and image

* `platform/core-banking` holds the banking agent adapter, the bank-customer end-user binding and the `/api/banking`,
  `/api/external/banking` routes. The standard `uap/core` image has none of it (those routes return 404).
* Core starts through Spring Boot's PropertiesLauncher; jars in `LOADER_PATH=/app/extensions` (empty in `uap/core`) join
  the classpath and Core's component scan. The `core-banking` target of `Dockerfile.core` (`uap/core-banking`) adds the
  extension jar there.
* `--banking` selects `compose.banking.yaml` (Core from `uap/core-banking`) for every `uapctl` command, and
  `offline-export --banking` bundles that image. Mock deployments always include it.
* Upgrading a deployment from before the split (whose Core contained banking): add `--banking` and use a bundle exported
  with `--banking`. An upgrade may add the extension; it refuses to drop an installed one.
* Build and test both: `mvn -pl core-banking -am verify` from `platform/` (reactor `platform/pom.xml`; no install step).
* `server/` moved to `legacy/` (read-only archive, Python package `legacy`); it is not part of this delivery.

## Workbench data on PostgreSQL

* The workbench (`integration_mvp`: assets, credentials, runs, spans, events, artifact records, audit, conversations)
  now lives in the `uap_worker` database, one schema per tenant root (`wb_` + 32 hex).
  * The schema name is created when the tenant root is first opened and kept in `<root>/private/state-schema`, next to
    the tenant's credential key. Back up and restore the Worker volume and the database together (`uapctl backup` does).
  * Credentials keep their ciphertext, nonce, tag and version; they are still decrypted with the tenant's key file.
  * A tenant's `state.sqlite3` is imported once, on first open (`worker_state_imports`: `workbench:<schema>`); the file
    stays in place and asset paging cursors stay valid.
  * Writers of one tenant are serialized across Worker processes (advisory lock), so versions and event sequence
    numbers never collide or skip.
* **Runs are recovered by lease** (`UAP_WORKBENCH_RUN_LEASE_SECONDS`, default 45; heartbeat every 15 s). When a Worker
  stops, its unfinished runs become UNKNOWN once the lease expires (about 45 s), and are never re-run. Runs of other
  live Workers are untouched. Earlier releases marked every unfinished run UNKNOWN as soon as a Worker started.
* The recovery check gains `workbenchTenantSchemas`; the delivery drill writes a workbench asset and an encrypted
  credential before the upgrade and reads both back afterwards.
* Database connection budget (2026-12-21): PostgreSQL runs with `max_connections=${UAP_POSTGRES_MAX_CONNECTIONS:-250}`
  and every service that shares it has an explicit pool: `UAP_CORE_DB_POOL_SIZE` (10, Hikari pool `uap-core`, 10 s
  acquire timeout); per Worker replica and for `temporal-worker`, `UAP_WORKER_DB_POOL_SIZE` (10, state),
  `UAP_KNOWLEDGE_DB_POOL_SIZE` (4) and `UAP_HARNESS_DB_POOL_SIZE` (4, checkpoints; a turn holds a connection only while
  it reads or writes one); `UAP_TEMPORAL_DB_MAX_CONNS` (20, default and visibility stores) and
  `UAP_KEYCLOAK_DB_POOL_MAX_SIZE` (20; Keycloak's own default of 100 equals the PostgreSQL default limit). `uapctl check`
  rejects a configuration whose pools plus 10 for backup/administration exceed the limit; the defaults need 242 of 250
  at 8 replicas. `uap_worker_db_pool` carries a `pool` label (`state`, `knowledge`, `harness`).
* Workers on secondary hosts (2026-12-21, delivery manual §8.3.2): the main host adds `--multi-host`
  (`compose.multi-host.yaml`: `worker-data` on the customer's NFS v4.1 share; `cluster-gateway` publishes Temporal,
  MinIO, Core and the semantic service on `UAP_CLUSTER_BIND_IP` behind mutual TLS; PostgreSQL is published there from
  its own `postgres-publish` network and requires TLS with a cluster certificate for everything arriving that way; Core
  sends Worker requests round-robin to the local Worker and the `https://<host>:8443` entries of
  `UAP_REMOTE_WORKER_URLS`, moving on only when no connection could be opened). Each secondary host copies the
  environment file, adds `UAP_WORKER_HOST_BIND_IP`, `UAP_WORKER_HOST_S3_ENDPOINT` and the `UAP_CLUSTER_FINGERPRINT` the
  main host's `check --multi-host` prints, points the certificate files at its own certificate, and runs
  `uapctl check|up --worker-host` (`compose.worker-host.yaml`: cluster-gateway, worker, temporal-worker and a local
  read-only OPA). The customer's CA (`UAP_CLUSTER_CA_FILE`) signs one certificate per host: IP SAN of the host's address
  (the main host's also `UAP_CLUSTER_TLS_NAME` as a DNS SAN), serverAuth and clientAuth, unencrypted PKCS#8 key; `check`
  runs in-memory handshakes to verify all of it. `UAP_CLUSTER_CRL_FILE` (required) holds the CA's current CRL; every
  endpoint refuses revoked certificates, and `uapctl cluster-refresh --multi-host|--worker-host` applies a new CRL
  without restarting containers. An expired CRL stops cross-host traffic. Live and the standard Worker image only.
  Stop the secondary Workers before `backup`; the main host's backup refuses while other sessions remain on the Worker
  databases. A restore always lands in a single-host project.
* Several Worker replicas on one host (2026-12-16): set `UAP_WORKER_REPLICAS` (1..8, default 1; `uapctl check` rejects
  other values). Replicas share the `worker-data` volume and the Worker state database. Core re-resolves `worker`
  every 10 s and closes idle connections after 15 s, so added or recreated replicas get new requests; a request that
  was already sent is never retried on another replica. A cancel request may reach any replica: for a run that another
  live replica executes it is recorded in the database, and the owner picks it up within about a second and ends the
  run itself. Admission checks (request numbers, one pending turn per conversation, protocol and media request ids)
  are serialized across replicas by PostgreSQL advisory locks. A call node finished by another replica is timed on
  the database clock. Running replicas on several hosts would also need shared file storage and is not supported.

## Per-release image tags

* `offline-export` and `offline-export-candidate` retag every platform-built image (`uap/*`) with the release tag and
  rewrite the bundle's Compose files to match. Third-party images keep their pinned upstream tags; the source tree's
  Compose files and local builds are unchanged.
  * Release bundles: `<VERSION>-<first 12 hex of the tested source digest>` (from the qualification report).
  * Candidates: `<VERSION>-candidate-<UTC time>`.
  * Override with `--release-tag`; `platform/VERSION` holds the version, the manifest records `version` and `releaseTag`.
* Two releases' images coexist on one host, and backups archive the bundle's Compose files. A rollback therefore runs the
  previous release's images again without importing them.
* Exercised in a sandbox: bundle X (`1.0.0-drill-x`) → bundle Y (`1.0.0-drill-y`, a different Worker image) → rollback,
  7/7 steps on an empty Docker daemon with pulls blocked, with no re-import; both Worker images were present afterwards.

## 2026-11-20 Docker secrets and Worker state on PostgreSQL

* **Credentials reach containers only as read-only secret files.**
  * `uapctl` derives `<env file>.secrets/<NAME>` (directory 0700) from the environment file on every run, and Compose
    mounts each service's own secrets at `/run/secrets/<NAME>` (`file:` sources).
  * Environment-sourced secrets do not work because Compose cannot inject them into read-only containers.
  * No container environment holds a credential; the delivery drill checks this with `docker inspect`.
  * Keycloak and Temporal run their own entrypoints through `secret-env.sh`.
* **Worker state lives in the PostgreSQL database `uap_worker`** (role `worker_app`, secret `UAP_WORKER_DB_PASSWORD`).
  * Covers the harness journal, Skill plans, action receipts, MCP snapshots, collaboration budget, model bindings and
    LangGraph checkpoints.
  * Each store's tables are created at Worker start, and an existing SQLite file is imported once.
  * The one-shot `db-bootstrap` service re-runs the idempotent role script on every `up`.
  * Before upgrading an existing install, run `./uapctl init --add-missing --output ENV`, then take the pre-upgrade backup.
  * Still on SQLite: the bank recommendation tool gates (their file digest is pinned by a published domain package).
    The workbench data moved in phase 2 (see the top of this file).
* **Rolling back across versions** with bundles exported before per-release tags (no `releaseTag` in the manifest): import
  the previous bundle again before `rollback`. Later bundles do not need this (see below).
* **Exercised in a sandbox, on an empty Docker daemon with pulls blocked:**
  * previous version → this version → rollback: 7/7 steps, with a harness journal entry surviving the move from SQLite
    to PostgreSQL;
  * fresh install of this version: 7/7 steps;
  * Worker tests: 510 on SQLite and on PostgreSQL 16.

## 2026-11-20 external storage, legal review package, protocol errors

* **`--external-s3`** (`compose.external-s3.yaml`) uses the customer's S3-compatible storage instead of the built-in MinIO.
  * The customer provisions the bucket (with versioning) and the application identity with the same least-privilege
    policy as `minio/init.sh`.
  * The workers join `UAP_STORAGE_NETWORK` and trust an optional private CA (`UAP_S3_CA_FILE`).
  * Validation: https only (unless `UAP_S3_ALLOW_HTTP=true`), no path or credentials in the endpoint.
  * Backups leave `minio-data` out and say so; restoring the bucket to the same point in time is the customer's job.
  * Every command, including `uapctl drill`, takes the same flag.
* **Upgrades keep the deployment's site overlays** (egress, external storage). Only `--pdf`/`--production`, which select
  images, must match the release.
* **Distribution rights:**
  * `scripts/rights-review-template.py` drafts the review for legal; every decision stays `pending`, so the gate stays
    BLOCKED until legal decides.
  * `docker buildx build --target source --output type=local,dest=DIR -f deploy/Dockerfile.objectstore ..` exports the
    exact MinIO/mc module sources for AGPL requests.
* **Core returns 405** (with `Allow`), 415 and 404 for protocol errors instead of 500.

## 2026-11-19 platform release gate and delivery drill

* **Two release gate profiles** (`scripts/release-gate.py --profile`, ADR 0006).
  * `platform`, the default: exact images, `local/central_verify.py --profile platform` (contracts, core, semantic, worker,
    scripts, studio), the delivery drill record, a frozen recovery check, the dependency inventory, measured capacity, and a
    human distribution-rights review of the source and every image.
  * Real-model evaluation and business application acceptance are application acceptance, per domain package; they no
    longer block the platform release.
  * `banking-mock` is the unchanged banking 1.0 gate described below.
  * `offline-export` accepts either report kind and records the profile in the bundle manifest.
* **`uapctl drill`** (`scripts/delivery-drill.py`, shipped in bundles) runs the bundle's own `uapctl` on a deployment whose
  project and `UAP_ENVIRONMENT_ID` both contain a `drill` segment. It covers offline install, PKCE sign-in, `/api/v1`, object
  storage least privilege, backup/restore, `upgrade --drill` and rollback. It writes a `DEPLOYMENT_ACCEPTANCE` record with
  observed and expected values and hashed evidence, which is the gate's `--operations` input. Backups stay in `--work`.
* **`upgrade --drill`** accepts a candidate bundle on drill deployments only. Its checkpoint is marked `DRILL_NOT_A_RELEASE`.
* **Nothing run from a bundle writes `__pycache__`** (it would make the bundle differ from its manifest).
* **Exercised in a sandbox:** the platform central verification passed and all 7 drill steps passed on an empty Docker
  daemon with registry pulls blocked. The gate on that evidence reports `readyForPlatformRelease=false`: capacity is NOT_RUN
  (no platform baseline before phase 3) and distribution rights are BLOCKED (no human review). Formal export refuses that
  report. No capacity or rights evidence was fabricated.

## 2026-11-18 object storage and delivery drill

* **Object storage is built, not pulled.** `Dockerfile.objectstore` compiles MinIO `RELEASE.2025-04-22T22-12-26Z` and mc
  `RELEASE.2025-04-16T18-13-26Z` from their pinned Go module sources (Go 1.24.2, no CGO) into one image, `uap/objectstore:2025-04-22`,
  used by both `minio` and `storage-init`. The build fails unless the recorded module pseudo-versions match the pinned tags and `--version`
  reports the pinned release; the image carries the build manifest, SHA256 sums and an AGPL notice under `/usr/share/uap/objectstore/`.
  `UAP_GOPROXY` selects the Go module proxy. MinIO and mc are AGPL-3.0: review the obligations before delivering to a customer.
* **Offline bundles are self-contained.** Bundles (and backups) now include `uapctl` and `scripts/create-admin.py`, so an offline host runs
  `./uapctl init / offline-import --candidate / up / create-admin` from the bundle directory without a source checkout. Keep the environment
  file outside the bundle: import verifies that the bundle contains exactly the files in its manifest.
* **`recovery-check` covers the agent invocation tables** (`agent_channels`, `agent_sessions`, `agent_turns`). Backups taken before this
  change have no baseline for them and are checked on the original ten items.
* **The Semantic image now ships `/app/lib`** (`owlexplanation`, `telemetry`), which the shaded jar's manifest Class-Path names.
  Without it every OWL reasoning or explanation request failed with `NoClassDefFoundError`; the health check did not show it.
* **Exercised in a sandbox** on an empty Docker daemon whose registry pulls all fail: candidate offline install, sign-in, `/api/v1`,
  `upgrade-check`, rejection of a candidate bundle by `upgrade`, and backup → change → `rollback` → `recovery-check`.
  A qualified `upgrade`/`offline-export` was not run: the release gate still requires banking 1.0 evidence (real model evaluation,
  capacity, banking mock) that does not exist, and no gate report was fabricated. Details: operator manual, sections 10 and 11.

## 2026-11-14 delivery update

`./uapctl` (in `platform/`) is the single entry point; it only calls the tooling described below under consistent names
(`init`, `check`, `build`, `pull`, `up`, `down`, `status`, `create-admin`, `backup`, `restore`, `recovery-check`, `upgrade`, `rollback`,
`offline-export`, `offline-import`). The Chinese operator manual is `docs/私有化交付手册-20261113.md`.

What changed, all found by actually building and starting the stack:

* **Images match the running system.** The Worker image now contains `integration_mvp`, `collaboration`, `contracts`, Node and the pinned
  Harness SDK, in the repository's own layout under `/opt/uap/platform`; the Studio image copies the manual and design-system plugins. The
  new `dsh-host` service (`Dockerfile.dsh`) runs Super-agent coordination and the Harness Agent Team; its build runs the adapter contract tests.
* **Published ports work.** Port-publishing services join the `ingress` network in addition to the internal `backend` network. Masquerading is
  disabled on `ingress`, so it grants no outbound access. Previously no port was published at all.
* **Unprivileged nginx can start.** Its tmpfs mounts carry `uid=101,gid=101`.
* **Health checks wait for the real PostgreSQL server** (TCP, not the initialization phase's temporary socket server); Core has a health
  check and `dsh-host` waits for it. `restore` uses the same readiness check and now reports the database error text when it fails.
* **Tenant claim.** The realm's user profile declares `tenant_id` (administrators only). Keycloak 24+ silently drops undeclared attributes,
  so users created after the first import had no tenant claim. Email is optional.
* **First administrator.** `./uapctl create-admin --env-file ENV --username NAME --tenant TENANT` creates the user and sets
  `UAP_BOOTSTRAP_ADMIN_ISSUER` / `UAP_BOOTSTRAP_ADMIN_SUBJECT`; the paragraph below about creating users manually still applies to later users.
* **Extra build CA.** Every Dockerfile accepts the optional BuildKit secret `uap_build_ca` (`UAP_BUILD_CA_FILE`, a PEM file inside `deploy/`)
  for builds behind a TLS-inspecting proxy. It is used during the build only. No Dockerfile needs a remote `# syntax=` frontend.
* **Backups** include the new `dsh-data` volume; bundles made before it existed still restore with their own archived Compose files.

Known gap (resolved 2026-11-18, see above): the pinned `minio/minio` and `minio/mc` images could not be pulled from Docker Hub or mirrors on 2026-11-13.

## Banking 1.0 deployment and qualification additions

Centralized verification is in progress. Guard tests and local synthetic business chains are recorded separately from container qualification. No real model evaluation, declared capacity exercise, Linux installation, offline restore or distribution-rights clearance is claimed to have passed.

Every release runtime uses `UAP_RELEASE_MODE=strict`, a stable `UAP_ENVIRONMENT_ID`, and `UAP_DATA_MODE=mock|live`. Environment and Compose project IDs must contain their source mode as a complete segment, for example `banking-mock` / `uap-mock` versus `banking-live` / `uap-live`. Generate independent secret files for those projects. Their PostgreSQL, Keycloak, Temporal, object store, checkpoint and Mock SQLite volumes stay separate. `deploy_tool.py` automatically includes `compose.mock.yaml` for Mock and rejects it for Live; raw Compose commands must explicitly include the same overlay. The Mock API has no host port and stores its SQLite database, WAL, source versions and idempotent receipts in `banking-mock-data`.

The Mock environment generator explicitly permits the administrator-approved internal Mock address with `UAP_MCP_ALLOW_PRIVATE=true`, because HTTP and MCP adapters share DNS-pinning private-address checks. This does not grant a host: HTTP still requires both `UAP_CONNECTION_ALLOWED_HOSTS=banking-mock` and the saved connection's host allowlist, while MCP's separate empty `UAP_MCP_ALLOWED_HOSTS` denies MCP. Live generation restores the private guard to false and leaves both host lists empty; enabling approved intranet targets remains an explicit administrator configuration.

`UAP_EXTERNAL_WRITES_FROZEN=true` is the initial safe state. The ordinary setup can explicitly set it to false after its policy and authorized test identities are configured. Backup first verifies the **actual Core and both Worker container environments** are hard-frozen, stops writers, records global in-flight jobs / uncertain effects, and captures PostgreSQL plus all selected volumes. It does not equate an unknown external effect with failure. Restore and rollback always add `compose.recovery.yaml`, and upgrade starts under the same overlay. This overrides a false value in the protected environment file. Restored writes remain blocked while read-only effect queries remain available.

After a restored project's services start, run `deploy_tool.py --env-file ORIGINAL_ENV --project NEW_MOCK_PROJECT --recovery recovery-check --bundle BACKUP --output NEW_EVIDENCE_DIRECTORY`. This compares historical object / snapshot / artifact counts and digests and checks global active/unknown-effect state. It records only that database scope. Check actual workflow resume, source receipts, artifact and knowledge downloads, authorization denial, and credential decryption separately. Keep `compose.recovery.yaml` until these checks and source reconciliation have completed. Then remove the overlay, deliberately change the hard-freeze variable if appropriate, recreate Core/Workers, and use the administrator CAS API `/api/operations/write-freeze` to unfreeze each tenant. The scripts never switch customer traffic or silently replay uncertain effects.

The deferred release tools are:

* `release-evaluate.py --suite banking/model-evaluation.json --routes ROUTES_JSON --images IMAGE_METADATA_JSON --output NEW_DIRECTORY --allow-fixture-mutation`: two actual configured model runtimes, at least 20 independently reset business scenes per application, CAS fixture updates, a fresh snapshot per scene, exact rule/output/citation/numeric checks and actual model-route evidence. It only permits fixture mutation in strict Mock. The route file contains `id`, `coreUrl`, `tokenEnv`, `deploymentKind` and `model:{provider,model,modelVersion,routeId}`; access tokens stay in the named environment variables. Exactly one `offline` and one `gateway` route are required. `artifactManifest` names a real local manifest `{provider,model,modelVersion,deploymentKind,files:[{path,kind,sha256}]}`. Offline requires relative `weight` and `license` files; gateway requires `provider-terms` and a non-secret `route-config`, without requiring a closed provider's weights. Files are hash-verified; versions, digests and rights are never guessed. Missing evidence blocks the corresponding model qualification even if HTTP tasks complete. The independent answer-quality review described below is additionally required.
* `capacity-check.py --core-url CORE --app-id APP --images IMAGE_METADATA_JSON --output NEW_DIRECTORY --p95-ms DECLARED_LIMIT --hardware ACTUAL_PROFILE`: 20–500 bounded synthetic Agent/report requests, explicit concurrency, measured latency/throughput/failure rate. This measures that profile and does not promise customer capacity.
* `release-gate.py --output NEW_DIRECTORY` creates a report with missing checks marked `NOT_RUN`, missing rights marked `BLOCKED`, and `releaseEligible=false`. Supply `--images`, `--central`, `--banking`, `--models`, `--model_review`, `--capacity`, `--recovery`, `--operations`, `--inventory` and `--rights` only with actual evidence. It recomputes measurements/assertions, checks exact image identities and evidence hashes, and requires centralized local **and live** steps including the deployment guard tests. Two real model versions, the corresponding offline or gateway manifests, independent answer-quality judgments, Linux offline/recovery exercises and exact asset/use/version/digest rights evidence are mandatory. A caller's `passed` boolean cannot substitute for those records. Readiness is limited to the tested synthetic Mock release; `readyForLiveBankRelease` remains false.

`--operations` accepts a `DEPLOYMENT_ACCEPTANCE` report with exact `imageIds`, `dataMode:mock`, and checks for `offline-install`, `backup-restore`, `pause-restart-resume`, `unknown-effect-reconcile`, `permission-denial`, `artifact-download`, `credentials-decrypt`, `mock-live-versioned-binding`, `source-schema-drift`, `context-boundary`, `keycloak-multi-role-organization`, `https`, `upgrade-failure-rollback`, `queue-resource-limits`, and `capacity-cancellation-recovery`. Each check must have `simulated:false`, named `{actual,expected}` observations and hashed `evidenceFiles`. These records must come from the corresponding real exercise; preparing a report definition does not complete an exercise. The separate `DISTRIBUTION_RIGHTS_REVIEW` report must cover the actual source digest, every image ID, both model artifact manifests, and every referenced ontology digest, with each allowed use/version and its rights evidence. An SBOM by itself does not establish those rights.

To break the installation-test/release dependency, `images-export-candidate --output NEW_DIRECTORY --inventory INVENTORY` produces a separately typed offline candidate with `releaseEligible=false`. Import it only with `images-import --candidate` into the isolated acceptance environment. It is never accepted as the qualified release used for an upgrade. Final `images-export` requires `--inventory INVENTORY --qualification QUALIFICATION/release-gate.json`; the exact qualification and license inventory are copied and hashed into the archive. Final import re-verifies the evidence. No tool downloads an image, model or dependency implicitly.

This is a single-node Docker Compose deployment implementation. Code development has completed and coordinated local/service verification is recorded in ../STATUS.md. Configuration validation is distinct from a successful image build or production acceptance. Full container deployment, offline installation, backup/restore and upgrade/rollback have not yet been exercised; passing local Java/Python/Node service checks does not qualify those operations.

## Components and persistence

| Component | Responsibility | Persistent state |
| --- | --- | --- |
| Core, Java 21 | Authenticated API, package/object/snapshot/run records, approvals, SQL outbox, encrypted connector credentials | PostgreSQL `uap`; AES-GCM key stays in the separately protected environment file |
| Semantic, Java 21 | Jena RDF/SPARQL/SHACL, OWLAPI/HermiT entailment, KIE FEEL/DMN | `semantic-data` immutable snapshots |
| Worker and Temporal worker, Python 3.12 | Skills, source adapters, model execution, report rendering, knowledge ingestion/search | `worker-data`; `uap_knowledge` pgvector database; MinIO objects |
| PostgreSQL/pgvector | Application, identity, workflow and knowledge databases | `postgres-data`; separate application roles and databases |
| Temporal | Durable workflows and approval signals | PostgreSQL `temporal` and `temporal_visibility` |
| Keycloak | OIDC authorization code with PKCE S256, tenant/role/audience claims | PostgreSQL `keycloak` |
| OPA | Deny-default authorization baseline used by Core and Worker | Read-only administrator-owned Rego bind mount |
| MinIO | Knowledge originals, report/evidence objects | `minio-data`; bucket versioning enabled |
| Studio/nginx | Browser UI, API reverse proxy, runtime `/config.json` for OIDC | No browser credential in image or config |

`storage-init` uses the pinned MinIO client image to create the bucket and a separate application identity restricted to List/Get/Put in that bucket. Worker receives application credentials, not MinIO root credentials. External capability registration starts empty in `capabilities.json`; administrators supply explicitly allowed adapters. Model and embedding credentials default to absent, and the corresponding capabilities remain unavailable until configured. No fabricated embedding fallback is intended.

## Model gateway configuration

Both `worker` and `temporal-worker` receive `UAP_MODEL_MAX_OUTPUT_TOKENS` (default `2048`, effective cap `8192`), `UAP_MODEL_RESPONSE_FORMAT` (`json_schema` by default, or explicit `json_object`) and `UAP_MODEL_THINKING` (`default`, `disabled`, `enabled`). `default` omits the thinking parameter. This preserves the default OpenAI strict-schema request; the JSON-object path puts the schema in the prompt and validates the output locally. No API failure automatically changes provider, format or execution mode.

[Model gateway configuration and the DeepSeek pilot](../docs/model-gateway.md) provide the non-secret example, dated official model mapping and evidence boundary. Inject `UAP_MODEL_API_KEY` only through protected server-side secrets. Base Compose has no external egress; explicitly supply an approved network, firewall/proxy destinations and the egress overlay before either worker can reach DeepSeek. The gateway route does not configure embeddings. A pilot configuration, static validation or an HTTP success cannot satisfy the existing two-model, independent answer-review, operations or rights requirements: missing real evidence keeps the formal gate blocked and `releaseEligible=false`.

## Local evaluation startup

Use Linux with Docker Engine, Docker Compose 2.24.4+ (production overlay uses `!reset`), Python 3.12+ and Bash. Reserve memory for the Java reasoner and infrastructure; the supplied limits sum to more than 10 GiB. Inspect disk space before pulling images. On the development machine, D: free space below 5 GB is a warning and below 1 GB stops large optional downloads.

```bash
python3 scripts/generate-env.py --output /secure/uap.env --project uap-mock --environment-id banking-mock --data-mode mock
chmod 600 /secure/uap.env
# Edit model/embedding endpoints, allowlists and externally visible URLs as needed.
docker compose --env-file /secure/uap.env -f deploy/compose.yaml -f deploy/compose.mock.yaml --profile maintenance config --quiet
docker compose --env-file /secure/uap.env -f deploy/compose.yaml -f deploy/compose.mock.yaml build core semantic worker studio banking-mock
docker compose --env-file /secure/uap.env -f deploy/compose.yaml -f deploy/compose.mock.yaml pull postgres keycloak opa minio storage-init temporal temporal-ui
docker compose --env-file /secure/uap.env -f deploy/compose.yaml -f deploy/compose.mock.yaml up -d --no-build
```

The environment generator refuses overwrites, generates independent cryptographic secrets and a Base64 32-byte encryption key, and prints no credential values. On Windows, apply restrictive ACLs to the generated file because POSIX mode 0600 alone does not establish Windows access control. Keep the original encryption key and all service credentials in a protected secret store; losing the AES key makes stored connector secrets unreadable. Do not run Compose `config` without `--quiet` when values could be displayed.

Local ports bind to 127.0.0.1: Studio 8080, Keycloak 8180, Temporal UI 8181 and MinIO console 8182. PostgreSQL, Semantic, Worker, OPA, MinIO API and Temporal gRPC have no host port by default. All base services, including both execution workers, connect only to the internal backend network. Model, embedding, database/HTTP and MCP endpoints outside that network are unavailable until an administrator explicitly supplies an approved egress path.

The realm imports a public `uap-studio` client and a `uap-core` audience mapper. No user or initial tenant is created in source. Create users through Keycloak or the customer identity provider, set the trusted `tenant_id` claim, and sign in through Studio; platform roles and data scope are then assigned in the Core **用户与角色** directory. Signed IdP roles do not overwrite the platform directory on later logins. The nginx entrypoint builds a non-secret `/config.json` using `UAP_OIDC_ISSUER`, `UAP_OIDC_CLIENT_ID` and `UAP_OIDC_REDIRECT_URI`. Realm import reads `UAP_PUBLIC_STUDIO_URL` for its redirect URI and web origin. Keycloak import skips an already existing realm: change an existing client's redirect/origin configuration through the authorized identity administration channel when public URLs change; changing the environment alone does not migrate an existing realm.

OPA expects `{context:{tenantId,subject,roles,approvalState},effect,...}`. Core configuration/object management uses `manage`; source reads use `read`; Worker business writes require persisted approval or a server-verified explicit automatic grant. Application tenant and capability checks remain mandatory. The sample baseline is administrator policy code, not a grant to any unregistered external capability.

Connection hosts must appear in both the connection configuration and administrator `UAP_CONNECTION_ALLOWED_HOSTS`; MCP additionally checks `UAP_MCP_ALLOWED_HOSTS` and `UAP_MCP_READ_TOOLS`. Private-address access is disabled unless explicitly configured. File connections are disabled by the empty `UAP_CONNECTION_FILE_ROOTS`; enabling them also requires an explicit read-only bind mount with matching container paths. Linux root lists use colon separators. Workers call Core through `UAP_CORE_BASE_URL` for current authorization and Semantic through `UAP_SEMANTIC_BASE_URL` for workflow rule/condition nodes.

HTTP connection revisions may declare `requestFields`, a distinct list of simple top-level field names. The Worker validates approval/policy against the full command before projecting transport fields; only listed available fields are sent. For the banking customer-update contract, list `customerId`, `expectedSourceVersion`, `changes`, `changeRequestId`, `templateDigest`, `approvalDigest`, and `expectedRevision`. Platform `targetId` and trusted identity parameters remain internal unless the registered contract explicitly includes them. Changing this projection changes the connection revision and requires affected application republishing; it does not modify historical task bindings.

## HTTPS production topology and explicit egress

The base remains a local HTTP evaluation configuration. Add `deploy/compose.production.yaml` for an HTTPS reverse proxy with independent Studio and identity hostnames and Keycloak `start` production mode. The overlay removes the base Studio, Keycloak, Temporal UI and MinIO console host ports. Only the gateway publishes HTTPS, bound to loopback by default; set `UAP_HTTPS_BIND_IP` to the approved interface explicitly. No public Keycloak `/admin` route is exposed. Provision/administer identity users through a separately protected operator channel. The internal gateway-to-Keycloak connection uses HTTP behind the TLS terminator; proxy headers are overwritten by nginx and Keycloak trusts only the configured gateway address. Set the backend subnet and gateway IP to a nonconflicting subnet/address, and reserve the gateway IP rather than Docker's first usable address. Both nginx gateways (the production gateway and the one inside the Studio image) reach backends through upstreams that Docker's embedded DNS (`127.0.0.11`) re-resolves every 10 seconds, so recreating or scaling Core, Studio or Keycloak needs no gateway restart, and the gateway starts even while a backend is down (those requests return 502 until it is ready).

```bash
python3 scripts/generate-env.py --output /secure/uap-production.env --project uap-live --environment-id banking-live --data-mode live --production --studio-hostname studio.example.internal --identity-hostname identity.example.internal
# In this protected env file, supply absolute paths for all four UAP_*_TLS_*_FILE variables.
# Certificates and keys stay outside source/release/backup directories.
python3 scripts/deploy_tool.py --env-file /secure/uap-production.env --production config-check
docker compose --env-file /secure/uap-production.env -f deploy/compose.yaml -f deploy/compose.production.yaml up -d --no-build --pull never
```

Provide real full-chain certificates whose SANs match each hostname and unencrypted matching PEM private keys. Mounts are read-only, refuse automatic host-path creation, and the gateway runs as UID/GID 101. Grant that identity the minimum necessary key readability through appropriate file ownership/ACLs; never make keys world-readable. DNS, certificate issuance/renewal, CA trust, key rotation and HTTPS/firewall reachability remain installation responsibilities. `config-check` checks paths, URL consistency and Compose structure; it does not establish certificate/key matching, expiry, a successful TLS handshake or production acceptance. The gateway validates nginx/certificate configuration on actual startup.

Workers can reach approved corporate endpoints only when the administrator provisions an external Docker network and the appropriate routes/firewall rules. Set `UAP_EGRESS_NETWORK` to that approved existing network and explicitly add `deploy/compose.egress.yaml` (or `--egress` in `deploy_tool.py`). The script never creates or opens the external network. For example, combine `-f deploy/compose.yaml -f deploy/compose.production.yaml -f deploy/compose.egress.yaml`; the production and PDF overlays do not implicitly enable egress. This overlay is network attachment, not destination filtering: an ordinary external bridge can route to the internet. Enforce permitted destinations at the customer's firewall/proxy boundary before attaching workers. Application host/tool checks do not replace a network firewall; administrator-provided model and embedding URLs need that boundary as well.

Use the Python entrypoint's global `--production`, `--egress` and optional `--pdf` before `images-export`, `backup`, `upgrade-check` or `upgrade`. For example, `python3 scripts/deploy_tool.py --env-file /secure/uap-production.env --production --egress images-export --output /archive/uap-production-release-001`. Manifests retain the selected Compose files. Import/restore/rollback recover that verified archived selection; explicitly supplied flags must agree with it. Upgrades require an explicitly selected deployment mode matching the release. Shell convenience wrappers retain evaluation defaults, so use the Python entrypoint when choosing overlays.

Deployment archives use an explicit configuration-file allowlist. Environment files, TLS certificates/private keys and arbitrary extra files under `deploy` or `scripts` are not copied. Supply the original protected environment file and separately provision external TLS files/network at the restore destination. Backups still contain sensitive database/business data, as described below.

## Offline image delivery

On an online build host, explicitly build/pull all required images first, including maintenance `alpine` and the MinIO initialization image. Image tags are pinned in source, but registry availability and digest identity are established only after actual pull/export. The scripts never implicitly pull or build images.

```bash
bash scripts/offline-export.sh /secure/uap.env /archive/uap-release-001 /archive/uap-inventory-001 /archive/uap-qualification-001/release-gate.json
python3 scripts/deploy_tool.py verify --bundle /archive/uap-release-001
# Transfer the directory and trusted manifest through the approved channel.
bash /archive/uap-release-001/scripts/offline-import.sh /secure/uap.env /archive/uap-release-001
docker compose --env-file /secure/uap.env -f /archive/uap-release-001/deploy/compose.yaml up -d --no-build --pull never
```

The manifest records each actual image ID, RepoDigests where present, OS/architecture, size and file SHA256. Import verifies all files, rejects traversal and symlinks, checks host architecture, loads images and compares resulting IDs. SHA256 verifies integrity, not publisher authenticity; preserve the manifest through a trusted channel or add an organizational signature. Credentials, dependency caches, build directories and environment files are excluded. Use an environment file generated or securely transferred separately.

## Backup, restore, upgrade and rollback

```bash
bash scripts/backup.sh /secure/uap.env /archive/uap-backup-001
python3 scripts/deploy_tool.py verify --bundle /archive/uap-backup-001
bash scripts/restore.sh /secure/uap.env /archive/uap-backup-001 uap-mock-restore uap-backup-001
```

Backup stops every application writer, Keycloak, Temporal and MinIO, then captures a full `pg_dumpall --clean --if-exists`, semantic/worker/MinIO volumes and the Mock SQLite/WAL volume, exact image metadata and deployment configuration. Writers remain stopped on both success and failure. Restart only after the backup is checked. The SQL dump contains password hashes and business data; use restricted storage, encryption and an off-host copy. The original credential file is excluded but its SHA256 is recorded. External systems and external model providers are outside this backup scope.

Restore requires the exact backup ID, original credential file and a different new Compose project with no containers or volumes. It verifies checksums, tar paths, image IDs and architecture before creating target volumes, restores PostgreSQL via a temporary bootstrap instance and restores the other volumes. It uses the archived Compose configuration and leaves the target stopped. A disabled bootstrap role is retained. Original volumes are preserved. Failures retain target data for diagnosis; no automatic delete or overwrite is performed. Check object counts, snapshot digests, workflow continuity, knowledge originals, report artifacts and tenant permissions before changing traffic. This restore workflow is implemented but awaits the deferred integration exercise.

```bash
bash scripts/upgrade-check.sh /secure/uap.env /archive/uap-backup-001 --schema-compatibility-reviewed
# Import the exact new offline release before applying it.
bash scripts/upgrade.sh /secure/uap.env /archive/uap-backup-001 /archive/uap-release-002 /archive/upgrade-002 RELEASE_MANIFEST_SHA256 --schema-compatibility-reviewed
# If rollback is needed, restore the prior backup into another new project.
bash scripts/rollback.sh /secure/uap.env /archive/uap-backup-001 uap-mock-rollback uap-backup-001
```

Upgrade requires a quiesced backup, exact new release manifest SHA256 and explicit schema/rollback compatibility review. It validates image IDs, configuration and architecture and writes a checkpoint before `up --no-build --pull never`. The resulting state is `STARTED_PENDING_ACCEPTANCE`; startup is not business acceptance. The scripts do not invent a backward schema migration. Rollback restores archived configuration and data into a new project; import the prior image bundle if its tags have changed, use nonconflicting public ports/URLs where necessary, then validate before switching traffic. Workflow replay compatibility and external side-effect reconciliation must be checked for each release.

## Dependency and license inventory

```bash
python3 scripts/license-inventory.py --output /archive/uap-inventory-001 --maven mvn --maven-cache /cache/maven --python /path/to/worker/.venv/bin/python
```

The inventory resolves Maven runtime artifacts, records hashes and inherited POM licenses, extracts packaged license/NOTICE texts, preserves Python/NPM locks and generates a CycloneDX JSON inventory. It marks unresolved declarations and legal review as pending. Container OS packages, browser binaries/fonts, optional groups and corresponding-source obligations still require distribution review. HermiT has LGPL-3.0 obligations; process separation and the platform's own license do not remove them. MinIO and other image terms must also be reviewed before external redistribution. No blanket Apache-only or proprietary-distribution clearance is claimed.

## Current validation boundary

Compose configuration and script compilation/grammar are the checks permitted during the current code-completion phase. Earlier semantic engine tests are recorded separately and do not qualify the newly added deployment path. Docker became available, but the attempted PostgreSQL/OPA pull failed at registry connectivity; no successful container integration or backup/restore run is claimed. Further image downloads and integration/regression execution were then paused at the user's request.

The base uses local HTTP and Keycloak `start-dev` for single-node evaluation. The production overlay implements TLS termination, production Keycloak startup and removal of public management-console ports; it awaits actual container/TLS acceptance. Real certificates, controlled network destinations, protected secret injection, off-host encrypted backups and operational monitoring must be configured for each installation. There is no HA or production sizing claim. The optional PDF renderer requires a compatible browser image/runtime and its own license inventory; the default Worker image does not install a browser.

An optional `compose.pdf.yaml` overlay and `Dockerfile.worker.pdf` install Chromium with the lock-selected Playwright version. Build and start with both `-f deploy/compose.yaml -f deploy/compose.pdf.yaml`. Use the Python operation entrypoint with `--pdf` before the subcommand for image export or backup, for example `python3 scripts/deploy_tool.py --env-file /secure/uap.env --pdf images-export --output /archive/uap-pdf-release-001`. The manifest records both Compose files, and restore/upgrade uses that recorded selection. Browser installation and PDF rendering await deferred build/integration validation; account for the additional image size and third-party assets.

## LangGraph 会话持久化补充

默认 checkpoint/journal 位于 worker-data 卷，属于受限业务数据；两个 SQLite 库与 WAL 一起纳入一致备份，不允许热拷贝主文件后宣称可恢复。默认 Worker 镜像安装锁定 postgres-checkpoints extra，可配置服务端 UAP_HARNESS_POSTGRES_DSN。checkpoint 可换 PostgreSQL，但 journal/lease 仍为本机 SQLite，不具备多 Worker 高可用资格。默认关闭 LANGSMITH_TRACING 与 LANGCHAIN_TRACING_V2；不依赖云观测。完整边界见 docs/HARNESS-CONTRACT.md；本轮未把配置存在当作部署/恢复已验证。

## 银行 1.0 发行证据

集中验收已开始，实际结果保存于源码之外；上文历史暂停记录不表示本版已经通过。`release-gate.py` 必须收到冻结集中结果、六应用完整业务结果（`--banking`）、双真实模型、独立答案评审（`--model_review`）、容量、恢复、部署演练、依赖和分发权利证据。缺失项保持 NOT_RUN/BLOCKED，输出 `releaseEligible=false`，不能用静态检查补足。

`--banking` 指向 `local/verify_banking.py` 的完整结果，同目录必须有原始 `suite.json`。检查重新核对六个指定应用、每应用至少20个不同用例、实际决策、任务、快照、本体和成果引用，不采信顶层 `passed` 声明。

双模型的执行成功与答案质量分开核验。`--model_review` 接收独立的 JSON：`kind=MODEL_ANSWER_REVIEW`、`evaluationSha256`（实际 model-evaluation.json 摘要）、`reviewerSubject`、`reviewMethod=human-ground-truth` 或 `independent-ground-truth`，以及完整 `cases[]`。每项填写 `routeId`、`caseId`、实际 `runId` 和 `resultDigest`、布尔 `correct`、`rationale`、非空 `groundTruthReferences` 和 `criticalFindings[]`。每模型每应用正确率至少90%；关键越权、伪造依据或无依据批准必须为零。评审不能由被测模型自评，证据缺失不能标为正确。

`capacity-check.py --identities /secure/load-identities.json` 使用100个不同授权用户。文件是仅含 `tokenEnv` 字段的对象列表，值是受保护环境变量的名称，禁止放入令牌实值；每个凭据必须属于同一隔离租户并能访问相同部署。工具记录100次身份/应用授权、20个用户重叠轮询区间及任务区间；发行检查从原始区间重算并发，要求至少100个任务、5个重叠任务。未提供多用户配置时允许单用户冒烟测试，但它不能满足发行容量项。在线会话轮询和已接纳任务的区间不代表模型并行推理数。队列/资源上限、取消与故障恢复另须有真实部署演练证据。
