# Worker implementation contract extensions

This is an implementation contract. Latest additions have static compilation/import evidence only. The user has paused integration/regression testing until all code is complete. Earlier 15-test evidence predates these extensions and must not be reported as acceptance of them.

## Identity and current authorization

Every internal endpoint except `/health` requires `X-UAP-Service-Token`; missing configuration fails closed. Core supplies all trusted `context` fields: tenantId, subject, roles, runId, packageId, version, snapshotId, approvalState. Model/source arguments cannot override context. Connection/knowledge/Skill import operations need a persisted Core operation run even when they have no business snapshot.

Worker POSTs `/api/internal/executions/{runId}/authorize` to `UAP_CORE_BASE_URL`, with tenantId, subject, packageId, version, snapshotId, operation, capabilityId, effect, resource. The callback must return `{allowed:true,policyRevision}`. It is checked at execution start, each model request, each Skill/capability, each workflow node, after approval recovery and after knowledge retrieval. `operation=approve|cancel` identifies an authenticated reviewer, who may differ from the run owner; Core must verify that actor independently. Explicit `UAP_LOCAL_MODE=true` permits an honestly labelled local policy only when no Core URL is configured.

## Dynamic connections

- POST `/connections/discover` `{context,connection:{id,adapter,config,secrets}}`. MCP performs real initialize/tools/list. Other adapters return their configured schemas, explicitly without claiming connectivity verification.
- POST `/connections/execute` `{context,connection,operation:read|write|discover,arguments,idempotencyKey?}`. `discover` delegates discovery. Read responses retain capability evidence and expose `rows` and `sourceWatermark` when the adapter returns rows.

Allowed adapters: csv, sqlite, postgresql, mysql, http, mcp. Core must inject `config.tenants=[tenantId]`; personal connections also carry subjects. Hosts must appear in both `config.allowedHosts` and administrator `UAP_CONNECTION_ALLOWED_HOSTS` (HTTP/MCP may fall back to UAP_MCP_ALLOWED_HOSTS). MCP additionally enforces UAP_MCP_ALLOWED_HOSTS, UAP_MCP_READ_TOOLS and schema drift controls. Private network access requires explicit UAP_MCP_ALLOW_PRIVATE. File adapters require configured roots inside `UAP_CONNECTION_FILE_ROOTS` (OS path-separator list). PostgreSQL/MySQL accept only administrator-registered SELECT with tenant parameter binding and read-only transactions.

Secrets are a separate Core-decrypted object: `{dsn?,headers?:{Authorization:...}}`. They never enter action hashes, returned discovery configs or evidence. No arbitrary SQL, host shell or model-chosen connector configuration. MCP config.toolName is the preferred selected tool; compatibility arguments.name is removed before the tool call when config.toolName is absent.

## Actions

POST `/actions/execute` `{context,package,actionId,inputs,idempotencyKey,expectedPackageVersion?,target?:{id,type,expectedRevision}}`. Package version binding is separate from object revision. Compatibility numeric expectedVersion is accepted only with target id/type. Target expectedRevision is copied into capability arguments; Core performs local object CAS validation, and external adapters must use source-system transaction CAS. Action effect must equal the administrator capability effect. An action requiring approval returns WAITING_APPROVAL before effects. Human capability policies require persisted approval. Automatic policies require explicit tenant+subject grants and trusted `context.approvalPolicy=automatic,automaticGrantVerified=true`. OPA independently checks the operation when configured.

The persistent journal binds tenant/capability/idempotency key to arguments, capability configuration and snapshot. Completed repeats return the same receipt. Interrupted or failed effects are UNKNOWN_EFFECT; blind retry is prohibited. A timeout is never a successful business receipt.

## SKILL.md

POST `/skills/import` `{context,source,allowedToolIds,availableSkillIds}` -> `{skill}`. Core persists the returned Skill in its own draft/package model. allowedToolIds may include server capability registry IDs and trusted Core capability-binding IDs; publication validates the final manifest, connection revisions and grants. Frontmatter supports id/name, description, version, inputSchema, outputSchema, toolIds or allowed-tools, dependencies, metadata. YAML is safe-loaded; aliases, hooks, scripts, unrecognized fields and unknown dependencies are rejected. Instructions remain Markdown data. No package installation or imported script execution. Dependencies are validated references; Core must validate the full package dependency graph before publishing.

## Knowledge

- POST `/knowledge/ingest` `{context,datasetId,documentId,name,text,metadata?,allowedSubjects?}`.
- POST `/knowledge/ingest-file` multipart file, context JSON string, datasetId, documentId, optional allowedSubjects JSON string.
- POST `/knowledge/search` `{context,datasetIds?,query,topK?:1..50,minScore?:-1..1}` -> `{results,matches,embeddingModel,embeddingDimensions,policyRevision,limitations}`; matches is a compatibility alias.

