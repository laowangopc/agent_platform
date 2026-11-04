# Universal Agent Platform Worker

Python 3.12/FastAPI execution service on internal port 8092. Core owns users, operations, packages, snapshots, approvals and artifacts. Worker performs registered capabilities, bounded Agent execution, Temporal activities and report rendering. CONTRACT-EXTENSIONS.md is the implementation contract.

## Checkpointed Harness addition

The new `/harness/*` adapter runs a real LangGraph state machine with synchronous SQLite checkpoints, restricted runtime journal, attempt budgets and current Core authorization. PostgreSQL checkpoints are optional; journal/leases remain local. Session, assets and memory stay platform-owned. See `docs/HARNESS-CONTRACT.md` from the source root for protocol and limits. New read-only Harness tests and actual service checks are separate from the historical counts below.

## Verification boundary

Development is complete for the current reference implementation and coordinated verification is running. The 2026-10-24 central run recorded 105 Worker tests passed, 44 Core tests passed, 8 Semantic tests passed and 141 real HTTP checks passed. That run is INCOMPLETE because Temporal imports changed during execution; it is not the final frozen-source result. Two additional real Temporal sandbox preparation tests passed separately and must be included in the final central run. Check the source-external ../evidence/central-*/summary.json and worker-junit.xml; require sourceChangedDuringVerification=false and no skipped or failed required step.

Independent real-service acceptance has passed for SQLite reads/mappings/FEEL/HTML (14 checks), Core-controlled SQLite writes/approval/idempotency/stale-target rejection (27 checks), Studio and installed Chrome PDF export (20 checks), and execution-Worker restart while a real Temporal human-review workflow waits. These use synthetic business data and local services. Model quality, PostgreSQL/MySQL, OPA/production JWT, pgvector/S3, external MCP, Docker sandbox, server/cluster recovery, offline installation and backup/restore remain unverified. Earlier failures and failed downloads are retained.

Static commands from this directory use the shared root venv, not the legacy local .venv. For actual coordinated tests use local/central_verify.py from the repository root:

    ../../venv/Scripts/python.exe -m compileall -q uap_worker sdk scripts tests
    ../../venv/Scripts/python.exe -c "import uap_worker.app, uap_worker.workflow_engine; print('STATIC_IMPORT_OK')"
    ../studio/node_modules/.bin/tsc.cmd --noEmit --strict --target ES2022 --module ESNext --lib ES2022,DOM --skipLibCheck sdk/typescript/uap.ts

These compile/import sources and type-check the SDK; they do not execute pytest, a workflow, Docker, a model or business effects.

## Configuration

Use the repository launcher and configured service token. Direct local launch: python -m uvicorn uap_worker.app:app --host 127.0.0.1 --port 8092. Every internal route except /health requires UAP_SERVICE_TOKEN. UAP_CORE_BASE_URL enables current authorization and otherwise fails closed. UAP_LOCAL_MODE=true labels local fixtures only and cannot qualify real authorization. Secrets belong in environment or Core encrypted connections.

Model mode requires UAP_MODEL_BASE_URL and UAP_MODEL_NAME, plus credentials where required. Models execute only read capabilities. Fixed-parameter Actions/Workflows govern writes with current grants, input-bound approvals and a persistent no-blind-replay journal. There is no fake model/embedding or process-memory durable workflow fallback.

### Structured model gateway

`UAP_MODEL_MAX_OUTPUT_TOKENS` defaults to `2048`; the effective limit is capped at `8192` and remains subject to the Agent/Harness budget. `UAP_MODEL_RESPONSE_FORMAT=json_schema` preserves the default OpenAI strict-schema request. Set it explicitly to `json_object` for providers whose Chat Completions API supports JSON objects without native response schemas. The JSON-object path includes the target schema in the prompt and still validates the returned object locally. There is no automatic format downgrade, alternate-model retry or fabricated result after a failed call or invalid output.

`UAP_MODEL_THINKING=default` omits the `thinking` request parameter. The explicit values `disabled` and `enabled` send the corresponding provider-specific switch; choose them only for a gateway that supports that parameter. A non-thinking DeepSeek pilot uses `json_object` and `disabled`, with the exact non-secret configuration and official sources in [model-gateway.md](../docs/model-gateway.md). Keep `UAP_MODEL_API_KEY` in server-side secret injection, never browser configuration, source or evidence.

