-- Strategy grants are signed with Ed25519 from 2026-12-21: the Base64 signature is 88 characters.
-- Older rows keep their hex HMAC-SHA256 signature (claim protocol uap.strategy-grant/1) and are shown as legacy.
ALTER TABLE strategy_versions ALTER COLUMN signature SET DATA TYPE VARCHAR(128);
