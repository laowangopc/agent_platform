-- Channel-neutral agent invocation (ADR 0003). Typed tables replace JSON rows in platform_assets
-- for the hot session/turn path; existing business-agent-session/turn rows are copied by V29.

CREATE TABLE agent_channels (
 tenant_id VARCHAR(180) NOT NULL,
 id VARCHAR(120) NOT NULL,
 name VARCHAR(200) NOT NULL,
 channel_type VARCHAR(30) NOT NULL,          -- workbench | application
 principal_subject VARCHAR(180),             -- OIDC subject of an application channel
 allowed_agents TEXT NOT NULL,               -- JSON array of agent keys; ["*"] = every agent the caller may use
 end_user_binding VARCHAR(60) NOT NULL,      -- none | bank-customer | other registered binding types
 status VARCHAR(20) NOT NULL,                -- ACTIVE | DISABLED
 revision BIGINT NOT NULL,
 created_at VARCHAR(40) NOT NULL,
 updated_at VARCHAR(40) NOT NULL,
 PRIMARY KEY(tenant_id,id)
);
CREATE UNIQUE INDEX uq_agent_channel_principal ON agent_channels(tenant_id,principal_subject);

CREATE TABLE agent_sessions (
 id VARCHAR(60) PRIMARY KEY,
 tenant_id VARCHAR(180) NOT NULL,
 channel_id VARCHAR(120) NOT NULL,
 caller_subject VARCHAR(180) NOT NULL,
 end_user_ref VARCHAR(200) NOT NULL,         -- '' when the channel has no end-user binding
 end_user_binding TEXT NOT NULL,             -- server-resolved binding (JSON), never client supplied
 environment_id VARCHAR(120) NOT NULL,
 client_session_id VARCHAR(120) NOT NULL,
 agent_key VARCHAR(200) NOT NULL,
 adapter VARCHAR(40) NOT NULL,
 package_id VARCHAR(120) NOT NULL,
 package_version VARCHAR(40) NOT NULL,
 agent_id VARCHAR(120) NOT NULL,
 source_id VARCHAR(120) NOT NULL,
 title VARCHAR(300) NOT NULL,
 descriptor TEXT NOT NULL,                   -- display fields of the catalog entry at creation (JSON)
 revision BIGINT NOT NULL,
 created_at VARCHAR(40) NOT NULL,
 updated_at VARCHAR(40) NOT NULL
);
CREATE UNIQUE INDEX uq_agent_session_client ON agent_sessions(tenant_id,channel_id,caller_subject,end_user_ref,environment_id,client_session_id);
CREATE INDEX idx_agent_session_list ON agent_sessions(tenant_id,channel_id,caller_subject,end_user_ref,environment_id,updated_at);

CREATE TABLE agent_turns (
 session_id VARCHAR(60) NOT NULL,
 client_turn_id VARCHAR(120) NOT NULL,
 tenant_id VARCHAR(180) NOT NULL,
 prompt TEXT NOT NULL,
 digest VARCHAR(64) NOT NULL,
 status VARCHAR(30) NOT NULL,                -- SUBMITTING | SUBMITTED | AWAITING_INPUT | REJECTED | SUBMISSION_UNKNOWN
 run_id VARCHAR(60) NOT NULL,
 error_code VARCHAR(80) NOT NULL,
 created_at VARCHAR(40) NOT NULL,
 updated_at VARCHAR(40) NOT NULL,
 PRIMARY KEY(session_id,client_turn_id)
);
CREATE INDEX idx_agent_turn_order ON agent_turns(session_id,created_at);
