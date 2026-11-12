CREATE TABLE collaboration_members (
 tenant_id VARCHAR(180) NOT NULL, project_id VARCHAR(120) NOT NULL,
 subject_id VARCHAR(180) NOT NULL, role_name VARCHAR(30) NOT NULL,
 PRIMARY KEY(tenant_id,project_id,subject_id)
);
CREATE TABLE collaboration_tasks (
 id VARCHAR(50) PRIMARY KEY, tenant_id VARCHAR(180) NOT NULL, project_id VARCHAR(120) NOT NULL,
 owner_subject VARCHAR(180) NOT NULL, task_type VARCHAR(40) NOT NULL, title VARCHAR(300) NOT NULL,
 status VARCHAR(40) NOT NULL, revision BIGINT NOT NULL, attempt_no INTEGER NOT NULL,
 input_payload TEXT NOT NULL, input_digest VARCHAR(64) NOT NULL, dependencies TEXT NOT NULL,
 event_id VARCHAR(50) NOT NULL, ticket_id VARCHAR(100), assignment_id VARCHAR(100),
 activation_id VARCHAR(100), run_id VARCHAR(50), session_id VARCHAR(180),
 result_payload TEXT NOT NULL, created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL
);
CREATE INDEX idx_collaboration_ready ON collaboration_tasks(status,updated_at);
CREATE INDEX idx_collaboration_project ON collaboration_tasks(tenant_id,project_id,created_at);
CREATE TABLE collaboration_events (
 id VARCHAR(120) PRIMARY KEY, task_id VARCHAR(50) NOT NULL, run_id VARCHAR(50) NOT NULL,
 payload TEXT NOT NULL, created_at VARCHAR(40) NOT NULL
);
CREATE TABLE collaboration_files (
 id VARCHAR(50) PRIMARY KEY, tenant_id VARCHAR(180) NOT NULL, task_id VARCHAR(50) NOT NULL,
 run_id VARCHAR(50) NOT NULL, name VARCHAR(300) NOT NULL, content TEXT NOT NULL,
 digest VARCHAR(64) NOT NULL, byte_count BIGINT NOT NULL, created_at VARCHAR(40) NOT NULL
);