Ingestion extracts real document text, chunks with offsets, calls a real OpenAI-compatible `/embeddings` gateway, archives originals and evidence JSON to S3, and commits PostgreSQL document/chunk records with pgvector values. Missing model/storage/database fails explicitly; there are no hash/random embeddings. Default ACL is the uploader only. Tenant-wide `['*']` or granting another subject requires ADMIN. IDs are stable ASCII identifiers. Search SQL applies tenant+ACL+dataset+model+dimension filters before vector comparison. Each match includes citationId, document/chunk IDs, sourceDigest/sourceTime, offsets, text, score and original/evidence keys. Similarity is retrieval evidence and cannot replace a rule decision. Extraction has no OCR or spreadsheet formula execution. Originals/evidence can remain archived after index failure and require reconciliation; no deletion is attempted.

Required env: UAP_KNOWLEDGE_DSN, UAP_EMBEDDING_BASE_URL, UAP_EMBEDDING_MODEL, optional UAP_EMBEDDING_API_KEY/DIMENSIONS, UAP_S3_ENDPOINT/BUCKET/ACCESS_KEY/SECRET_KEY/REGION. Deployment creates the vector extension and the S3 bucket/application identity. Current vector search is exact and bounded by query result count; ANN indexing is an operations tuning task, not claimed here.

## Temporal workflow bridge

- POST `/workflows/start` `{context,package,workflowId,objects,decisions,inputs,mode,prompt}` -> `{workflowId:temporalHandle,runId:coreExecutionId,temporalRunId,domainWorkflowId,status:STARTED}`.
- GET `/workflows/{coreExecutionId}?tenantId=...` -> durable state/result. Core verifies authorized ownership before proxying. Tenant-qualified hashed Temporal IDs prevent handle collision.
- POST `/workflows/{coreExecutionId}/approve` `{tenantId,subject,nodeId,expectedRevision,decision:approve|reject}`. Here nodeId is the pending approval invocation key returned by status, not just a reusable package node ID. Temporal updates validate and return a result; stale decisions are rejected.
- POST `/workflows/{coreExecutionId}/cancel` `{tenantId,subject,reason}`. Cancellation stops at the next safe boundary and interrupts durable waits. It does not claim rollback of an in-flight external write.

The persisted interpreter implements the following node contract:

| Type | Required options | Behavior |
|---|---|---|
| start/end | start.next has one target; end.next=[] | Entry/termination |
| rule | ruleId,next | Actual semantic FEEL/DMN evaluation |
| skill | skillId,next | One declared Skill and its registered tools |
| agent | agentId,next,optional mode | Bounded deterministic or structured model Agent |
| action | actionId,next,optional target | Registered action, stable per-invocation idempotency |
| human | next,optional approvalTimeoutSeconds | Durable input/revision-bound approval |
| condition | expression,onTrue,onFalse | Actual FEEL boolean; unknown is not false/pass |
| parallel | branches:[nodeId or {target}],join | Up to 16 concurrent isolated branches, explicit join |
| wait | durationSeconds,next | Temporal timer, 0..604800 seconds |
| batch | itemsPath,body,join,maxItems,next | Sequential bounded item subgraph; item and itemIndex supplied |

All nodes may declare requiresApproval, node inputs, maxIterations:1..1000, onError and onTimeout. Nodes require explicit valid continuation; current bounds enforce maxNodeExecutions:1..2000 (default 500), payload limits and maxItems:1..10000. An onError branch never hides/replays UNKNOWN_EFFECT or an action failure. Each visit has a unique persisted invocation record and approval revision over package/snapshot/objects/inputs/prior outputs. A human node records a review but does not automatically authorize a later write with different inputs; the write/Skill/Agent obtains its own bound approval when its capability policy requires one.

Workflow and approval state live in Temporal history, not process memory. Workflow code does no environment/network/file access. Activities perform current policy checks and effects with maximum_attempts=1. `UAP_SEMANTIC_BASE_URL` is required for rule/condition nodes. Run the interpreter with `python -m uap_worker.temporal`. Live restart/recovery and container acceptance remain unverified until the coordinated test phase.

## Model budgets and evidence

Model mode uses structured one-Skill-at-a-time selection, observes actual outputs and finishes with a schema-checked cited narrative. Only the selected Agent whitelist is available. Each request rechecks permission. Step/tool/time budgets apply; token budgets conservatively account for input/output characters and provider usage, including the final narrative. Missing model configuration fails before any tools. Deterministic runs are explicitly labelled and never claim an LLM call. Source facts, retrieved evidence and semantic decisions stay distinguishable; unknown decisions remain unknown.

