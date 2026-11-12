# Process Module

Use this module for approval, dispatch, state flow, handoff, exception, escalation, and operating procedures.

This module describes process semantics; it does not compile Markdown into BPMN. If requested, produce an actual `.bpmn` model and validate it using the target modeler/engine. Editable flowchart previews may use the available `drawio-flowchart` skill; a drawing does not certify BPMN execution.

## BPMN-style Fields

- Process name
- Trigger event
- Start condition
- Actor/role
- Activity
- Gateway condition
- System action
- Human decision
- Exception path
- Escalation path
- End state
- Audit/log requirement

## State Transition Table

Use this table when a process changes system state:

| Current state | Trigger | Guard condition | Actor/system | Next state | Audit evidence |
|---|---|---|---|---|---|

## QA Rules

- Every gateway must have explicit outcomes.
- Every process must have an end state.
- Manual approval must identify role and permission.
- Exceptions need an owner and next action.
- Status changes must map to system state fields when available.
