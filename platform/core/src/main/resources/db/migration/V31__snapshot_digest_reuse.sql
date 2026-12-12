-- Business task submission reuses the latest READY snapshot with the same content digest (PlatformService.reusableSnapshot).
CREATE INDEX IF NOT EXISTS idx_snapshot_digest_reuse
 ON data_snapshots(tenant_id,package_id,package_version,digest,status,created_at DESC,id DESC);
