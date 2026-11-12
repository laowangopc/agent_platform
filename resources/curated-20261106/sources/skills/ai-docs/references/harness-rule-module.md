# Harness Rule Module

Use this module for production Agent boundaries. Prompt reminders are not enough for enforceable safety.

The CSV template is an authoring aid, not a DMN model or enforcement engine. Choose the execution target only when implementation is in scope; record DMN/model checks and actual decision tests separately from specification review.

## DMN-style Decision Fields

- Decision name
- Purpose
- Business owner
- Effective date
- Input fields
- Rule rows
- Hit policy
- Output/action
- Reason code
- Evidence/audit fields
- Fallback behavior
- Test cases

## Common Rule Types

- Permission rule: role, project, route segment, data scope.
- State-machine rule: allowed status transition.
- Export rule: file type, data volume, sensitivity, approval.
- Device-control rule: camera, drone, broadcast, signal control, manual confirmation.
- Knowledge-trust rule: source version, approval status, effective date.
- Risk rule: weather, severity, lane closure impact, event level.

## Required Test Cases

- Positive case: allowed action passes.
- Negative case: disallowed action is rejected.
- Boundary case: threshold, status, or effective-date edge.
- Conflict case: multiple rules appear to match.
- Missing-data case: required input is absent.

## Output Pattern

Harness decisions should output:

- decision: allow, deny, require_review, warn, transform, redact
- reason_code
- human_readable_reason
- required_evidence
- audit_tags
- next_action
