-- Desired schedules are durable Core records. Temporal is the only timing engine.
CREATE TABLE IF NOT EXISTS business_schedules (
 id VARCHAR(50) NOT NULL, tenant_id VARCHAR(180) NOT NULL,
 owner_subject VARCHAR(180) NOT NULL, revision BIGINT NOT NULL,
 payload TEXT NOT NULL, enabled BOOLEAN NOT NULL DEFAULT FALSE,
 sync_state VARCHAR(30) NOT NULL, sync_payload TEXT NOT NULL,
 created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL,
 PRIMARY KEY(tenant_id,id));
CREATE TABLE IF NOT EXISTS business_schedule_versions (
 tenant_id VARCHAR(180) NOT NULL, schedule_id VARCHAR(50) NOT NULL,
 revision BIGINT NOT NULL, payload TEXT NOT NULL, digest VARCHAR(64) NOT NULL,
 changed_by VARCHAR(180) NOT NULL, created_at VARCHAR(40) NOT NULL,
 PRIMARY KEY(tenant_id,schedule_id,revision));
CREATE TABLE IF NOT EXISTS business_schedule_batches (
 id VARCHAR(50) NOT NULL, tenant_id VARCHAR(180) NOT NULL,
 schedule_id VARCHAR(50) NOT NULL, schedule_revision BIGINT NOT NULL,
 fire_digest VARCHAR(64) NOT NULL, run_id VARCHAR(50) NOT NULL,
 status VARCHAR(30) NOT NULL, error_code VARCHAR(100) NOT NULL,
 created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL,
 PRIMARY KEY(tenant_id,id), UNIQUE(tenant_id,schedule_id,fire_digest));
CREATE INDEX IF NOT EXISTS idx_schedule_owner ON business_schedules(tenant_id,owner_subject,updated_at);
CREATE INDEX IF NOT EXISTS idx_schedule_batches ON business_schedule_batches(tenant_id,schedule_id,created_at);
