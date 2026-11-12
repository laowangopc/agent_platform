# Routing Map

Classify the requested outcome before authoring, transforming, or reviewing. A source document is optional.

| User intent, brief, or source content | Primary module | Supporting module |
|---|---|---|
| New or existing PRD, SRS, feature spec, product change, acceptance criteria | PRD module | Tool contract, Harness rule, process |
| New or existing operation manual, knowledge-base article, FAQ, policy explanation | Knowledge module | Process, Harness rule |
| Approval flow, status flow, dispatch flow, exception handling | Process module | Harness rule, PRD |
| Permission, export, state transition, risk level, device command | Harness rule module | Process, tool contract |
| Agent tool, AI gateway, data query, report generation, download URL | Tool contract module | Harness rule, knowledge |
| Mixed brief, document, or document set | Split by content type | Produce one coherent deliverable or governed artifact set |

## Mixed Document Rule

When a document contains multiple content types, build a module map:

| Section | Content type | Module | Output artifact |
|---|---|---|---|

Then author or edit each section with the proper module. Do not force all sections into one format.

## Mode and Module Are Independent

- Mode answers how to work: Create, Transform, Review, or Normalize.
- Module answers what structure to apply: PRD, knowledge, process, Harness rule, or tool contract.
- Example: creating a refund policy may use Create mode with knowledge, process, and Harness modules.
- Example: auditing a legacy PRD may use Review mode with the PRD and tool contract modules.

## Common Decisions

- If it describes what the system should build: PRD.
- If it explains what business users need to know: knowledge.
- If it describes who does what next: process.
- If it decides allow, deny, require review, risk level, or export policy: Harness rule.
- If an Agent or service calls it: tool contract.
