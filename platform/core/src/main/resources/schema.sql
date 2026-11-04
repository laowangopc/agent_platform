CREATE TABLE IF NOT EXISTS domain_packages (
 tenant_id VARCHAR(180) NOT NULL, package_id VARCHAR(120) NOT NULL, version VARCHAR(40) NOT NULL,
 name VARCHAR(300) NOT NULL, status VARCHAR(30) NOT NULL, payload TEXT NOT NULL, digest VARCHAR(64) NOT NULL,
 validation TEXT, created_at VARCHAR(40) NOT NULL, published_at VARCHAR(40),
 PRIMARY KEY(tenant_id,package_id,version));
CREATE TABLE IF NOT EXISTS business_objects (
 tenant_id VARCHAR(180) NOT NULL, package_id VARCHAR(120) NOT NULL, package_version VARCHAR(40) NOT NULL,
 object_type VARCHAR(120) NOT NULL, object_id VARCHAR(160) NOT NULL, payload TEXT NOT NULL,
 revision BIGINT NOT NULL, projection_status VARCHAR(30) NOT NULL, deleted BOOLEAN NOT NULL DEFAULT FALSE,
 updated_at VARCHAR(40) NOT NULL, PRIMARY KEY(tenant_id,package_id,package_version,object_type,object_id));
CREATE TABLE IF NOT EXISTS projection_outbox (
 id VARCHAR(50) PRIMARY KEY, tenant_id VARCHAR(180) NOT NULL, package_id VARCHAR(120) NOT NULL,
 package_version VARCHAR(40) NOT NULL, object_type VARCHAR(120) NOT NULL, object_id VARCHAR(160) NOT NULL,
 revision BIGINT NOT NULL, status VARCHAR(30) NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
 created_at VARCHAR(40) NOT NULL, last_error VARCHAR(120));
CREATE TABLE IF NOT EXISTS data_snapshots (
 id VARCHAR(50) PRIMARY KEY, tenant_id VARCHAR(180) NOT NULL, package_id VARCHAR(120) NOT NULL,
 package_version VARCHAR(40) NOT NULL, status VARCHAR(30) NOT NULL, payload TEXT NOT NULL,
 turtle TEXT NOT NULL, digest VARCHAR(64) NOT NULL, created_at VARCHAR(40) NOT NULL);
CREATE INDEX IF NOT EXISTS idx_snapshot_ready_lookup ON data_snapshots(tenant_id,package_id,package_version,status,created_at DESC,id DESC);
CREATE INDEX IF NOT EXISTS idx_snapshot_package_list ON data_snapshots(tenant_id,package_id,created_at DESC,id DESC);
CREATE TABLE IF NOT EXISTS agent_runs (
 id VARCHAR(50) PRIMARY KEY, tenant_id VARCHAR(180) NOT NULL, subject_id VARCHAR(180) NOT NULL,
 package_id VARCHAR(120) NOT NULL, package_version VARCHAR(40) NOT NULL, snapshot_id VARCHAR(50) NOT NULL,
 status VARCHAR(40) NOT NULL, revision BIGINT NOT NULL, request_payload TEXT NOT NULL,
 result_payload TEXT NOT NULL, artifact_id VARCHAR(50), created_at VARCHAR(40) NOT NULL,
 updated_at VARCHAR(40) NOT NULL, approval_subject VARCHAR(180));
CREATE TABLE IF NOT EXISTS report_artifacts (
 id VARCHAR(50) PRIMARY KEY, tenant_id VARCHAR(180) NOT NULL, run_id VARCHAR(50) NOT NULL,
 html TEXT NOT NULL, evidence TEXT NOT NULL, digest VARCHAR(64) NOT NULL, created_at VARCHAR(40) NOT NULL);
CREATE TABLE IF NOT EXISTS audit_events (
 id VARCHAR(50) PRIMARY KEY, tenant_id VARCHAR(180) NOT NULL, subject_id VARCHAR(180) NOT NULL,
 action_name VARCHAR(100) NOT NULL, resource_id VARCHAR(300) NOT NULL, details TEXT NOT NULL,
 created_at VARCHAR(40) NOT NULL);
CREATE INDEX IF NOT EXISTS idx_outbox_status ON projection_outbox(status,created_at);
CREATE INDEX IF NOT EXISTS idx_runs_tenant ON agent_runs(tenant_id,created_at);
CREATE INDEX IF NOT EXISTS idx_audit_tenant ON audit_events(tenant_id,created_at);
