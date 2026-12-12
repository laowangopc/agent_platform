-- TEST_ONLY synthetic data for the WrenAI spike. No customer or bank data.
CREATE TABLE branches (tenant_id text NOT NULL, branch_id text NOT NULL, name text NOT NULL, region text NOT NULL, PRIMARY KEY (tenant_id, branch_id));
CREATE TABLE loans (tenant_id text NOT NULL, loan_id text PRIMARY KEY, branch_id text NOT NULL, quarter text NOT NULL, balance numeric(18,2) NOT NULL,
  internal_score integer NOT NULL DEFAULT 7);  -- a database column deliberately absent from the domain package / MDL
CREATE TABLE platform_secrets (name text, value text);  -- must never be reachable through the semantic layer
INSERT INTO branches VALUES ('tenant-a','b1','TEST_ONLY 东区支行','east'),('tenant-a','b2','TEST_ONLY 西区支行','west'),('tenant-b','b1','TEST_ONLY 北区支行','north');
INSERT INTO loans VALUES ('tenant-a','a-1','b1','2026Q3',100.00),('tenant-a','a-2','b1','2026Q3',250.50),('tenant-a','a-3','b2','2026Q3',80.00),
                         ('tenant-a','a-4','b2','2026Q2',40.00),('tenant-b','b-1','b1','2026Q3',9999.00);
INSERT INTO platform_secrets VALUES ('TEST_ONLY','not-a-real-secret');
-- The platform would connect with a read-only role; defence in depth beside the engine's own checks.
CREATE ROLE spike_reader LOGIN PASSWORD 'spike-reader-test-only';
GRANT SELECT ON branches, loans TO spike_reader;
