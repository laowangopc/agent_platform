ALTER TABLE harness_sessions ADD COLUMN IF NOT EXISTS environment_id VARCHAR(120) NOT NULL DEFAULT 'local';
ALTER TABLE harness_sessions ADD COLUMN IF NOT EXISTS app_id VARCHAR(120) NOT NULL DEFAULT '';
ALTER TABLE harness_sessions ADD COLUMN IF NOT EXISTS deployment_revision BIGINT NOT NULL DEFAULT 0;
ALTER TABLE harness_sessions ADD COLUMN IF NOT EXISTS environment_binding TEXT NOT NULL DEFAULT '{}';
CREATE INDEX IF NOT EXISTS idx_harness_sessions_environment ON harness_sessions(tenant_id,environment_id,subject_id,updated_at);
