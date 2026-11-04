CREATE TABLE IF NOT EXISTS execution_jobs (
 run_id VARCHAR(50) PRIMARY KEY, tenant_id VARCHAR(180) NOT NULL,
 state VARCHAR(30) NOT NULL, lease_owner VARCHAR(80), lease_until VARCHAR(40),
 attempts BIGINT NOT NULL DEFAULT 0, updated_at VARCHAR(40) NOT NULL);
CREATE INDEX IF NOT EXISTS idx_execution_job_state ON execution_jobs(state,updated_at);
