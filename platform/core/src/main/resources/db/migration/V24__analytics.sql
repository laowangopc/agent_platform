-- Governed analytics definitions never contain raw SQL or cached query results.
CREATE TABLE IF NOT EXISTS analytics_metrics (
 tenant_id VARCHAR(180) NOT NULL, metric_id VARCHAR(120) NOT NULL,
 metric_version VARCHAR(40) NOT NULL, package_id VARCHAR(120) NOT NULL,
 package_version VARCHAR(40) NOT NULL, owner_subject VARCHAR(180) NOT NULL,
 status VARCHAR(30) NOT NULL, payload TEXT NOT NULL, digest VARCHAR(64) NOT NULL,
 revision BIGINT NOT NULL, created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL,
 PRIMARY KEY(tenant_id,metric_id,metric_version));
CREATE INDEX IF NOT EXISTS idx_analytics_metrics_package ON analytics_metrics(tenant_id,package_id,package_version,status);
CREATE TABLE IF NOT EXISTS analytics_cards (
 tenant_id VARCHAR(180) NOT NULL, id VARCHAR(120) NOT NULL,
 owner_subject VARCHAR(180) NOT NULL, visibility VARCHAR(20) NOT NULL,
 payload TEXT NOT NULL, digest VARCHAR(64) NOT NULL, revision BIGINT NOT NULL,
 created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL,
 PRIMARY KEY(tenant_id,id));
CREATE INDEX IF NOT EXISTS idx_analytics_cards_owner ON analytics_cards(tenant_id,owner_subject,updated_at);
