#!/usr/bin/env bash
# Creates the platform's roles and databases. Safe to run again: every statement checks before it creates.
# Role passwords are read from Docker secret files (/run/secrets/<NAME>); the environment is only a local fallback.
set -Eeuo pipefail
secret() { if [ -r "/run/secrets/$1" ]; then cat "/run/secrets/$1"; else printf '%s' "${!1:-}"; fi; }
# Also run on every `up` by the one-shot db-bootstrap service, over TCP as the administrator, so an existing
# installation gains roles and databases added by later releases (initdb hooks run only on an empty data directory).
if [ -n "${PGHOST:-}" ]; then export PGPASSWORD="$(secret UAP_POSTGRES_ADMIN_PASSWORD)"; fi
psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -v ON_ERROR_STOP=1 \
  --set=app_password="$(secret UAP_DATABASE_PASSWORD)" \
  --set=keycloak_password="$(secret UAP_KEYCLOAK_DB_PASSWORD)" \
  --set=knowledge_password="$(secret UAP_KNOWLEDGE_DB_PASSWORD)" \
  --set=temporal_password="$(secret UAP_TEMPORAL_DB_PASSWORD)" \
  --set=worker_password="$(secret UAP_WORKER_DB_PASSWORD)" <<'SQL'
SELECT format('CREATE ROLE uap_app LOGIN PASSWORD %L', :'app_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'uap_app') \gexec
SELECT format('CREATE ROLE keycloak_app LOGIN PASSWORD %L', :'keycloak_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'keycloak_app') \gexec
SELECT format('CREATE ROLE temporal_app LOGIN PASSWORD %L', :'temporal_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'temporal_app') \gexec
SELECT format('CREATE ROLE knowledge_app LOGIN PASSWORD %L', :'knowledge_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'knowledge_app') \gexec
SELECT format('CREATE ROLE worker_app LOGIN PASSWORD %L', :'worker_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'worker_app') \gexec
ALTER DATABASE uap OWNER TO uap_app;
SELECT 'CREATE DATABASE keycloak OWNER keycloak_app' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'keycloak') \gexec
SELECT 'CREATE DATABASE temporal OWNER temporal_app' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'temporal') \gexec
SELECT 'CREATE DATABASE temporal_visibility OWNER temporal_app' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'temporal_visibility') \gexec
SELECT 'CREATE DATABASE uap_knowledge OWNER knowledge_app' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'uap_knowledge') \gexec
SELECT 'CREATE DATABASE uap_worker OWNER worker_app' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'uap_worker') \gexec
CREATE EXTENSION IF NOT EXISTS vector;
GRANT ALL ON SCHEMA public TO uap_app;
\connect uap_knowledge
CREATE EXTENSION IF NOT EXISTS vector;
GRANT ALL ON SCHEMA public TO knowledge_app;
SQL
