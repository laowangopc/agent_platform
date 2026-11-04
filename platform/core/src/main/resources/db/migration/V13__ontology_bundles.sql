CREATE TABLE IF NOT EXISTS ontology_bundles (
 tenant_id VARCHAR(180) NOT NULL, bundle_id VARCHAR(120) NOT NULL, name VARCHAR(240) NOT NULL,
 owner_subject VARCHAR(180) NOT NULL, created_at VARCHAR(40) NOT NULL,
 PRIMARY KEY (tenant_id,bundle_id)
);
CREATE TABLE IF NOT EXISTS ontology_bundle_versions (
 tenant_id VARCHAR(180) NOT NULL, bundle_id VARCHAR(120) NOT NULL, bundle_version VARCHAR(40) NOT NULL,
 status VARCHAR(30) NOT NULL, revision BIGINT NOT NULL, definition_payload TEXT NOT NULL,
 definition_digest VARCHAR(64) NOT NULL, validation_payload TEXT NOT NULL, compiled_payload TEXT NOT NULL,
 review_payload TEXT NOT NULL, created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL,
 PRIMARY KEY (tenant_id,bundle_id,bundle_version)
);
