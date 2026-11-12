# Verification

Use this reference before delivering created, transformed, reviewed, or normalized documents.

## Universal

- Purpose, audience, scope, owner, status, version, and applicability are explicit.
- Confirmed facts, decisions, assumptions, and unresolved items are distinguishable.
- Draft content is not presented as approved or effective.
- Authoritative claims cite or name their source; unknown authoritative values use `TBD`.
- Stable IDs connect related requirements, rules, scenarios, fields, states, decisions, interfaces, and tests.
- Material transformations and source conflicts are disclosed.
- The delivery states operating mode, modules used, validation performed, and remaining limitations.

## PRD/SRS

- Feature IDs follow `F-{MODULE}-{NUMBER}`.
- Rules have `R-{MODULE}-{NUMBER}` IDs.
- Scenarios have Given/When/Then.
- Business rules, UI behavior, data fields, permissions, and states are separated.
- Acceptance criteria are testable.
- Each feature has its own scenario and acceptance links; finding a single scenario somewhere in the document is insufficient.
- For implementation handoff, map each feature/rule's provenance, confirmation status, scenarios, and acceptance using `references/traceability.md`. Report missing mappings instead of counting headings as coverage.

## Knowledge Base

- Each topic has metadata.
- Each topic can be understood when retrieved alone.
- Important images and tables have textual equivalents.
- Retrieval questions cover direct, synonym, role, exception, and version queries.

## Process

- Trigger, actor, gateway, exception, escalation, and end state are defined.
- State transitions have guard conditions and audit evidence.
- A drawing or Markdown table is a process specification. Actual `.bpmn` output requires model/schema checks; engine deployment and path tests are separate evidence. Check applicable rejected transitions and exception completion as well as the happy path.

## Harness

- Decision table has inputs, hit policy, outputs, reason codes, and tests.
- Test cases include positive, negative, boundary, conflict, and missing-data cases.
- Prompt-only rules are converted into executable boundaries when production safety matters.
- A CSV decision table is not executable DMN. Check conflict/overlap and missing-input behavior using the chosen engine or code; do not claim this merely because case rows were written.

## Tool Contract

- Input and output schemas are explicit.
- Permission scope and Harness decision are named.
- Error codes and audit fields are included.
- Download links include expiry, watermark/redaction policy, and audit requirements.
- For standalone schemas, run `scripts/validate_schema.py` with expected-valid and expected-invalid payloads. It rejects external references and performs no network calls. Requires `jsonschema`; if absent, use the task environment rather than claim a pass.
- Whole OpenAPI validation, authorization enforcement, contract tests against implementation, and real service responses remain separate checks.

## Mode-Specific Checks

- Create: a document brief exists, assumptions are visible, and the result is Draft unless approval is confirmed.
- Transform: source-to-output traceability exists for material rules and decisions.
- Review: every finding includes evidence, impact, and recommended action.
- Normalize: canonical terminology, precedence, version status, and source lineage are defined.

## Reader and Evidence Levels

For a document another person or Agent will use without the chat, read `reader-review.md`. Answer realistic task questions using only the document and its permitted sources; fix missing context and ambiguous instructions. Record self-review separately from an independent reader pass, and do not create approval gates unless the user requests them.

Report each relevant layer as performed/pass, performed/fail, or not performed, with artifact locations:

1. Static document checks: sections, IDs, scenario structure, declared links and source hashes.
2. Format/schema checks: a real JSON Schema, whole OpenAPI document, BPMN or DMN model checked by named tooling.
3. Reader comprehension: tasks and evidence-backed findings; identify whether the reader was independent.
4. Runtime verification: actual payloads, engine paths/decisions or API results; tests written is not tests run.

A pass at one layer does not imply the others or business-owner approval. Avoid a single unqualified “all checks passed” when material layers were not run.
