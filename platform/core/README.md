# Core service

Java 21 / Spring Boot 3.5.16. Local storage uses H2 file persistence; the production profile uses an explicitly configured PostgreSQL URL and JWT issuer. `UAP_DEV_TOKEN` is required for local authenticated access. Identity and tenant are server-owned locally; production accepts signed JWT identity claims, never caller identity headers. Internal service calls use `UAP_SERVICE_TOKEN`.

The service binds to `127.0.0.1:8088` by default. Set `UAP_CORE_HOST=0.0.0.0` for a container network and expose only the intended ingress. `UAP_CORE_PORT`, `UAP_SEMANTIC_URL`, `UAP_WORKER_URL`, database settings and allowed origins are environment-configurable. No credentials are embedded in source.

Build and test with `mvn -f core/pom.xml verify`. Start the resulting executable JAR with `java -jar core/target/core-0.1.0.jar`. Run copies should be placed outside Maven target so active Java processes do not lock build outputs.

## APIs and events

`GET /api/openapi` returns actual generated OpenAPI metadata; `/api/swagger-ui` serves its interactive UI. Both require bearer authentication. The public JSON protocol schemas are in `../contracts/`.

`GET /api/events` is an authenticated server-sent event stream backed by persisted tenant audit rows. Use fetch streaming with an Authorization header; native browser EventSource does not supply arbitrary Authorization headers. It emits `connected`, `audit` events with cursor IDs and keepalive comments. Reconnect with `Last-Event-ID` or `?after=<cursor>` to resume. A stream without a cursor starts at connection time. Tenant streams and total concurrent streams are bounded.

## Data, execution and evidence

Published packages are immutable. Rollback creates a new draft version from the chosen published version. Object mutations use explicit expected revisions. SQL rows, projection outbox, snapshots, runs, artifacts and audit records are tenant-scoped. Snapshots pin source object revisions, package digest and projected Turtle; they are not refreshed in place.

Optional `objectTypes[].fields[].refType` maps a string identifier to an OWL object-property relation. Ordinary string fields remain literals. `inputBindings` are an ordered list of `{name, expression}` FEEL expressions. They receive immutable snapshot `objects`, the untrusted original `requestInputs`, and earlier binding results. Computed bindings override caller values with the same name. Unknown binding results overwrite them with null; no caller fallback is applied. The artifact evidence records expressions, values, engine outcomes, input override markers and snapshot digest. A missing input must remain unknown through business decisions.

Write-action human approval is a package policy, not a universal requirement: `requiresApproval` must explicitly be true or false. Registered capability policy is additionally enforced by the worker. Core records approval transitions using optimistic revisions; rejected, failed and uncertain effects are not automatically retried.

Workflow publication checks references, exactly one start, end reachability, no unreachable nodes, bounded batch/wait values and cycles. Every cycle must cross an explicitly bounded node (`maxIterations` in 1..1000). These publication checks do not themselves execute a workflow; workflow execution and runtime budgets belong to the worker.

## Verification boundary

CoreIntegrationTest verifies authentication, tenant scoping, immutable versions/rollback, golden-result publication gating, CAS, snapshot revisions, roles, approval transitions, configured auto/manual policy, explicit remote failures, report evidence binding, inconsistent snapshots, OpenAPI, event cursors, workflow integrity, snapshot-to-input binding and relationship projection. Remote engines are mocked in this suite; actual Jena/OWL/DMN/FEEL, model, MCP, workflow and business-system acceptance require separate integration evidence.

## Independent Agent and Skill assets

`/api/agent-assets` exposes independent `agent` and `skill` assets to current builders and reviewers. Asset ownership comes from the authenticated subject. Each numeric semantic version owns a definition SHA256, source package, evaluation policy, optimistic revision and review record. Lifecycle transitions are `DRAFT → REVIEW → RELEASED → DEPRECATED → RETIRED`; rejection returns the candidate to `DRAFT`. Definitions are editable only in `DRAFT`. Even an administrator cannot approve their own release.

