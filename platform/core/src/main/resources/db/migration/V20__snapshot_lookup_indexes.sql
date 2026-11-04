-- Read snapshot identifiers from covering indexes before hydrating an authorized result.
-- H2 and PostgreSQL otherwise scan large RDF payload rows for each directory entry.
CREATE INDEX IF NOT EXISTS idx_snapshot_ready_lookup
 ON data_snapshots(tenant_id,package_id,package_version,status,created_at DESC,id DESC);
CREATE INDEX IF NOT EXISTS idx_snapshot_package_list
 ON data_snapshots(tenant_id,package_id,created_at DESC,id DESC);
