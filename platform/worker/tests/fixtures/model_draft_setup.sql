-- TEST_ONLY synthetic schema for drafting an object model from PostgreSQL (phase 4 slice 4 item 4). No customer data.
-- Values containing LEAKCHECK must never appear in a draft: the draft returns structure and aggregate numbers only.
CREATE SCHEMA draft_demo;
CREATE TABLE draft_demo.branches (tenant_id text NOT NULL, branch_id text PRIMARY KEY, name text NOT NULL, opened_on date);
COMMENT ON TABLE draft_demo.branches IS '网点';
COMMENT ON COLUMN draft_demo.branches.name IS '网点名称';
CREATE TABLE draft_demo.customers (tenant_id text NOT NULL, customer_id text PRIMARY KEY, full_name text NOT NULL, risk_level smallint,
  home_branch text, vip boolean NOT NULL DEFAULT false, balance numeric(18,2), created_at timestamptz NOT NULL DEFAULT now(),
  tags text[], "Display Name" text, secret_note text);
COMMENT ON TABLE draft_demo.customers IS '客户';
COMMENT ON COLUMN draft_demo.customers.full_name IS '客户姓名';
CREATE TABLE draft_demo.audit_log (tenant_id text NOT NULL, happened_at timestamptz NOT NULL, message text);  -- no primary key
CREATE TABLE draft_demo.hidden_table (secret text);  -- the reader role is not granted this table
INSERT INTO draft_demo.branches VALUES ('tenant-a','b1','LEAKCHECK 东区支行','2020-01-01'),('tenant-a','b2','LEAKCHECK 西区支行',NULL),('tenant-b','b9','LEAKCHECK 北区支行','2021-05-05');
INSERT INTO draft_demo.customers (tenant_id, customer_id, full_name, risk_level, home_branch, balance, secret_note) VALUES
  ('tenant-a','c1','LEAKCHECK 张三',2,'b1',100.50,'LEAKCHECK-note-1'),
  ('tenant-a','c2','LEAKCHECK 李四',NULL,'b2',NULL,'LEAKCHECK-note-2'),
  ('tenant-a','c3','LEAKCHECK 王五',3,'gone',7.00,NULL),          -- orphan: branch "gone" does not exist
  ('tenant-a','c4','LEAKCHECK 钱七',3,'b9',8.00,NULL),            -- orphan for tenant-a: b9 belongs to tenant-b
  ('tenant-b','c9','LEAKCHECK 赵六',1,'b9',1.00,'LEAKCHECK-note-9');
INSERT INTO draft_demo.audit_log VALUES ('tenant-a', now(), 'LEAKCHECK message');
-- NOT VALID keeps the existing orphan row, as real systems with late-added or disabled constraints do.
ALTER TABLE draft_demo.customers ADD CONSTRAINT customers_home_branch_fk FOREIGN KEY (home_branch) REFERENCES draft_demo.branches(branch_id) NOT VALID;
CREATE ROLE draft_reader LOGIN PASSWORD 'draft-reader-test-only';
GRANT USAGE ON SCHEMA draft_demo TO draft_reader;
GRANT SELECT ON draft_demo.branches, draft_demo.audit_log TO draft_reader;
-- Column-level grant: secret_note is not readable, so it must not appear in the draft at all.
GRANT SELECT (tenant_id, customer_id, full_name, risk_level, home_branch, vip, balance, created_at, tags, "Display Name") ON draft_demo.customers TO draft_reader;
