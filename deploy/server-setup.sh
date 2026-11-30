#!/bin/bash
# Server setup / code update on Ubuntu 24.04 (run as root):
#   sudo bash server-setup.sh /tmp/redeye-app.tgz /tmp/redeye.env
# First run: installs everything and copies code + database + media from the bundle.
# Later runs (updates): replace the CODE only. The server's database, media/,
# private_media/ and .env are never overwritten (pass "-" as the env file to keep it).
set -euo pipefail
BUNDLE="$1"
ENVFILE="${2:--}"
APP=/srv/redeye/app
VENV=/srv/redeye/venv

export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y python3-venv python3-pip python3-dev build-essential pkg-config \
  default-libmysqlclient-dev mysql-client nginx sqlite3 certbot python3-certbot-nginx

id redeye >/dev/null 2>&1 || useradd --system --home-dir /srv/redeye --shell /usr/sbin/nologin redeye
mkdir -p "$APP" /srv/redeye/backups

FIRST=0
[ -f "$APP/manage.py" ] || FIRST=1
STAGE=$(mktemp -d)
tar -xzf "$BUNDLE" -C "$STAGE"
if [ "$FIRST" = 1 ]; then
  cp -a "$STAGE"/. "$APP"/
else
  (cd "$STAGE" && tar --exclude=./db.sqlite3 --exclude=./media --exclude=./private_media --exclude=./.env \
     -cf - . | tar -C "$APP" -xf -)
fi
rm -rf "$STAGE"
if [ "$ENVFILE" != "-" ]; then
  install -m 600 "$ENVFILE" "$APP/.env"
fi
mkdir -p "$APP/media" "$APP/private_media"

python3 -m venv "$VENV"
"$VENV/bin/pip" install --quiet --upgrade pip
if grep -q '^DJANGO_DB_ENGINE=mysql' "$APP/.env"; then
  "$VENV/bin/pip" install --quiet -r "$APP/requirements-production.txt"
else
  "$VENV/bin/pip" install --quiet -r "$APP/requirements.txt"
fi

chown -R redeye:redeye /srv/redeye
chmod 750 /srv/redeye "$APP"
chmod 700 "$APP/private_media" /srv/redeye/backups
chmod 600 "$APP/.env"
[ -f "$APP/db.sqlite3" ] && chmod 600 "$APP/db.sqlite3"
# nginx (www-data) only needs to read the collected static files
usermod -aG redeye www-data

cd "$APP"
sudo -u redeye "$VENV/bin/python" manage.py migrate --noinput
# no --clear: files already there stay (they are overwritten by newer copies, never deleted)
sudo -u redeye "$VENV/bin/python" manage.py collectstatic --noinput -v 0
chmod -R g+rX "$APP/staticfiles"
chmod g+x /srv/redeye "$APP"

install -m 644 deploy/redeye-gunicorn.service /etc/systemd/system/redeye.service
install -m 644 deploy/nginx-redeye-live.conf /etc/nginx/snippets/redeye-live.conf
if [ ! -f /etc/nginx/sites-available/redeye ] || ! grep -q "managed by Certbot" /etc/nginx/sites-available/redeye; then
  # keep certbot's HTTPS additions once they exist
  install -m 644 deploy/nginx-redeye.conf /etc/nginx/sites-available/redeye
fi
# the live-stream locations go into the existing (certbot) site once: one line added before "location /",
# nothing else in the file changes; the file is copied to .bak first
if ! grep -q "snippets/redeye-live.conf" /etc/nginx/sites-available/redeye; then
  cp -a /etc/nginx/sites-available/redeye "/srv/redeye/backups/nginx-redeye-$(date +%F-%H%M).bak"
  python3 - <<'PY'
import re
p = "/etc/nginx/sites-available/redeye"
s = open(p).read()
s = re.sub(r"(\n(\s*)location / \{)", r"\n\2include snippets/redeye-live.conf;\n\1", s, count=1)
open(p, "w").write(s)
PY
fi

