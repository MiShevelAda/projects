#!/bin/sh
# Nightly Postgres dump. Runs inside the `backup` compose service (or by hand: make backup).
# Keeps the newest KEEP dumps (default 7) in BACKUP_DIR (default /data/backups).
#
# RESTORE (stops writes first, replaces the database):
#   docker compose -f infra/docker-compose.yml stop api worker retention
#   gunzip -c /path/to/sixthai-YYYYmmdd-HHMMSS.sql.gz | \
#     docker compose -f infra/docker-compose.yml exec -T postgres psql -U sixthai -d sixthai
#   docker compose -f infra/docker-compose.yml start api worker retention
# For a clean restore, drop and recreate the database first (see docs/RUNBOOK.md).
# Uploaded files and clips are NOT in this dump. Raw uploads are deleted after processing by design.
set -eu

BACKUP_DIR="${BACKUP_DIR:-/data/backups}"
KEEP="${KEEP:-7}"
stamp="$(date -u +%Y%m%d-%H%M%S)"
out="$BACKUP_DIR/sixthai-$stamp.sql.gz"
tmp="$out.partial"

mkdir -p "$BACKUP_DIR"
umask 077

if ! pg_dump --no-owner --clean --if-exists | gzip -9 > "$tmp"; then
  rm -f "$tmp"
  echo "backup: pg_dump failed" >&2
  exit 1
fi
mv "$tmp" "$out"
echo "backup: wrote $out"

# Keep the newest $KEEP, delete the rest.
i=0
for f in $(ls -1t "$BACKUP_DIR"/sixthai-*.sql.gz 2>/dev/null); do
  i=$((i + 1))
  if [ "$i" -gt "$KEEP" ]; then
    rm -f "$f"
    echo "backup: removed old $f"
  fi
done
