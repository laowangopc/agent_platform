CREATE TABLE history_retention_policies (
 tenant_id VARCHAR(180) PRIMARY KEY, revision BIGINT NOT NULL, payload TEXT NOT NULL,
 updated_at VARCHAR(40) NOT NULL, updated_by VARCHAR(180) NOT NULL
);
CREATE TABLE history_retention_batches (
 id VARCHAR(50) PRIMARY KEY, tenant_id VARCHAR(180) NOT NULL, status VARCHAR(30) NOT NULL,
 payload TEXT NOT NULL, created_at VARCHAR(40) NOT NULL
);
CREATE TABLE history_archives (
 tenant_id VARCHAR(180) NOT NULL, category VARCHAR(40) NOT NULL, resource_id VARCHAR(120) NOT NULL,
 source_created_at VARCHAR(40) NOT NULL, archived_at VARCHAR(40) NOT NULL,
 payload TEXT NOT NULL, sha256 VARCHAR(64) NOT NULL, byte_count BIGINT NOT NULL,
 PRIMARY KEY(tenant_id,category,resource_id)
);
CREATE INDEX idx_history_age ON history_archives(tenant_id,category,source_created_at,resource_id);
CREATE INDEX idx_history_batch ON history_retention_batches(tenant_id,created_at,id);
CREATE INDEX idx_runs_created_key ON agent_runs(tenant_id,created_at,id);
CREATE INDEX idx_packages_created_key ON domain_packages(tenant_id,created_at,package_id,version);
CREATE INDEX idx_objects_page ON business_objects(tenant_id,package_id,package_version,object_type,updated_at,object_id);
CREATE INDEX idx_audit_created_key ON audit_events(tenant_id,created_at,id);
