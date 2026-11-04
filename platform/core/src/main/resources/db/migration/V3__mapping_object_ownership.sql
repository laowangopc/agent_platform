CREATE TABLE IF NOT EXISTS mapping_object_ownership (
 tenant_id VARCHAR(180) NOT NULL, package_id VARCHAR(120) NOT NULL, package_version VARCHAR(40) NOT NULL,
 object_type VARCHAR(120) NOT NULL, object_id VARCHAR(120) NOT NULL, mapping_id VARCHAR(120) NOT NULL,
 connection_id VARCHAR(120) NOT NULL, connection_revision BIGINT NOT NULL, sync_id VARCHAR(50) NOT NULL,
 source_digest VARCHAR(64) NOT NULL, object_revision BIGINT NOT NULL,
 PRIMARY KEY(tenant_id,package_id,package_version,object_type,object_id)
);
CREATE INDEX IF NOT EXISTS idx_mapping_ownership ON mapping_object_ownership(tenant_id,package_id,package_version,mapping_id);
