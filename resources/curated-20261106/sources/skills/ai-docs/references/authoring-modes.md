# Authoring Modes

Choose the operating mode before applying content modules. The mode controls how evidence, unknowns, and changes are handled; the module controls the document structure.

## Create

Use Create when the user provides a goal, business decision, interview notes, or a short brief rather than an authoritative source document.

Build a minimum document brief:

- document purpose and expected decision or action
- target audience and applicable roles
- scope and explicit exclusions
- business owner and expected approver
- known facts and user-confirmed decisions
- assumptions and unresolved questions
- required output format, language, and delivery date
- confidentiality and publication status

Then:

1. Select the primary and supporting modules.
2. Create a section blueprint before drafting long content.
3. Use stable IDs for requirements, rules, scenarios, decisions, fields, and interfaces.
4. Mark unknown authoritative values as `TBD`; do not guess them.
5. Add verification artifacts appropriate to each module.
6. Label the result `Draft` unless approval or publication status is explicitly confirmed.

## Transform

Use Transform when source documents, screenshots, tables, or legacy materials exist.

1. Inventory source name, owner, version, effective date, status, and authority.
2. Identify duplicates, conflicts, obsolete versions, image-only rules, and missing applicability.
3. Create a source-to-output map for material rules and decisions.
   Use `traceability.md` when a machine-checkable source-to-test map will help the handoff; preserve source locators and actual confirmation state.
4. Preserve meaning unless the user authorizes a change.
5. Record material rewrites, omissions, conflict resolutions, and unresolved items.

## Review

Use Review when the user asks for assessment, gap analysis, compliance checking, or recommendations.

1. Define the review baseline: skill standard, named policy, template, schema, or acceptance criteria.
2. Report findings with location, evidence, impact, and recommended action.
3. Distinguish defects from optional improvements.
4. Do not modify source files unless the request includes editing.

## Normalize

Use Normalize when multiple documents must become one governed document set.

1. Define canonical terms, IDs, metadata, status values, and precedence.
2. Separate current, historical, draft, and conflicting content.
3. Preserve source lineage and effective dates.
4. Produce an index or manifest when the result contains multiple artifacts.

## Completion Report

For every mode, report:

- operating mode and modules used
- output artifacts
- confirmed sources and decisions
- assumptions and `TBD` items
- conflicts or material transformations
- verification performed and remaining limitations

Keep document structure checks, schema/model checks, reader review, runtime tests, and owner approval distinct. The completion report must identify the actual layers performed, not imply execution from authored scenarios alone.
