#!/usr/bin/env bash
# Restore into an EMPTY database. Usage: PGDATABASE_URL=... deploy/restore.sh backup.dump
set -euo pipefail
: "${PGDATABASE_URL:?set PGDATABASE_URL (without +asyncpg)}"
file="${1:?usage: restore.sh backup.dump}"
tables=$(psql "$PGDATABASE_URL" -Atc "select count(*) from pg_tables where schemaname='public'")
if [ "$tables" != "0" ]; then
  echo "Refusing to restore: the target database is not empty." >&2
  exit 1
fi
pg_restore --no-owner --exit-on-error --single-transaction --dbname="$PGDATABASE_URL" "$file"
echo "Restore finished."
