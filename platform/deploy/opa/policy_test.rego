package uap_test

import data.uap
import rego.v1

ctx(roles) := {"tenantId": "t", "subject": "s", "roles": roles, "approvalState": "NOT_REQUIRED"}

req(roles, effect, action) := {"context": ctx(roles), "effect": effect, "action": action}

test_staff_roles_read_anything if {
	every role in ["ADMIN", "BUILDER", "OPERATOR", "REVIEWER"] {
		uap.allow with input as req([role], "read", "package.read")
	}
}

test_reader_has_no_access if {
	not uap.allow with input as req(["READER"], "read", "business.read")
	not uap.allow with input as req(["READER"], "submit", "business.submit")
}

test_business_user_reads_the_workbench_path if {
	every action in uap.business_user_reads {
		uap.allow with input as req(["BUSINESS_USER"], "read", action)
	}
}

test_business_user_cannot_read_building_or_governance_data if {
	every action in ["governance.read", "audit.read", "connection.read", "registry.read", "knowledge.read", "approval.read", "user.read"] {
		not uap.allow with input as req(["BUSINESS_USER"], "read", action)
	}
}

test_business_user_reads_are_exactly_the_task_path if {
	uap.business_user_reads == {"business.read", "package.read", "domain.read", "data.read", "snapshot.read", "run.read", "execution.read", "capability.read", "harness.read", "analytics.read", "analytics.query", "collaboration.read", "ontology.read"}
}

test_business_user_reads_but_never_manages_assistant_sessions if {
	uap.allow with input as req(["BUSINESS_USER"], "read", "harness.read")
	not uap.allow with input as req(["BUSINESS_USER"], "manage", "harness.manage")
	not uap.allow with input as req(["READER"], "read", "harness.read")
}

test_business_user_reads_but_never_manages_analytics_or_projects if {
	every action in ["analytics.read", "analytics.query", "collaboration.read"] {
		uap.allow with input as req(["BUSINESS_USER"], "read", action)
		not uap.allow with input as req(["READER"], "read", action)
	}
	every action in ["analytics.manage", "analytics.card.manage", "collaboration.manage", "package.manage"] {
		not uap.allow with input as req(["BUSINESS_USER"], "manage", action)
	}
}

test_business_user_reads_but_never_manages_ontologies if {
	uap.allow with input as req(["BUSINESS_USER"], "read", "ontology.read")
	not uap.allow with input as req(["READER"], "read", "ontology.read")
	not uap.allow with input as req(["BUSINESS_USER"], "manage", "ontology.manage")
}

test_business_user_runs_read_only_tools if {
	uap.allow with input as {"context": ctx(["BUSINESS_USER"]), "capabilityId": "decision.results", "effect": "read", "arguments": {}}
	not uap.allow with input as {"context": ctx(["BUSINESS_USER"]), "capabilityId": "erp.update", "effect": "write", "arguments": {}}
	not uap.allow with input as {"context": object.union(ctx(["BUSINESS_USER"]), {"approvalState": "APPROVED"}), "capabilityId": "erp.update", "effect": "write", "arguments": {}}
	not uap.allow with input as {"context": ctx(["BUSINESS_USER"]), "capabilityId": "", "effect": "read", "arguments": {}}
	not uap.allow with input as {"context": ctx(["READER"]), "capabilityId": "decision.results", "effect": "read", "arguments": {}}
	not uap.allow with input as {"context": ctx(["BUSINESS_USER"]), "capabilityId": "decision.results", "action": "governance.read", "effect": "read", "arguments": {}}
}

test_business_user_writes_only_a_verified_approved_change if {
	approved := object.union(ctx(["BUSINESS_USER"]), {"approvalState": "APPROVED", "changeRequestVerified": true})
	uap.allow with input as {"context": approved, "capabilityId": "erp.update", "effect": "write", "arguments": {}}
	not uap.allow with input as {"context": object.union(approved, {"changeRequestVerified": false}), "capabilityId": "erp.update", "effect": "write", "arguments": {}}
	not uap.allow with input as {"context": object.union(ctx(["BUSINESS_USER"]), {"changeRequestVerified": true}), "capabilityId": "erp.update", "effect": "write", "arguments": {}}
	not uap.allow with input as {"context": object.union(approved, {"roles": ["READER"]}), "capabilityId": "erp.update", "effect": "write", "arguments": {}}
	not uap.allow with input as {"context": approved, "effect": "manage", "action": "run.manage"}
	not uap.allow with input as {"context": approved, "effect": "manage", "action": "approval.manage"}
	not uap.allow with input as {"context": approved, "effect": "write", "action": "capability.write"}
}

test_business_user_submits_only_business_tasks if {
	uap.allow with input as req(["BUSINESS_USER"], "submit", "business.submit")
	not uap.allow with input as req(["BUSINESS_USER"], "submit", "run.manage")
	not uap.allow with input as req(["BUSINESS_USER"], "manage", "run.manage")
	not uap.allow with input as req(["BUSINESS_USER"], "manage", "business.submit")
	not uap.allow with input as req(["BUSINESS_USER"], "write", "capability.write")
}

test_submit_effect_for_existing_task_roles if {
	every role in ["ADMIN", "BUILDER", "OPERATOR"] {
		uap.allow with input as req([role], "submit", "business.submit")
	}
	not uap.allow with input as req(["REVIEWER"], "submit", "business.submit")
}

test_missing_identity_is_denied if {
	not uap.allow with input as {"context": {"tenantId": "", "subject": "s", "roles": ["BUSINESS_USER"]}, "effect": "read", "action": "business.read"}
	not uap.allow with input as {"context": {"tenantId": "t", "subject": "", "roles": ["ADMIN"]}, "effect": "read", "action": "package.read"}
}
