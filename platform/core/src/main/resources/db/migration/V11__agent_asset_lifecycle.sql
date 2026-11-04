CREATE TABLE IF NOT EXISTS agent_assets (
  tenant_id VARCHAR(180) NOT NULL,
  asset_id VARCHAR(120) NOT NULL,
  kind VARCHAR(20) NOT NULL,
  name VARCHAR(240) NOT NULL,
  owner_subject VARCHAR(180) NOT NULL,
  created_at VARCHAR(40) NOT NULL,
  PRIMARY KEY (tenant_id, asset_id)
);
CREATE TABLE IF NOT EXISTS agent_asset_versions (
  tenant_id VARCHAR(180) NOT NULL,
  asset_id VARCHAR(120) NOT NULL,
  asset_version VARCHAR(40) NOT NULL,
  status VARCHAR(30) NOT NULL,
  revision BIGINT NOT NULL,
  definition_payload TEXT NOT NULL,
  definition_digest VARCHAR(64) NOT NULL,
  source_payload TEXT NOT NULL,
  policy_payload TEXT NOT NULL,
  review_payload TEXT NOT NULL,
  created_by VARCHAR(180) NOT NULL,
  created_at VARCHAR(40) NOT NULL,
  updated_at VARCHAR(40) NOT NULL,
  PRIMARY KEY (tenant_id, asset_id, asset_version)
);
CREATE TABLE IF NOT EXISTS agent_asset_evaluations (
  evaluation_id VARCHAR(50) PRIMARY KEY,
  tenant_id VARCHAR(180) NOT NULL,
  asset_id VARCHAR(120) NOT NULL,
  asset_version VARCHAR(40) NOT NULL,
  definition_digest VARCHAR(64) NOT NULL,
  result_payload TEXT NOT NULL,
  passed BOOLEAN NOT NULL,
  evaluator_subject VARCHAR(180) NOT NULL,
  created_at VARCHAR(40) NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_agent_asset_evaluations ON agent_asset_evaluations(tenant_id,asset_id,asset_version,created_at);
