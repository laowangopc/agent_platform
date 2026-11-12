---
name: ai-docs
description: Create, transform, review, or normalize enterprise requirements and business documents with source traceability and testable acceptance. Use for PRD/SRS, manuals and knowledge topics, process/state specifications, decision tables, and Agent/API contracts. Separates document checks, schema checks, reader comprehension, and actual runtime verification; does not make prose an executable process or enforceable rule.
metadata:
  version: "2.0.0"
---

# AI Docs

## Purpose

Use this skill as both:

- an authoring standard for creating enterprise documents from goals, decisions, interviews, or a short brief; and
- a transformation standard for restructuring, reviewing, or normalizing existing documents.

Produce documents that separate human guidance, business process, decision specifications, data contracts, and verification evidence. Preserve the user's authoritative facts and business meaning; scale detail to the requested deliverable.

## Choose the Operating Mode

Select the mode before writing. Read `references/authoring-modes.md`.

- **Create**: Build a new document when no authoritative source document exists.
- **Transform**: Convert existing material without silently changing its business meaning.
- **Review**: Identify gaps, conflicts, ambiguity, and non-testable requirements; edit only when requested.
- **Normalize**: Align multiple documents to one governed structure, terminology set, and version policy.

Mixed requests may use more than one mode. State the selected mode or sequence in the deliverable.

## Routing First

Before authoring or editing, classify the business content:

- PRD/SRS/product feature/change/acceptance criteria: use the PRD module.
- Knowledge-base article, FAQ, operation guide, manual, or policy explanation: use the knowledge module.
- Workflow, approval, handoff, state transition, or exception path: use the process module.
- Permission, export, risk, state-machine, device-control, or safety boundary: use the Harness rule module.
- Agent tool, data query, report, export, download, or backend API call: use the tool contract module.
- Mixed document: use the route map, then split the document into modules and produce one coherent deliverable.

Read `references/routing-map.md` for the decision matrix.

## Standard Mix

- PRD layer: structured feature specs, OpenSpec-style Given/When/Then scenarios, acceptance criteria, data dictionaries, and validation.
- DITA-style knowledge layer: one topic answers one business question, with metadata and retrieval tests.
- BPMN-style process specification: trigger, role, activity, gateway, exception, escalation, end state.
- DMN-style decision specification: decision table, hit policy, reason code, audit evidence, test cases.
- OpenAPI/JSON Schema tool layer: stable tool contracts, permissions, schemas, errors, audit, download governance.

These are authoring conventions. A Markdown process, CSV decision table, or YAML tool description is not a BPMN/DMN model, valid OpenAPI document, or deployed enforcement. Claim executable behavior only for the actual generated artifact and the checks or engine runs performed.

## Workflow

1. Establish the document contract.
   - Define purpose, audience, scope, status, source of truth, and target format. Add owners, approval/effective dates, confidentiality, and version metadata when they matter; use `TBD` rather than inventing them.
   - Separate confirmed facts, user decisions, assumptions, and unresolved questions.
   - Ask only for information that blocks a materially correct result; otherwise use explicit `TBD` markers and proceed.
   - Reuse available briefs, source documents, and decisions. Do not add a planning document or recurring approval round as a prerequisite to writing.

2. Select the operating mode.
   - For Create, build a content blueprint from the brief.
   - For Transform, inventory sources and preserve traceability.
   - For Review, define review criteria and return evidence-backed findings.
   - For Normalize, define canonical terminology, applicability, precedence, and version rules.

3. Route and segment.
   - Use `references/routing-map.md`.
   - If the document is mixed, create a module map before authoring.
   - Keep formal Word/report appearance when required, but make the internal content structured.

4. Author with the relevant module.
   - PRD/SRS: read `references/prd-module.md`; use `assets/prd-templates/`.
   - Knowledge/RAG: read `references/knowledge-module.md`; use `assets/standardization-templates/knowledge-topic-template.md`.
   - Process: read `references/process-module.md`.
   - Harness rules: read `references/harness-rule-module.md`; use `assets/standardization-templates/dmn-decision-table-template.csv`.
   - Tools/API/query: read `references/tool-contract-module.md`; use `assets/standardization-templates/tool-contract-template.yaml`.

5. Resolve cross-module links.
   - Link requirements to rules, scenarios, fields, states, APIs, decisions, and evidence using stable IDs.
   - Define precedence when policy, process, rule, and interface behavior conflict.
   - For requirement handoffs and material transformations, read `references/traceability.md`. Map source locations and status to requirements/rules, then to scenarios and acceptance. Keep unverified assumptions visible.

6. Add verification.
   - Read `references/verification.md`.
   - For PRD/feature Markdown, run `scripts/validate_prd.py` with the matching profile. It checks each definition and reference; use `--trace` for source hashes and declared coverage. It does not judge business meaning.
   - For knowledge assets, create retrieval questions.
   - For Harness rules, create positive, negative, boundary, conflict, and missing-data cases.
   - For tool contracts, check schemas, permissions, errors, and audit fields.
   - For standalone JSON Schemas, run `scripts/validate_schema.py` with valid and invalid fixtures when available. Validate whole OpenAPI files and real process/decision models with appropriate installed tooling; record unavailable validation as not performed.
   - For handoff documents, use `references/reader-review.md` to test understanding without relying on the conversation. A self-review is not an independent reader test.

7. Deliver.
   - State the operating mode, modules applied, assumptions, unresolved items, validation performed, and generated files.
   - Keep generated files UTF-8.
   - For Word/DOCX, use an available document tool and render/inspect the result. Do not assume a skill named Documents exists; if rendering is unavailable, report that formatting remains unverified.

## Assets

- `assets/prd-templates/prd-template.md`
- `assets/prd-templates/feature-template.md`
- `assets/prd-templates/scenario-template.md`
- `assets/prd-templates/data-dictionary-template.md`
- `assets/prd-templates/interface-template.md`
- `assets/standardization-templates/normalized-word-outline.md`
- `assets/standardization-templates/knowledge-topic-template.md`
- `assets/standardization-templates/dmn-decision-table-template.csv`
- `assets/standardization-templates/tool-contract-template.yaml`
- `assets/standardization-templates/traceability-template.json` (optional machine-checked provenance and coverage)

## Guardrails

- Do not invent company facts, policy decisions, legal thresholds, approvals, production permissions, API behavior, or source authority. Mark unknowns as `TBD`, assumption, or decision required.
- Do not present draft assumptions as approved or effective rules.
- Do not silently change business meaning during transformation; record material changes and unresolved conflicts.
- Do not use Prompt text as the only safety mechanism for production Agent behavior. Specify and test the actual code, policy/decision engine, or service boundary; writing a decision table alone does not enforce it.
- Do not force formal reports or meeting notes into PRD format unless they contain actual product requirements.
- Do not store obsolete and active rules together without version and effective-date metadata.
- Do not leave decisive knowledge only in screenshots, images, or complex merged tables.
- Do not mix UI behavior, business rules, data schema, and API contracts in one paragraph; separate them.
