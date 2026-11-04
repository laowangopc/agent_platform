CREATE TABLE IF NOT EXISTS harness_sessions (
 id VARCHAR(50) PRIMARY KEY, tenant_id VARCHAR(180) NOT NULL, subject_id VARCHAR(180) NOT NULL,
 package_id VARCHAR(120) NOT NULL, package_version VARCHAR(40) NOT NULL, package_digest VARCHAR(64) NOT NULL,
 agent_id VARCHAR(120) NOT NULL, snapshot_id VARCHAR(50) NOT NULL, title VARCHAR(300) NOT NULL,
 status VARCHAR(40) NOT NULL, revision BIGINT NOT NULL, policy_payload TEXT NOT NULL,
 active_run_id VARCHAR(50), created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL);
CREATE TABLE IF NOT EXISTS harness_turns (
 id VARCHAR(50) PRIMARY KEY, tenant_id VARCHAR(180) NOT NULL, session_id VARCHAR(50) NOT NULL,
 client_turn_id VARCHAR(120) NOT NULL, request_digest VARCHAR(64) NOT NULL, request_payload TEXT NOT NULL,
 status VARCHAR(40) NOT NULL, run_id VARCHAR(50), created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL,
 UNIQUE(tenant_id,session_id,client_turn_id));
CREATE TABLE IF NOT EXISTS harness_messages (
 id VARCHAR(50) PRIMARY KEY, tenant_id VARCHAR(180) NOT NULL, session_id VARCHAR(50) NOT NULL,
 turn_id VARCHAR(50) NOT NULL, role_name VARCHAR(30) NOT NULL, content TEXT NOT NULL,
 run_id VARCHAR(50), created_at VARCHAR(40) NOT NULL);
CREATE TABLE IF NOT EXISTS harness_memories (
 id VARCHAR(50) PRIMARY KEY, tenant_id VARCHAR(180) NOT NULL, subject_id VARCHAR(180) NOT NULL,
 package_id VARCHAR(120) NOT NULL, content TEXT NOT NULL, revision BIGINT NOT NULL,
 source_session_id VARCHAR(50) NOT NULL, expires_at VARCHAR(40), deleted BOOLEAN NOT NULL DEFAULT FALSE,
 created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL);
CREATE INDEX IF NOT EXISTS idx_harness_sessions_owner ON harness_sessions(tenant_id,subject_id,updated_at);
CREATE INDEX IF NOT EXISTS idx_harness_messages_session ON harness_messages(tenant_id,session_id,created_at);
CREATE INDEX IF NOT EXISTS idx_harness_memories_owner ON harness_memories(tenant_id,subject_id,package_id);
