-- Additive lookup index only; does not alter or delete retained audit history.
CREATE INDEX IF NOT EXISTS idx_audit_resource_history
 ON audit_events(tenant_id,resource_id,created_at,id);
