-- The first business submission and its task commit together; retries retain that task's immutable snapshot.
CREATE TABLE IF NOT EXISTS business_action_commands (
 tenant_id VARCHAR(180) NOT NULL, key_digest VARCHAR(64) NOT NULL,
 subject_id VARCHAR(180) NOT NULL, package_id VARCHAR(120) NOT NULL,
 package_version VARCHAR(40) NOT NULL, action_id VARCHAR(120) NOT NULL,
 intent_digest VARCHAR(64) NOT NULL, run_id VARCHAR(50) NOT NULL,
 created_at VARCHAR(40) NOT NULL,
 PRIMARY KEY(tenant_id,key_digest));
CREATE INDEX IF NOT EXISTS idx_business_command_run ON business_action_commands(tenant_id,run_id);
