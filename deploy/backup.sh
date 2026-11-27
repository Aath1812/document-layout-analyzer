#!/usr/bin/env bash
# PostgreSQL logical backup (compressed), 14-day retention. Object storage (originals, masks, redacted PDFs)
# lives in the `s3data` volume; snapshot the server or replicate the bucket for full disaster recovery.
#   bash deploy/backup.sh                      # from the release directory
#   gunzip -c dla-<ts>.sql.gz | docker compose exec -T postgres psql -U dla dla   # restore
set -euo pipefail
cd "$(dirname "$0")/.."
DEST="${BACKUP_DIR:-/var/backups/dla}"
mkdir -p "$DEST"
TS=$(date -u +%Y%m%dT%H%M%SZ)
set -a; . ./.env; set +a
docker compose exec -T postgres pg_dump -U "${POSTGRES_USER:-dla}" -d "${POSTGRES_DB:-dla}" --no-owner \
  | gzip -9 > "$DEST/dla-$TS.sql.gz"
find "$DEST" -name 'dla-*.sql.gz' -mtime +14 -delete
echo "$(date -u) backup ok: $DEST/dla-$TS.sql.gz ($(du -h "$DEST/dla-$TS.sql.gz" | cut -f1))"
