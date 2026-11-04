# Deterministic document drafts

`DomainPackage.draftTemplates[]` holds immutable, versioned text templates. Each
definition requires `id`, `version`, `template`, `inputSchema`, `bindings`, and
an explicit nonempty `agentIds` whitelist. Every schema property has exactly one
binding to a declared top-level object field:

```json
{
  "id": "sample-draft", "version": "1.0.0",
  "agentIds": ["drafter"],
  "template": "业务对象：{{ customerName }}\n申请金额：{{ amount }}",
  "inputSchema": {
    "type": "object", "additionalProperties": false,
    "properties": {"customerName": {"type": "string"}, "amount": {"type": "number"}},
    "required": ["customerName", "amount"]
  },
  "bindings": {
    "customerName": {"objectType": "Application", "objectIdInput": "applicationId", "field": "name"},
    "amount": {"objectType": "Application", "objectIdInput": "applicationId", "field": "amount"}
  }
}
```

Use exactly one `objectId` (fixed identifier) or `objectIdInput` (a simple key in
the persisted run's original `inputs`). Dynamic scripts, paths into arbitrary
objects, external fetches, and fallback values from model/node inputs are absent.
Current tenant, object, and field permissions apply again at generation time.
Source values come exclusively from the pinned READY snapshot. Package and
snapshot integrity are checked against their stored digests.

A dedicated Skill declares `toolIds: ["document.draft"]`. Its actual inputs are
`{"tools":{"document.draft":{"templateId":"sample-draft","templateVersion":"1.0.0"}}}`.
For a workflow, put that object at `node.inputs.skills.<skillId>`; the bound
`applicationId` must already be in the original workflow run inputs. For a direct
Agent, use `run.inputs.skills.<skillId>`. The Core callback also validates the
persisted Agent or workflow Agent invocation and its template whitelist. The
capability accepts no template text or business field overrides.

Templates use the existing immutable Jinja sandbox and bounded filters. They
are plain text: literal HTML and data are escaped into inert HTML. A missing
bound value produces `【待补：field】`, `complete: false`, and an explicit incomplete
draft notice; invalid present values fail JSON Schema validation. Every result
has `status: DRAFT_ONLY` and `signable: false`, including a complete draft.
Template completeness never confers legal validity or signing approval.

`DocumentDraft` includes actual `draftText`/`draftHtml`, missing fields, field
citations with object revisions, package/run/snapshot identity, and template,
input, snapshot, binding, and draft digests. Cross-language hashing uses Core's
exact canonical JSON strings, avoiding Java/Python floating-point differences.
The result is retained in the existing persistent task result/checkpoint and
report archive; it is not an untracked temporary file. Ordinary execution,
Harness, and completed workflows expose `result.documentDrafts[]` and the latest
`result.documentDraft`. Reports should display `{{ result.documentDraft.draftText }}`
using normal escaping. The default report displays all document bodies.

Human task pending state exposes `documentDrafts`, `draftDigest`, and
`draftDigests`. Its revision/evidence binding already includes the exact prior
node outputs, including the draft body and digest. Existing Core approval checks
reject source-object revisions changed since the fixed snapshot. To change the
body or material, create a new object revision/snapshot/run; an old approval does
not authorize the revised content. A draft is a read capability that creates a
derived platform artifact; it neither writes the external system nor signs it.