Create an asset with `{id,kind,name,version,sourcePackage:{packageId,version,definitionId}}` to import an immutable published candidate, or create a draft with `definition`. `POST /{id}/versions` creates another draft. `PUT /{id}/versions/{version}` accepts `expectedRevision`, `definition`, optional `sourcePackage`, and optional `evaluationPolicy`. A standalone draft must bind a published executable candidate before it can be evaluated. Editing a definition does not edit its source package: run a newly published candidate with that exact definition to evaluate changes.

`POST /{id}/versions/{version}/evaluations` accepts unique persisted `runIds` and explicit output assertions, such as `{path:"result.summary",operator:"contains",expected:"verified"}`. Supported operators are `eq`, `contains`, and `exists`; paths start with `result.`. The server checks the precise candidate package/version/digest, actual Agent selection or Skill execution, definition digest, execution completion and output assertions. It never accepts a caller's `passed` claim. Policy supports `requiredMode` (`deterministic` or `model`) and `minimumCases` (1–100); model policy additionally requires recorded `modelUsed=true`. The latest evaluation must pass and match the current source and policy before submit or approval. These assertions are explicit checks, not automatic proof of semantic quality, adversarial robustness or real customer acceptance.

Lifecycle operations use `POST /{id}/versions/{version}/{submit|review|deprecate|retire}` with `expectedRevision`; review also supplies `decision` and optional `note`, while deprecation/retirement require a note. Evaluation history, version reads, export and usage are separate endpoints. `GET /{id}/usage` counts package-level executions of packages that explicitly reference the asset; it does not claim every referenced Skill ran in each task.

Export returns a definition plus an `assetReferences` entry containing `assetId`, `version`, `kind`, `definitionId`, `digest` and `dependencyDigest`. The latter pins recursively used Skills, collaborating experts and capability bindings. Embed the full exported reference and definition into a new DomainPackage version. Candidate-package publication itself can precede independent asset release; released references become mandatory only when explicitly declared. No existing package is silently upgraded. New assembly accepts `RELEASED`; immutable previously published packages can keep using `DEPRECATED`; `RETIRED` blocks new execution and runtime/tool continuation while historical authorized evidence remains readable. Rollback never reverses external effects.

## Business application facade

`GET /api/business/apps` and `GET /api/business/apps/{id}` expose authorized published applications. Optional `businessApp` contains `name`, `description`, `agentId`, `mode`, `inputSchema`, `samplePrompts`, `enabled`, and `hidden`. The server selects the numerically latest published version, its configured Agent and an authorized READY snapshot of that exact version. A new release without data is reported unavailable; an older snapshot is never substituted. Existing packages remain compatible using their first Agent and deterministic execution when `businessApp` is absent.

`POST /api/business/apps/{id}/tasks` accepts business `prompt` and `inputs`. The facade supplies package, Agent, mode, version, identity and snapshot; caller technical overrides are rejected. An existing Harness `sessionId` additionally requires `expectedRevision` and `clientTurnId`; the session must match the application version and Agent. The initial business-form validator supports top-level object `required`, field types, `enum`, and `additionalProperties=false`; it is a documented subset rather than a complete JSON Schema validator. Actual Skill/capability execution still validates its schemas.

`GET /api/business/tasks?scope=mine|approvals`, task reads, `/approve`, and `/resume` reuse the core permission and execution rules. Own tasks are filtered by subject before pagination; approval tasks require a reviewer and current authorization. Business DTOs include names, request inputs, summaries, status, approval needs and artifact references, without execution context or raw internal configuration. Credential-named input fields are recursively redacted. Known engine limitations are expressed in Chinese for business users; unfamiliar limitations produce a conservative notice, while original wording remains in archived execution evidence. Business approval is separate from Agent run completion and asset release review.

`AgentAssetLifecycleTest` adds control-plane cases for independent release, evaluation evidence, self-review, immutable dependency pins, retirement, tenant/revocation boundaries and the business facade. Remote engines are mocked. During the 2026-10-24 development batch only `-DskipTests test-compile` was run; these new test cases await the consolidated test phase requested by the user.