Route evidence separates the configured model/version from the observed response `model` and `system_fingerprint`: `modelVersionSource=configuration-declaration` and `modelVersionPinnedByProvider=false` prevent a declared version from being presented as a provider guarantee. The dated mapping behind a model alias is not immutable. Configuration and adapter tests alone do not establish real gateway compatibility or answer quality; formal release qualification still requires its actual model, independent answer-review and other gate evidence. Model credentials do not configure an embedding route. Both container workers require an explicitly approved egress path for external endpoints.

Temporal requires UAP_TEMPORAL_ADDRESS, optional UAP_TEMPORAL_NAMESPACE/TASK_QUEUE; launch python -m uap_worker.temporal separately. Knowledge requires PostgreSQL/pgvector, a real embedding gateway and S3. PDF requires optional Playwright and an installed browser. Sandbox requires Docker CLI/daemon access and an administrator allowlisted image pinned by digest; deployment availability is not yet verified.

### PDF browser configuration

Provision the locked `pdf` dependency group and browser before starting the Worker. With neither browser variable set, PDF uses the existing Playwright Chromium cache. Administrators can instead set `UAP_PDF_BROWSER_CHANNEL=chrome` or `UAP_PDF_BROWSER_CHANNEL=msedge` for a locally installed browser, or set `UAP_PDF_EXECUTABLE_PATH` to an existing, executable, absolute browser path. The two variables are mutually exclusive; invalid configuration returns HTTP 503 with `PDF_BROWSER_CONFIG_INVALID`. An unavailable browser or rendering failure returns `PDF_UNAVAILABLE`. There is no fallback to another browser and the endpoint never downloads or installs a browser. Restart the Worker after changing its environment.

Browser selection comes only from the server environment. Request fields cannot select an executable or channel. HTML validation, disabled JavaScript, and aborting all page resource requests remain enforced for every browser option. Configuration/unit tests use browser doubles; qualifying a PDF file requires a real installed browser acceptance run.

## Opt-in Temporal restart script

The API-based scripts/verify_temporal_api.py has been executed against real Core and Temporal services. From this directory, run `../../venv/Scripts/python.exe -m scripts.verify_temporal_api --address 127.0.0.1:7233 --namespace default --task-queue uap-acceptance-20261024` with the existing protected local launch-state file. It publishes an isolated synthetic package, starts a workflow through Core, waits for human review, stops/restarts only its own execution Worker, checks the same pending invocation/revision, approves through Core and verifies the final artifact bindings. The acceptance Worker exits afterward; start `python -m uap_worker.temporal` separately for continuing workflow execution.

The older scripts/verify_temporal.py implements a fixture-based start/human/end protocol and was not used for this successful acceptance. Supply a trusted fixture identifying an existing persisted Core workflow execution and immutable snapshot, with no conflicting Temporal execution for that Core run ID. POST /api/workflows/start starts a workflow, so it alone cannot provision an unstarted fixture. POST /api/runs creates an Agent run. The script does not fabricate Core records or grants.

Fixture JSON fields are businessData (SYNTHETIC or LIVE), body (the exact /workflows/start payload with context, package, workflowId, objects, decisions, inputs and deterministic mode), and reviewer {subject,roles}. Context requires tenantId, subject, roles, runId, packageId, version and snapshotId. The selected definition must be exactly start -> human -> end with valid next edges. The owner and reviewer must pass current real Core authorization.

Choose exactly one explicit runtime, with real UAP_CORE_BASE_URL/UAP_SERVICE_TOKEN and UAP_LOCAL_MODE unset:

    ../../venv/Scripts/python.exe -m scripts.verify_temporal --fixture <fixture.json> --address 127.0.0.1:7233
    ../../venv/Scripts/python.exe -m scripts.verify_temporal --fixture <fixture.json> --temporal-binary <existing-temporal-cli.exe>

No default download occurs. The script verifies an existing binary before passing dev_server_existing_path, kills/restarts only its own worker processes, checks the same pending invocation/revision, submits an authorized update and verifies package/snapshot bindings. Evidence is unique per evidence/temporal/<timestamp-id> directory. Failed executions retain their workflow ID for reconciliation; no automatic cancel/replay occurs. Proof is scoped to worker-process recovery of human review, not server restart or external writes.

## SDKs

sdk/python/uap_sdk.py and sdk/typescript/uap.ts expose bearer-authenticated Core APIs for packages, objects, snapshots, queries, Agent/Action/Workflow runs, approve/cancel/recover, connections/mappings, table imports, knowledge, reports, governance, projects and environment deployment history. Caller identity headers and embedded credentials are absent. TypeScript strict compilation is part of central verification; the live HTTP acceptance calls Core APIs directly and does not establish complete SDK/API compatibility.
