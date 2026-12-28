#!/usr/bin/env bash
# Usage: PGDATABASE_URL=postgresql://user:pass@host/db deploy/backup.sh
set -euo pipefail
: "${PGDATABASE_URL:?set PGDATABASE_URL (without +asyncpg)}"
dir="${BACKUP_DIR:-/var/backups/avand}"
umask 077
mkdir -p "$dir"
file="$dir/avand-$(date -u +%Y%m%dT%H%M%SZ).dump"
pg_dump --format=custom --no-owner --file="$file.partial" "$PGDATABASE_URL"
pg_restore --list "$file.partial" >/dev/null
mv "$file.partial" "$file"
find "$dir" -name 'avand-*.dump' -mtime "+${BACKUP_KEEP_DAYS:-14}" -delete
echo "$file"