# ---- live stream: the MediaMTX streaming server (free, open source), checked against its published checksum ----
MTX_VER=v1.21.4
MTX_SHA=be0c05d9c8af8338116977e7f1c3fcb409fbf882075e5ab075cf8baad76a59d2
if [ "$(cat /usr/local/lib/mediamtx.version 2>/dev/null)" != "$MTX_VER" ]; then
  T=$(mktemp -d)
  curl -fsSL -o "$T/mediamtx.tgz" \
    "https://github.com/bluenviron/mediamtx/releases/download/$MTX_VER/mediamtx_${MTX_VER}_linux_amd64.tar.gz"
  echo "$MTX_SHA  $T/mediamtx.tgz" | sha256sum -c -
  tar -xzf "$T/mediamtx.tgz" -C "$T" mediamtx
  install -m 755 "$T/mediamtx" /usr/local/bin/mediamtx
  mkdir -p /usr/local/lib && echo "$MTX_VER" > /usr/local/lib/mediamtx.version
  rm -rf "$T"
fi
envget() { grep -E "^$1=" "$APP/.env" | tail -1 | cut -d= -f2-; }
mkdir -p /etc/mediamtx
LIVE_YML=$(mktemp)
chown redeye "$LIVE_YML"
sudo -u redeye "$VENV/bin/python" manage.py live_config --site http://127.0.0.1:8000 \
  --origin "$(envget LIVE_ORIGIN || true)" --public-host "$(envget LIVE_PUBLIC_HOST || true)" \
  --hls 127.0.0.1:8888 --webrtc 127.0.0.1:8889 --out "$LIVE_YML"
install -m 640 -o root -g redeye "$LIVE_YML" /etc/mediamtx/redeye.yml
rm -f "$LIVE_YML"
install -m 644 deploy/redeye-live.service /etc/systemd/system/redeye-live.service
ln -sf /etc/nginx/sites-available/redeye /etc/nginx/sites-enabled/redeye
install -m 644 deploy/nginx-catchall.conf /etc/nginx/sites-available/redeye-catchall
ln -sf /etc/nginx/sites-available/redeye-catchall /etc/nginx/sites-enabled/redeye-catchall
rm -f /etc/nginx/sites-enabled/default

# nginx capacity: Ubuntu's default 768 connections per worker is far too low for
# 1000 simultaneous visitors behind CloudFront (load test: failures at 768, none at 4096)
grep -q "worker_connections 4096;" /etc/nginx/nginx.conf || \
  sed -i "s/^\s*worker_connections [0-9]*;/\tworker_connections 4096;\n\tmulti_accept on;/" /etc/nginx/nginx.conf
grep -q "^worker_rlimit_nofile" /etc/nginx/nginx.conf || \
  sed -i "s/^worker_processes auto;/worker_processes auto;\nworker_rlimit_nofile 16384;/" /etc/nginx/nginx.conf
mkdir -p /etc/systemd/system/nginx.service.d
printf "[Service]\nLimitNOFILE=65535\n" > /etc/systemd/system/nginx.service.d/limits.conf

install -m 755 deploy/backup-db.sh /usr/local/bin/redeye-backup-db
echo "30 2 * * * redeye /usr/local/bin/redeye-backup-db" > /etc/cron.d/redeye-backup
chmod 644 /etc/cron.d/redeye-backup
# ERP automatic alerts (missed night-shift checks, client messages, check-in / check-out): every 5 minutes.
# Each alert is sent once; the web requests also run them, this timer keeps them on time at quiet hours.
echo "*/5 * * * * redeye cd $APP && $VENV/bin/python manage.py erp_alerts >/dev/null 2>&1" > /etc/cron.d/redeye-erp-alerts
chmod 644 /etc/cron.d/redeye-erp-alerts

systemctl daemon-reload
systemctl enable redeye
systemctl restart redeye
systemctl enable redeye-live
systemctl restart redeye-live
nginx -t
systemctl enable nginx
systemctl restart nginx   # restart (not reload) so the new open-file limit applies
echo "SETUP DONE"
