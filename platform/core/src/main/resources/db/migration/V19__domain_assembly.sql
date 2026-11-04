CREATE TABLE IF NOT EXISTS domain_assets (
 tenant_id VARCHAR(180) NOT NULL, asset_kind VARCHAR(30) NOT NULL, asset_id VARCHAR(120) NOT NULL,
 name VARCHAR(300) NOT NULL, owner_subject VARCHAR(180) NOT NULL, created_at VARCHAR(40) NOT NULL,
 PRIMARY KEY(tenant_id,asset_kind,asset_id));
CREATE TABLE IF NOT EXISTS domain_asset_versions (
 tenant_id VARCHAR(180) NOT NULL, asset_kind VARCHAR(30) NOT NULL, asset_id VARCHAR(120) NOT NULL,
 asset_version VARCHAR(40) NOT NULL, status VARCHAR(30) NOT NULL, revision BIGINT NOT NULL,
 definition_payload TEXT NOT NULL, definition_digest VARCHAR(64) NOT NULL, validation_payload TEXT NOT NULL,
 review_payload TEXT NOT NULL, created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL,
 PRIMARY KEY(tenant_id,asset_kind,asset_id,asset_version));
CREATE TABLE IF NOT EXISTS package_assemblies (
 tenant_id VARCHAR(180) NOT NULL, id VARCHAR(120) NOT NULL, name VARCHAR(300) NOT NULL,
 owner_subject VARCHAR(180) NOT NULL, status VARCHAR(30) NOT NULL, revision BIGINT NOT NULL,
 definition_payload TEXT NOT NULL, preview_payload TEXT NOT NULL, evaluation_payload TEXT NOT NULL,
 package_id VARCHAR(120) NOT NULL, package_version VARCHAR(40) NOT NULL, candidate_digest VARCHAR(64) NOT NULL,
 created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL, PRIMARY KEY(tenant_id,id));
CREATE TABLE IF NOT EXISTS connection_revisions (
 tenant_id VARCHAR(180) NOT NULL, connection_id VARCHAR(120) NOT NULL, revision BIGINT NOT NULL,
 owner_subject VARCHAR(180) NOT NULL, scope VARCHAR(30) NOT NULL, payload TEXT NOT NULL,
 encrypted_secrets TEXT NOT NULL, revoked BOOLEAN NOT NULL DEFAULT FALSE, created_at VARCHAR(40) NOT NULL,
 PRIMARY KEY(tenant_id,connection_id,revision));
CREATE TABLE IF NOT EXISTS assembly_source_packages (
 tenant_id VARCHAR(180) NOT NULL, assembly_id VARCHAR(120) NOT NULL, package_id VARCHAR(120) NOT NULL,
 package_version VARCHAR(40) NOT NULL, package_digest VARCHAR(64) NOT NULL, payload TEXT NOT NULL,
 created_at VARCHAR(40) NOT NULL, PRIMARY KEY(tenant_id,assembly_id));
INSERT INTO connection_revisions(tenant_id,connection_id,revision,owner_subject,scope,payload,encrypted_secrets,created_at)
 SELECT tenant_id,id,revision,owner_subject,scope,payload,encrypted_secrets,updated_at FROM data_connections WHERE deleted=FALSE;
