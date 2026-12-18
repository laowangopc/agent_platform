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
# BUSINESS_USER (业务用户) uses the business workbench only: submit a one-shot task (effect "submit", action
# business.submit) and follow it. Core and the Worker check these reads while they load the published application,
# capture its authorized objects into a snapshot and execute the task for that user. They are internal checks: Core's
# business-user surface guard (BusinessUserSurface) keeps the package, domain, data, run, capability, build and
# governance endpoints closed to accounts that hold only this role. Every manage stays closed here; the one write is an
# approved change request's own command (below).
# harness.read: the same user opens their own assistant sessions (智能助理, /api/business/agent-chat); Core keeps
# /api/harness closed to them and turns are submitted through business.submit, never harness.manage.
# analytics.read, analytics.query: read-only 自助查询 over snapshots, still filtered by data.read and field read roles;
# metric and card writes keep their manage actions. collaboration.read: read-only 项目协作, limited by Core to projects
# an ADMIN added the account to; collaboration.manage stays closed. ontology.read: Core checks it when a task or an
# approved change runs on an application that references an ontology bundle; the bundle's own readRoles must also list
# BUSINESS_USER (bank ontology 1.0.2, banking-standard-alignment 1.1.3). ontology.manage stays closed.
business_user_reads := {
  "business.read", "package.read", "domain.read", "data.read",
  "snapshot.read", "run.read", "execution.read", "capability.read", "harness.read",
  "analytics.read", "analytics.query", "collaboration.read", "ontology.read",
}
allow if {
  input.context.tenantId != ""
  input.context.subject != ""
  input.effect == "read"
  "BUSINESS_USER" in input.context.roles
  input.action in business_user_reads
}
# Read-only tool calls of a task Core already authorized for this user (Worker capability check: capabilityId, no action).
allow if {
  input.context.tenantId != ""
  input.context.subject != ""
  input.effect == "read"
  not input.action
  input.capabilityId != ""
  "BUSINESS_USER" in input.context.roles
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
# 变更与工单: a business user executes their own change request after a reviewer approved it. Core verified the
# persisted approved command and its dispatch binding for this exact tool call (changeRequestVerified); any other write,
# and every write without that proof, stays closed to BUSINESS_USER.
allow if {
  input.context.tenantId != ""
  input.context.subject != ""
  input.effect == "write"
  input.context.approvalState == "APPROVED"
  input.context.changeRequestVerified == true
  not input.action
  input.capabilityId != ""
  "BUSINESS_USER" in input.context.roles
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
