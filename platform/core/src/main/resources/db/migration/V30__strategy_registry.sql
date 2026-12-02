-- Ranking strategy registry (refactor phase 4, slice 3). A strategy version is registered from a
-- validated configuration, submitted, approved by a different reviewer and then signed by Core
-- (HMAC-SHA256, UAP_STRATEGY_SIGNING_KEY). Runs use the version named by the latest activation.

CREATE TABLE strategy_versions (
 tenant_id VARCHAR(180) NOT NULL,
 strategy_id VARCHAR(120) NOT NULL,
 strategy_version VARCHAR(40) NOT NULL,
 config_payload TEXT NOT NULL,               -- immutable once registered; a change is a new version
 config_digest VARCHAR(64) NOT NULL,         -- the Worker's canonical digest of config_payload
 source_payload TEXT NOT NULL,               -- {} or the published package it was imported from
 owner_subject VARCHAR(180) NOT NULL,
 effective_from VARCHAR(40) NOT NULL,        -- ISO-8601 instant, inclusive
 effective_to VARCHAR(40),                   -- ISO-8601 instant, exclusive; NULL = open-ended
 rollback_to VARCHAR(40),                    -- version of the same strategy to roll back to
 status VARCHAR(20) NOT NULL,                -- DRAFT | REVIEW | APPROVED | REJECTED | RETIRED
 review_payload TEXT NOT NULL,
 claim TEXT,                                 -- canonical signed statement, set on approval
 signature VARCHAR(64),                      -- hex HMAC-SHA256 over claim
 created_by VARCHAR(180) NOT NULL,
 revision BIGINT NOT NULL,
 created_at VARCHAR(40) NOT NULL,
 updated_at VARCHAR(40) NOT NULL,
 PRIMARY KEY(tenant_id,strategy_id,strategy_version)
);

-- Append-only: the latest row (highest seq) names the active version.
CREATE TABLE strategy_activations (
 id VARCHAR(60) PRIMARY KEY,
 tenant_id VARCHAR(180) NOT NULL,
 strategy_id VARCHAR(120) NOT NULL,
 seq BIGINT NOT NULL,
 strategy_version VARCHAR(40) NOT NULL,
 operation VARCHAR(20) NOT NULL,             -- ACTIVATE | ROLLBACK
 previous_version VARCHAR(40),
 actor_subject VARCHAR(180) NOT NULL,
 reason TEXT NOT NULL,
 created_at VARCHAR(40) NOT NULL
);
CREATE UNIQUE INDEX uq_strategy_activation_seq ON strategy_activations(tenant_id,strategy_id,seq);
