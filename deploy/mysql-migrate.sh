#!/bin/bash
# ONE-TIME: move the production database from SQLite to MySQL 8 on this server (run as root).
#   sudo bash deploy/mysql-migrate.sh
# The MySQL password is generated here and stored only in the app's .env and /srv/redeye/.my.cnf.
set -euo pipefail
APP=/srv/redeye/app
VENV=/srv/redeye/venv
BK=/srv/redeye/backups
DAY=$(date +%F)
manage() { (cd "$APP" && sudo -u redeye "$VENV/bin/python" manage.py "$@"); }

if grep -q '^DJANGO_DB_ENGINE=mysql' "$APP/.env"; then
  echo "This server already uses MySQL — nothing to do."; exit 1
fi

echo "== 1. swap file (2 GB safety cushion)"
if ! swapon --show | grep -q /swapfile; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
  echo 'vm.swappiness=10' > /etc/sysctl.d/90-redeye-swap.conf && sysctl -q -p /etc/sysctl.d/90-redeye-swap.conf
fi

echo "== 2. export everything from SQLite"
systemctl stop redeye
manage dumpdata --natural-foreign --natural-primary -e contenttypes -e auth.permission -e sessions \
  --indent 1 -o "$BK/sqlite-export-$DAY.json"
cp -a "$APP/db.sqlite3" "$BK/db-before-mysql-$DAY.sqlite3"

echo "== 3. install and tune MySQL 8"
export DEBIAN_FRONTEND=noninteractive
apt-get install -y mysql-server pkg-config default-libmysqlclient-dev build-essential python3-dev >/dev/null
install -m 644 "$APP/deploy/mysql-redeye.cnf" /etc/mysql/mysql.conf.d/zz-redeye.cnf
systemctl enable mysql >/dev/null 2>&1
systemctl restart mysql
# time zone tables: needed by Django (USE_TZ) for date filters in the admin
mysql_tzinfo_to_sql /usr/share/zoneinfo 2>/dev/null | mysql -u root mysql \
  || { echo "ERROR: could not load MySQL time zone tables"; exit 1; }
[ "$(mysql -u root -N -e "SELECT CONVERT_TZ('2026-01-01 00:00:00','UTC','Asia/Kolkata')")" = "2026-01-01 05:30:00" ] \
  || { echo "ERROR: MySQL time zones not working"; exit 1; }

echo "== 4. database + user"
PW=$(openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | cut -c1-40)
mysql -u root <<SQL
CREATE DATABASE IF NOT EXISTS redeye CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER IF NOT EXISTS 'redeye'@'localhost' IDENTIFIED BY '$PW';
ALTER USER 'redeye'@'localhost' IDENTIFIED BY '$PW';
GRANT ALL PRIVILEGES ON redeye.* TO 'redeye'@'localhost';
GRANT ALL PRIVILEGES ON test_redeye.* TO 'redeye'@'localhost';
FLUSH PRIVILEGES;
SQL
umask 077
printf '[client]\nuser=redeye\npassword=%s\n' "$PW" > /srv/redeye/.my.cnf
chown redeye:redeye /srv/redeye/.my.cnf
sed -i '/^DJANGO_DB_/d' "$APP/.env"
cat >> "$APP/.env" <<ENV
DJANGO_DB_ENGINE=mysql
DJANGO_DB_NAME=redeye
DJANGO_DB_USER=redeye
DJANGO_DB_PASSWORD=$PW
DJANGO_DB_HOST=localhost
DJANGO_DB_PORT=3306
ENV
chmod 600 "$APP/.env"
umask 022

echo "== 5. MySQL driver for Django"
"$VENV/bin/pip" install --quiet -r "$APP/requirements-production.txt"
chown -R redeye:redeye "$VENV"

echo "== 6. create tables and import the data"
manage migrate --noinput
manage loaddata "$BK/sqlite-export-$DAY.json"

echo "== 7. verify: MySQL data must equal the SQLite export"
manage dumpdata --natural-foreign --natural-primary -e contenttypes -e auth.permission -e sessions \
  --indent 1 -o "$BK/mysql-check-$DAY.json"
python3 - "$BK/sqlite-export-$DAY.json" "$BK/mysql-check-$DAY.json" <<'PY'
import json, sys
from collections import Counter
a = json.load(open(sys.argv[1], encoding="utf-8"))
b = json.load(open(sys.argv[2], encoding="utf-8"))
def key(o):  # users/groups are exported by natural key (no pk) — identify those by their fields
    ident = o["pk"] if "pk" in o else o["fields"]
    return (o["model"], json.dumps(ident, sort_keys=True))
A = {key(o): o for o in a}
B = {key(o): o for o in b}
diff = [k for k in set(A) | set(B) if A.get(k) != B.get(k)]
print("records per model:", dict(sorted(Counter(o["model"] for o in a).items())))
if diff:
    print("MISMATCH in", len(diff), "records, e.g.", sorted(diff)[:5]); sys.exit(1)
print("OK: all", len(A), "records identical in MySQL")
PY

echo "== 8. retire the SQLite file, update backups, start the site"
mv "$APP/db.sqlite3" "$BK/db-sqlite-retired-$DAY.sqlite3"
install -m 755 "$APP/deploy/backup-db.sh" /usr/local/bin/redeye-backup-db
chown -R redeye:redeye "$BK"
chmod 700 "$BK"
systemctl start redeye
echo "MYSQL MIGRATION DONE"
