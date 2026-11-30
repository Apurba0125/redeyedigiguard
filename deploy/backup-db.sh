#!/bin/sh
# Nightly database copy (run by /etc/cron.d/redeye-backup as user redeye). Keeps 14 days.
# MySQL in production (credentials in /srv/redeye/.my.cnf); falls back to SQLite if no MySQL is set up.
set -e
DEST=/srv/redeye/backups
mkdir -p "$DEST"
cd "$DEST"
DAY=$(date +%F)
if [ -f /srv/redeye/.my.cnf ]; then
  mysqldump --defaults-extra-file=/srv/redeye/.my.cnf --single-transaction --no-tablespaces \
    --default-character-set=utf8mb4 redeye | gzip > "$DEST/db-$DAY.sql.gz.tmp"
  mv "$DEST/db-$DAY.sql.gz.tmp" "$DEST/db-$DAY.sql.gz"
else
  sqlite3 /srv/redeye/app/db.sqlite3 ".backup '$DEST/db-$DAY.sqlite3'"
fi
find "$DEST" \( -name 'db-*.sql.gz' -o -name 'db-*.sqlite3' \) -mtime +14 -delete