Model-selected arguments never inherit approval of run inputs. Write Skills and their dependents are omitted from model inventory; the capability resolver is checked again immediately before execution and the actual call enforces required_effect=read. Agent budget supports maxSteps<=12, maxToolCalls<=32, maxTokens<=100000 and timeoutSeconds<=180; server limits also apply. Read-only experts use collaboration.agents/maxDepth (eight peers, depth three), shared budgets and cycle checks. Writes use separately approved fixed-parameter Actions/Workflows.

## Publication and capability manifests

POST /packages/validate-definitions accepts {package,trustedBindings,context:{tenantId,subject,roles}} from authenticated Core without a run ID. It validates schemas, Skill dependency closure/cycles, Agent whitelist/budgets/expert graph, Action effect/policy, workflow references/edges/reachability/bounds, grants and report.resultSchema. It returns {valid,capabilities,limitations}. This is definition validation, not connectivity or engine acceptance. Skill import may allow registry IDs and trusted Core binding IDs; full publication pins the final manifest and connection revisions.

Public capability specs omit unset optional fields and expose configDigest. Both registry and dynamic Core resolution compare expectedCapabilityDigests against the current canonical configuration, excluding id/_secrets/configDigest. Drift requires publication of a new package version. Automatic writes require explicit tenant and subject lists and a current capability-specific automatic grant from Core; caller markers do not confer a grant. Action policy supports only preconditions:[{id,expression}], evaluated by the actual FEEL service; false/unknown/missing/nonboolean fails before the adapter. Unknown policy keys are rejected.

## Structured tables

POST /tables/parse receives multipart file/context JSON/optional sheet and returns columns,rows,sourceDigest,metadata. It parses UTF-8 CSV/XLSX with a 20 MB file bound, 10000 data rows, 256 columns and 64 sheets. Headers must be unique nonempty text; row widths must match. Formulas, error cells and formula-like text are denied. Ambiguous multiple worksheets require explicit selection. Long integer/decimal identifiers are preserved as text; dates use ISO text with typed columns. Overflow fails without partial output. Successful metadata.complete is true. Core persists preview/digest/CAS and performs the object commit; parsing itself does not commit objects. CSV/SQL connection reads likewise mark complete only after bounded complete reads, and CSV overflow errors instead of silently truncating.

## Full report contract

POST /render accepts {template,data,context,resultSchema?} and requires data.result with summary,facts,decisions,citations,limitations,modelUsed. Optional report.resultSchema is a JSON Schema object composed with the mandatory full-result schema, so it cannot weaken that contract. Local fragment references are allowed; remote references and changed base URIs are denied. Agent/Workflow completion validates the same full result before rendering. Core uses this renderer for Action reports, previews and report revisions.

Responses and evidence bind resultDigest, resultSchemaDigest (canonical effective schema, including the default full-result schema when omitted) and templateDigest (original UTF-8 template bytes). Templates format prepared values; calls/imports/assignment/arithmetic and nested/recursive loops are denied. Autoescape, no remote/file resources, AST/data/output bounds and expansion-bounded filters apply. Existing templates that calculate values must move those calculations upstream.

## Registered computation sandbox

Administrator registry capabilities may use adapter=sandbox,effect=read,script,image pinned by SHA256,inputSchema,outputSchema,timeoutSeconds. Core dynamic bindings cannot upload scripts or select sandbox. Users/models submit schema-validated JSON inputs only; the registered script exposes main(inputs). Image must also occur in UAP_SANDBOX_ALLOWED_IMAGES. Adapter result is {result,sandbox:{image,exitCode,containerName}}.

Docker has no network, read-only root, nonroot UID, dropped capabilities, no-new-privileges, bounded PID/memory/CPU/tmpfs/time/output, read-only task/input/runner mounts and no Docker socket inside the task. Cleanup removes/verifies the exact named container; uncertainty fails explicitly. Host Docker access and image provisioning are runtime prerequisites and remain unverified; no host-execution fallback exists.

## Static-only delivery status

New tests/test_tables.py, test_definitions.py, test_execution_boundaries.py and test_reports_sandbox.py contain boundary tests for coordinated execution. They have not been executed during this extension phase. scripts/verify_temporal.py now uses DomainWorkflow with workflowId and start/human/end nodes, requires a real persisted Core fixture and reviewer authorization, and accepts only an explicit existing service address or local binary; it never automatically downloads a server. Its recovery proof is limited to two worker processes and one human-review invocation. README.md documents invocation and prerequisites. SDKs include recover, snapshot retry and deployment history; live API compatibility remains unverified.
