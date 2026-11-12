# Tool Contract Module

Use this module for Agent tools, AI gateway calls, data-query assistants, export services, report generators, and backend APIs.

## Contract Fields

- Tool name
- Business purpose
- Caller role
- Required permission
- Endpoint or function name
- Input schema
- Output schema
- Error codes
- Rate/volume limits
- Audit fields
- Harness decision points

## Data Query Fields

- queryType
- projectId
- roadSectionId
- timeRange
- status
- riskLevel
- exportFormat
- page/pageSize
- sort

## Download Governance

Generated downloadable files should define:

- file type
- source query conditions
- creator
- creation time
- permission scope
- expiry time
- watermark policy
- sensitive-field redaction
- download audit record

## QA Rules

- Every required field has type, description, and allowed values when applicable.
- Output schema includes stable IDs, timestamps, and source metadata.
- Error responses distinguish permission denial, invalid query, no data, and system failure.
- Tool contract references the Harness decision that allows or rejects the call.
- The YAML template is a contract outline, not a complete OpenAPI document. Use an explicit supported schema dialect for standalone JSON Schemas; keep external references bundled locally when using the supplied validator.
- Run `python scripts/validate_schema.py input.schema.json --valid examples/allowed.json --invalid examples/rejected.json --report schema-checks.json`. Repeat fixture arguments for additional boundary/missing-data cases. A schema pass does not prove API behavior or permission enforcement.
