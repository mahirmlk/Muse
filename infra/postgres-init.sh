#!/bin/sh
# Bootstrap the non-owner runtime role during first DB init.
# Runs only on an empty data volume (docker-entrypoint-initdb.d).
set -eu

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
  DO \$\$
  BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '${DB_RUNTIME_USER}') THEN
      CREATE ROLE ${DB_RUNTIME_USER} LOGIN PASSWORD '${DB_RUNTIME_PASSWORD}';
    END IF;
  END
  \$\$;
  GRANT CONNECT ON DATABASE ${POSTGRES_DB} TO ${DB_RUNTIME_USER};
  GRANT USAGE ON SCHEMA public TO ${DB_RUNTIME_USER};
  GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO ${DB_RUNTIME_USER};
  ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO ${DB_RUNTIME_USER};
EOSQL
