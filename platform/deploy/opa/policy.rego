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
# BUSINESS_USER (业务用户) uses the business workbench only: read the actions on that path and submit a one-shot
# task (effect "submit", action business.submit). Building, governance, packages and every manage/write stay closed.
business_user_reads := {"business.read", "snapshot.read", "run.read"}
allow if {
  input.context.tenantId != ""
  input.context.subject != ""
  input.effect == "read"
  "BUSINESS_USER" in input.context.roles
  input.action in business_user_reads
}
allow if {
  input.context.tenantId != ""
  input.context.subject != ""
  input.effect == "submit"
  input.action == "business.submit"
  some role in input.context.roles
  role in {"ADMIN", "BUILDER", "OPERATOR", "BUSINESS_USER"}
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
