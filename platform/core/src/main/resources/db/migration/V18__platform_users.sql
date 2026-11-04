CREATE TABLE IF NOT EXISTS platform_users (
 tenant_id VARCHAR(180) NOT NULL,
 subject_id VARCHAR(180) NOT NULL,
 username VARCHAR(300) NOT NULL,
 display_name VARCHAR(300) NOT NULL,
 email VARCHAR(320) NOT NULL,
 roles TEXT NOT NULL,
 enabled BOOLEAN NOT NULL,
 source VARCHAR(40) NOT NULL,
 revision BIGINT NOT NULL,
 created_at VARCHAR(40) NOT NULL,
 updated_at VARCHAR(40) NOT NULL,
 PRIMARY KEY(tenant_id,subject_id)
);
CREATE INDEX IF NOT EXISTS idx_platform_users_tenant ON platform_users(tenant_id,updated_at);
CREATE TABLE IF NOT EXISTS platform_user_identities (
 tenant_id VARCHAR(180) NOT NULL,
 issuer VARCHAR(500) NOT NULL,
 external_subject VARCHAR(180) NOT NULL,
 subject_id VARCHAR(180) NOT NULL,
 created_at VARCHAR(40) NOT NULL,
 PRIMARY KEY(tenant_id,issuer,external_subject),
 FOREIGN KEY(tenant_id,subject_id) REFERENCES platform_users(tenant_id,subject_id)
);
CREATE INDEX IF NOT EXISTS idx_platform_user_identities_subject ON platform_user_identities(tenant_id,subject_id);
