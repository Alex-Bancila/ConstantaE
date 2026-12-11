#!/bin/sh
# Dumps the database once a day into /backups (deploy/backups on the server) and deletes
# dumps older than BACKUP_KEEP_DAYS. Restore one with the steps in docs/deploy.md.
set -u
# The dumps hold everything in the database, so only their owner may read them.
umask 077
chmod 700 /backups

keep="${BACKUP_KEEP_DAYS:-7}"

while true; do
  file="/backups/constantae-$(date -u +%Y-%m-%dT%H%M%SZ).dump"
  # Custom format is compressed and lets pg_restore pick tables. Write to a temporary
  # name first, so a failed dump never looks like a good one.
  if pg_dump --format=custom --no-owner --file="$file.partial"; then
    mv "$file.partial" "$file"
    echo "backup: wrote $file ($(du -h "$file" | cut -f1))"
  else
    rm -f "$file.partial"
    echo "backup: pg_dump failed, keeping the older dumps" >&2
  fi
  find /backups -name 'constantae-*.dump' -mtime "+$keep" -delete
  sleep 86400
done
