#!/usr/bin/env bash
set -Eeuo pipefail
psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -v ON_ERROR_STOP=1 \
  --set=app_password="$UAP_DATABASE_PASSWORD" \
  --set=keycloak_password="$UAP_KEYCLOAK_DB_PASSWORD" \
  --set=knowledge_password="$UAP_KNOWLEDGE_DB_PASSWORD" \
  --set=temporal_password="$UAP_TEMPORAL_DB_PASSWORD" <<'SQL'
SELECT format('CREATE ROLE uap_app LOGIN PASSWORD %L', :'app_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'uap_app') \gexec
SELECT format('CREATE ROLE keycloak_app LOGIN PASSWORD %L', :'keycloak_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'keycloak_app') \gexec
SELECT format('CREATE ROLE temporal_app LOGIN PASSWORD %L', :'temporal_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'temporal_app') \gexec
SELECT format('CREATE ROLE knowledge_app LOGIN PASSWORD %L', :'knowledge_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'knowledge_app') \gexec
ALTER DATABASE uap OWNER TO uap_app;
CREATE DATABASE keycloak OWNER keycloak_app;
CREATE DATABASE temporal OWNER temporal_app;
CREATE DATABASE temporal_visibility OWNER temporal_app;
CREATE DATABASE uap_knowledge OWNER knowledge_app;
CREATE EXTENSION IF NOT EXISTS vector;
GRANT ALL ON SCHEMA public TO uap_app;
\connect uap_knowledge
CREATE EXTENSION IF NOT EXISTS vector;
GRANT ALL ON SCHEMA public TO knowledge_app;
SQL
