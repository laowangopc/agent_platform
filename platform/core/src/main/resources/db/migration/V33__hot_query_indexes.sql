-- Phase 3 performance audit (2026-12-21): hot agent_runs and collaboration lookups that had no usable index.
-- "My tasks" (BusinessApplicationService history) by submitter, newest first.
CREATE INDEX IF NOT EXISTS idx_runs_subject ON agent_runs(tenant_id,subject_id,created_at);
-- The execution scheduler's status='CREATED' sweep and the approval queue (tenant + WAITING_APPROVAL, newest first).
CREATE INDEX IF NOT EXISTS idx_runs_status ON agent_runs(status,tenant_id,created_at);
-- Runs that used a data snapshot (snapshot detail / retention).
CREATE INDEX IF NOT EXISTS idx_runs_snapshot ON agent_runs(tenant_id,snapshot_id,created_at,id);
-- Analytics latest-activity list and history retention (updated_at cutoff).
CREATE INDEX IF NOT EXISTS idx_runs_updated ON agent_runs(tenant_id,updated_at);
-- Collaboration task timeline and files, always read per task (and run).
CREATE INDEX IF NOT EXISTS idx_collaboration_events_task ON collaboration_events(task_id,run_id,created_at);
CREATE INDEX IF NOT EXISTS idx_collaboration_files_task ON collaboration_files(task_id,run_id,created_at);
