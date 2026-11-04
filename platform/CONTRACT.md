# Universal Platform integration contract v1

This is the implementation contract, not a completion statement. All business example data is synthetic. Runtime service calls, persistence and engine calls must be real.

## Services

- Core Java/Spring HTTP :8088, API prefix `/api`, H2 file local profile, PostgreSQL deployment profile.
- Semantic Java HTTP :8091, internal endpoints below, actual Jena/OWLAPI/HermiT/DMN execution.
- Worker Python/FastAPI HTTP :8092, actual report generation, tools/model gateway and Temporal integration.
- Studio React/TypeScript :5173 development; production static files hosted separately/proxied.

## DomainPackage JSON

`id`, `version` (numeric semver), `name`, `description`, `ontology` {`turtle`, `shapes`}, `objectTypes` [{`id`,`name`,`fields`:[{`name`,`label`,`type`: string|number|integer|boolean|date,`required`:boolean}]}], `seedObjects` [{`type`,`id`,`values`:object}], `rules` [{`id`,`name`,`expression`: FEEL string,`inputs`:object}], `dmn` (optional XML string), `skills` [{`id`,`name`,`description`,`inputSchema`,`outputSchema`,`toolIds`:string[]}], `agents` [{`id`,`name`,`instructions`,`skillIds`:string[]}], `actions` [{`id`,`name`,`effect`:read|write,`requiresApproval`:boolean,`toolId`:string}], `workflows` [{`id`,`name`,`nodes`:[{`id`,`type`:start|rule|skill|agent|action|human|condition|parallel|wait|batch|end,`next`:string[], other node options}]}], `pages` [{`id`,`name`,`kind`:list|form|detail|kanban|chart|graph|tasks|report,`objectType`:string}], `report` {`title`,`template`: Jinja2 string}, `tests`:[object]. Fields absent default to empty arrays/objects, but references and contents must validate. OWL facts use namespace `urn:uap:<packageId>:`. No industry identifiers in engine code.

## Core API

All `/api` endpoints except health require Bearer token. Local profile uses configured `UAP_DEV_TOKEN` and server-owned dev subject/tenant; production uses JWT issuer, never accept identity headers. Local frontend asks for configured token; no token in source. Mutations require authorized role, and all resources are tenant-scoped.

- GET `/api/health`, GET `/api/me`.
- GET/POST `/api/packages`; POST imports complete draft JSON, GET includes id/version/name/status.
- GET `/api/packages/{id}/versions/{version}` -> full package plus status, digest, validation.
- POST `/api/packages/{id}/versions/{version}/validate`; POST `.../publish`; POST `.../seed`; POST `.../rollback` {`newVersion`}. Published versions immutable; rollback creates new draft/release from chosen historical version.
- GET/POST `/api/objects/{type}?packageId=...&version=...`; POST {`id`,`values`}; PUT/DELETE `.../{id}` with `expectedVersion` (optimistic version). GET -> array {id,type,values,revision,projectionStatus}.
- POST `/api/snapshots` {`packageId`,`version`}; GET `/api/snapshots?packageId=...`. Snapshot has id, packageId,version,status,createdAt,objectCount,sourceWatermarks,digest. GET `/api/snapshots/{id}`.
- POST `/api/semantic/query` {`snapshotId`,`query`}; POST `/api/semantic/entails` {`snapshotId`,`kind`:type|objectProperty,`subject`,`predicate`,`object`}.
- POST `/api/runs` {`packageId`,`version`,`snapshotId`,`agentId`,`prompt`,`inputs`:object,`mode`:deterministic|model} -> persisted run with id,status,result,reportHtml,artifactId. GET `/api/runs`, GET `/api/runs/{id}`.
- POST `/api/runs/{id}/approve` {`decision`:approve|reject,`expectedRevision`}; POST `/api/runs/{id}/resume`.
- GET `/api/artifacts/{id}` -> authorized HTML; GET `/api/artifacts/{id}/evidence` -> evidence JSON; PDF proxy when supported.
- GET `/api/audit`, GET `/api/capabilities`, GET `/api/system` -> actual integration health/capabilities, no fabricated PASS.
- `/api/mcp` JSON-RPC initialize/tools/list/tools/call exposes authorized package/query/run capabilities.
- JSON errors {code,message,requestId}; no secret values or stack traces.

## Internal semantic endpoints

- GET `/health` -> actual engine names and versions.
- POST `/validate` {`turtle`,`shapes`} -> {valid,consistent,profile,violations,errors,engine}.
- POST `/snapshot` {`id`,`turtle`,`shapes`} -> {id,status,consistent,validation,digest,assertedCount,derivedCount,engine}.
- POST `/query` {`id`,`query`,`mode`:asserted|materialized} -> {head,rows,mode,snapshotId}; forbid SERVICE and mutations.
- POST `/entails` {`id`,`kind`,`subject`,`predicate`,`object`} -> {truth:TRUE|FALSE|UNKNOWN|null,computeStatus:COMPLETE|TIMEOUT|INCONSISTENT|UNSUPPORTED|NOT_FOUND,explanation,snapshotId,engine}.
- POST `/decide` {`rules`:DomainPackage.rules,`inputs`:object,`dmn`:optionalXML} -> {decisions:[{id,name,status:pass|fail|unknown|not_applicable,value,reason,engine}],engine}.

## Internal worker endpoints

All internal service calls use `X-UAP-Service-Token` from `UAP_SERVICE_TOKEN`; fail closed when not set, except explicit local mode supplied by launcher.

- GET `/health` -> {status,modelConfigured,temporalConfigured,capabilities}.
- POST `/execute` {`context`:{tenantId,subject,runId,packageId,version,snapshotId},`package`:DomainPackage,`objects`:array,`decisions`:array,`prompt`,`inputs`, `mode`:deterministic|model} -> {status:COMPLETED|WAITING_APPROVAL|FAILED,result:{summary,facts,decisions,citations,limitations,modelUsed},reportHtml,evidence,artifactDigest}. Deterministic execution is explicitly labelled, never fake a model call. Model mode without gateway returns actionable failure.
- POST `/render` {`template`,`data`,`context`} -> {html,digest}; sandboxed template, autoescape, no remote resources.
- POST `/extract` multipart file -> {text,metadata,warnings} for PDF/DOCX/HTML/MD/CSV/XLSX.
- POST `/mcp/discover` {url,allowedHosts,headers} and `/mcp/call` {url,allowedHosts,headers,name,arguments}; enforce network allowlist, actual protocol, no credentials in responses.
- POST `/pdf` {html} -> PDF when Playwright browser available; otherwise explicit unavailable error.
- Provide SDK files and Temporal workflow/worker implementation under worker ownership; external Temporal may be unavailable locally and must be reported honestly.

## Evidence requirements

No success on timeout/unknown effect, no silent unsupported rule pass. Run/report bind package hash, data snapshot, source object revisions, semantic/decision engine, model route and citations. Source facts and inferred conclusions remain separate. Reports and logs must not expose credentials.
