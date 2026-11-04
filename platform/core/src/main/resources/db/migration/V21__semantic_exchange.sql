CREATE TABLE IF NOT EXISTS semantic_imports (
 id VARCHAR(50) PRIMARY KEY, tenant_id VARCHAR(180) NOT NULL, subject_id VARCHAR(180) NOT NULL,
 package_id VARCHAR(120) NOT NULL, package_version VARCHAR(40) NOT NULL, package_digest VARCHAR(64) NOT NULL,
 status VARCHAR(30) NOT NULL, source_payload TEXT NOT NULL, preview_payload TEXT NOT NULL,
 preview_digest VARCHAR(64) NOT NULL, result_payload TEXT NOT NULL,
 created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL);
CREATE INDEX IF NOT EXISTS idx_semantic_import_owner ON semantic_imports(tenant_id,subject_id,created_at);
