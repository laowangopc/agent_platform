CREATE TABLE IF NOT EXISTS runtime_safety (
 tenant_id VARCHAR(180) PRIMARY KEY, writes_frozen BOOLEAN NOT NULL,
 revision BIGINT NOT NULL, reason TEXT NOT NULL, updated_at VARCHAR(40) NOT NULL);
