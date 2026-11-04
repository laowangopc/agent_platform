package uap
import rego.v1
default allow := false
allow if {
  input.context.tenantId != ""
  input.context.subject != ""
  input.effect == "read"
  some role in input.context.roles
  role in {"ADMIN", "BUILDER", "OPERATOR", "REVIEWER"}
}
allow if {
  input.context.tenantId != ""
  input.context.subject != ""
  input.effect == "manage"
  some role in input.context.roles
  role in {"ADMIN", "BUILDER", "OPERATOR"}
}
allow if {
  input.context.tenantId != ""
  input.context.subject != ""
  input.effect == "manage"
  input.action == "approval.manage"
  "REVIEWER" in input.context.roles
}
allow if {
  input.context.tenantId != ""
  input.context.subject != ""
  input.effect == "write"
  input.context.approvalState == "APPROVED"
  "OPERATOR" in input.context.roles
}
allow if {
  input.context.tenantId != ""
  input.context.subject != ""
  input.effect == "write"
  input.context.approvalPolicy == "automatic"
  input.context.automaticGrantVerified == true
  some role in input.context.roles
  role in {"ADMIN", "OPERATOR"}
}
allow if {
  input.context.tenantId != ""
  input.context.subject != ""
  input.effect == "write"
  input.context.approvalState == "APPROVED"
  "ADMIN" in input.context.roles
}
# Administrator-owned baseline. Core/Worker must supply the authenticated context.
# Tenant scoping and per-capability grants remain mandatory in application code.
# Installation is configuration; actual policy enforcement needs integration tests.
