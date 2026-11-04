CREATE TABLE IF NOT EXISTS change_templates (
 tenant_id VARCHAR(180) NOT NULL, template_id VARCHAR(120) NOT NULL, template_version VARCHAR(40) NOT NULL,
 status VARCHAR(40) NOT NULL, revision BIGINT NOT NULL, payload TEXT NOT NULL, digest VARCHAR(64) NOT NULL,
 created_by VARCHAR(180) NOT NULL, created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL,
 PRIMARY KEY(tenant_id,template_id,template_version));
CREATE TABLE IF NOT EXISTS change_evidence (
 tenant_id VARCHAR(180) NOT NULL, id VARCHAR(120) NOT NULL, package_id VARCHAR(120) NOT NULL,
 package_version VARCHAR(40) NOT NULL, snapshot_id VARCHAR(120) NOT NULL, source_mode VARCHAR(40) NOT NULL,
 payload TEXT NOT NULL, verified_by VARCHAR(180) NOT NULL, expires_at VARCHAR(40) NOT NULL,
 revoked BOOLEAN NOT NULL DEFAULT FALSE, created_at VARCHAR(40) NOT NULL,
 PRIMARY KEY(tenant_id,id));
CREATE TABLE IF NOT EXISTS change_requests (
 tenant_id VARCHAR(180) NOT NULL, id VARCHAR(120) NOT NULL, owner_subject VARCHAR(180) NOT NULL,
 template_id VARCHAR(120) NOT NULL, template_version VARCHAR(40) NOT NULL, template_digest VARCHAR(64) NOT NULL,
 package_id VARCHAR(120) NOT NULL, package_version VARCHAR(40) NOT NULL, snapshot_id VARCHAR(120) NOT NULL,
 source_mode VARCHAR(40) NOT NULL, status VARCHAR(40) NOT NULL, revision BIGINT NOT NULL, payload TEXT NOT NULL,
 submitted_digest VARCHAR(64) NOT NULL, approval_digest VARCHAR(64) NOT NULL, execution_payload TEXT NOT NULL,
 run_id VARCHAR(120) NOT NULL, receipt_payload TEXT NOT NULL, created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL,
 PRIMARY KEY(tenant_id,id));
CREATE TABLE IF NOT EXISTS change_reviews (
 tenant_id VARCHAR(180) NOT NULL, request_id VARCHAR(120) NOT NULL, stage_id VARCHAR(120) NOT NULL,
 reviewer_subject VARCHAR(180) NOT NULL, payload TEXT NOT NULL, created_at VARCHAR(40) NOT NULL,
 PRIMARY KEY(tenant_id,request_id,stage_id));
CREATE TABLE IF NOT EXISTS change_events (
 id VARCHAR(120) PRIMARY KEY, tenant_id VARCHAR(180) NOT NULL, request_id VARCHAR(120) NOT NULL,
 event_type VARCHAR(80) NOT NULL, payload TEXT NOT NULL, created_at VARCHAR(40) NOT NULL);
CREATE INDEX IF NOT EXISTS idx_change_requests_owner ON change_requests(tenant_id,owner_subject,updated_at);
CREATE INDEX IF NOT EXISTS idx_change_events_request ON change_events(tenant_id,request_id,created_at);
