# Source and Acceptance Traceability

Use for implementation handoffs, material transformations, and governed document sets. Small notes may keep the same information inline; do not force a sidecar file for every edit.

## Record Only Actual Evidence

Assign `SRC-{MODULE}-{NUMBER}` to original sources. Record source version/status, applicability and a precise locator (section/page/line/message). For local originals, preserve a byte hash when reproducibility matters. A URL or hash does not establish authority or prove the output faithfully interprets it.

For each material feature/rule, record:

- ID and applicable version/role/endpoint.
- `confirmed` (sourced fact), `decision` (a real user/owner decision), `assumption`, or `tbd`.
- Supporting source IDs; unresolved conflicts, omitted conditions and material changes.
- Scenarios and acceptance IDs, including applicable negative/boundary/missing-data cases.

No evidence means assumption/TBD, not invented approval. Distinguish a product target from existing implementation or formal acceptance. When sources conflict, preserve the conflict unless the governing source or user resolves it.

## Optional Machine-Checked Sidecar

Copy `assets/standardization-templates/traceability-template.json` next to the document. Replace all example IDs/locations with the actual source and requirement set. Do not leave sample hash values or labels disguised as real evidence.

- `schema_version`: `1`.
- `sources[]`: `id`, exactly one `path` or `uri`, a `locator`, and `authority` (what is actually known about its status). `path` resolves relative to this JSON; `sha256` is optional but required for snapshot verification. Remote URIs are recorded only and never fetched by the checker.
- `items[]`: `id`, `status`, `sources`, `scenarios`, `acceptance`. Each defined feature and rule must have a row when `--trace` is supplied. Confirmed/decision rows need sources; all feature/rule rows need valid scenario and acceptance links.
- `external_ids[]`: `id` and `reason` containing the external location and applicability. This allows a documented reference but does not count an unavailable external scenario as verified coverage.

Run from any working directory using the actual skill-script path:

```text
python <skill-dir>/scripts/validate_prd.py prd.md rules.md --trace traceability.json --report checks.json
```

Static coverage proves declared links exist. Review each link's business meaning: a shared scenario that does not exercise the rule is not meaningful coverage. Record runtime coverage only after running tests.
