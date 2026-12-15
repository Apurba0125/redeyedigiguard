#!/bin/bash
# Server setup / code update on Ubuntu 24.04 (run as root):
#   sudo bash server-setup.sh /tmp/redeye-app.tgz /tmp/redeye.env
# First run: installs everything and copies code + database + media from the bundle.
# Later runs (updates): replace the CODE only. The server's database, media/,
# private_media/ and .env are never overwritten (pass "-" as the env file to keep it).
# An update keeps the site answering: the running app can read its files at every moment, the new code is
# loaded without closing port 8000, and nothing is restarted unless its own settings or program changed.
# Use the script that comes IN the bundle, not the older copy on the server.
set -euo pipefail
BUNDLE="$1"
ENVFILE="${2:--}"
APP=/srv/redeye/app
VENV=/srv/redeye/venv

# Only what is missing: installing a package again can upgrade it and restart nginx or MySQL in the middle of an
# update. Security updates come from Ubuntu's own unattended-upgrades.
MISSING=()
for pkg in python3-venv python3-pip python3-dev build-essential pkg-config default-libmysqlclient-dev \
           mysql-client nginx sqlite3 certbot python3-certbot-nginx rsync curl; do
  dpkg-query -W -f '${Status}' "$pkg" 2>/dev/null | grep -q "install ok installed" || MISSING+=("$pkg")
done
if [ "${#MISSING[@]}" -gt 0 ]; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -y
  apt-get install -y "${MISSING[@]}"
fi

# put MODE SOURCE TARGET [install options]: copies only when the content differs, so the date of the target says
# when it last really changed
put() {
  local mode="$1" src="$2" dst="$3"; shift 3
  cmp -s "$src" "$dst" || install -m "$mode" "$@" "$src" "$dst"
}
# needs_restart SERVICE FILE...: true when the service is not running, or one of the files changed after it started
needs_restart() {
  local svc="$1" started f; shift
  systemctl is-active --quiet "$svc" || return 0
  started=$(date -d "$(systemctl show -p ActiveEnterTimestamp --value "$svc")" +%s)
  for f in "$@"; do
    [ "$(stat -c %Y "$f")" -le "$started" ] || return 0
  done
  return 1
}

id redeye >/dev/null 2>&1 || useradd --system --home-dir /srv/redeye --shell /usr/sbin/nologin redeye
mkdir -p "$APP" /srv/redeye/backups

FIRST=0
[ -f "$APP/manage.py" ] || FIRST=1
STAGE=$(mktemp -d)
tar -xzf "$BUNDLE" -C "$STAGE"
# owner and permissions are set BEFORE the copy: mktemp makes a folder only root can open, and copying that onto
# the app's folder locked the running site out of its own files
chown -R redeye:redeye "$STAGE"
chmod 750 "$STAGE"

# Python packages first, while the old code is still complete
[ -x "$VENV/bin/pip" ] || python3 -m venv "$VENV"
"$VENV/bin/pip" install --quiet --upgrade pip
ENV_NOW="$APP/.env"
[ -f "$ENV_NOW" ] || ENV_NOW="$STAGE/.env"
[ "$ENVFILE" = "-" ] || ENV_NOW="$ENVFILE"
if grep -q '^DJANGO_DB_ENGINE=mysql' "$ENV_NOW"; then
  "$VENV/bin/pip" install --quiet -r "$STAGE/requirements-production.txt"
else
  "$VENV/bin/pip" install --quiet -r "$STAGE/requirements.txt"
fi

if [ "$FIRST" = 1 ]; then
  cp -a "$STAGE"/. "$APP"/
else
  # each file is written next to the old one and then swapped in; nothing on the server is deleted.
  # --no-times: a changed file gets today's date, otherwise Python can keep using its old compiled copy
  rsync -a --no-times --checksum --delay-updates \
    --exclude=/db.sqlite3 --exclude=/media --exclude=/private_media --exclude=/.env "$STAGE"/ "$APP"/
fi
rm -rf "$STAGE"
if [ "$ENVFILE" != "-" ]; then
  install -m 600 -o redeye -g redeye "$ENVFILE" "$APP/.env"
fi
mkdir -p "$APP/media" "$APP/private_media"

chown -R redeye:redeye /srv/redeye
chmod 750 /srv/redeye "$APP"
chmod 700 "$APP/private_media" /srv/redeye/backups
chmod 600 "$APP/.env"
[ -f "$APP/db.sqlite3" ] && chmod 600 "$APP/db.sqlite3"
# nginx (www-data) only needs to read the collected static files
usermod -aG redeye www-data

cd "$APP"
envget() { grep -E "^$1=" "$APP/.env" | tail -1 | cut -d= -f2-; }
# no --clear: files already there stay (they are overwritten by newer copies, never deleted)
sudo -u redeye "$VENV/bin/python" manage.py collectstatic --noinput -v 0
chmod -R g+rX "$APP/staticfiles"
put 644 deploy/redeye-gunicorn.service /etc/systemd/system/redeye.service
systemctl daemon-reload
systemctl enable redeye
# the database change comes last, right before the new code is loaded, so the old code meets it only briefly
sudo -u redeye "$VENV/bin/python" manage.py migrate --noinput

# ---- load the new code ----
SITE_HOST=$(envget DJANGO_ALLOWED_HOSTS | cut -d, -f1 | tr -d ' "' || true)
site_status() {
  curl -s -o /dev/null -m 20 -w '%{http_code}' -H "Host: ${SITE_HOST:-localhost}" \
    -H "X-Forwarded-Proto: https" http://127.0.0.1:8000/ || true
}
# HUP: gunicorn keeps port 8000 open, starts new workers with the new code (and .env) and lets the old ones finish
# the request they are on. Visitors wait a moment instead of getting an error.
load_new_code() {
  local master old p left
  master=$(systemctl show -p MainPID --value redeye)
  old=$(pgrep -P "$master" || true)
  kill -HUP "$master"
  for _ in $(seq 1 60); do
    sleep 1
    left=0
    for p in $old; do if kill -0 "$p" 2>/dev/null; then left=1; fi; done
    [ "$left" = 1 ] || return 0
  done
  return 1
}
if needs_restart redeye /etc/systemd/system/redeye.service "$VENV/bin/gunicorn"; then
  echo "redeye: restart (first start, or its service file or gunicorn changed)"
  systemctl restart redeye
elif load_new_code; then
  echo "redeye: new code loaded without a restart"
else
  echo "redeye: the old workers did not stop, restarting"
  systemctl restart redeye
fi
STATUS=000
for _ in $(seq 1 30); do
  STATUS=$(site_status)
  case "$STATUS" in 000|5*) sleep 1 ;; *) break ;; esac
done
echo "redeye: home page answers $STATUS"
case "$STATUS" in 000|5*) echo "THE SITE IS NOT ANSWERING: see journalctl -u redeye" >&2; exit 1 ;; esac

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
mkdir -p /etc/mediamtx
# always the same file name: it is written inside the file, so a random one would look like a change every time
LIVE_DIR=$(mktemp -d)
LIVE_YML="$LIVE_DIR/redeye.yml"
chown redeye "$LIVE_DIR"
sudo -u redeye "$VENV/bin/python" manage.py live_config --site http://127.0.0.1:8000 \
  --origin "$(envget LIVE_ORIGIN || true)" --public-host "$(envget LIVE_PUBLIC_HOST || true)" \
  --hls 127.0.0.1:8888 --webrtc 127.0.0.1:8889 --out "$LIVE_YML"
put 640 "$LIVE_YML" /etc/mediamtx/redeye.yml -o root -g redeye
rm -rf "$LIVE_DIR"
put 644 deploy/redeye-live.service /etc/systemd/system/redeye-live.service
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
LIMITS=$(mktemp)
printf "[Service]\nLimitNOFILE=65535\n" > "$LIMITS"
put 644 "$LIMITS" /etc/systemd/system/nginx.service.d/limits.conf
rm -f "$LIMITS"

install -m 755 deploy/backup-db.sh /usr/local/bin/redeye-backup-db
echo "30 2 * * * redeye /usr/local/bin/redeye-backup-db" > /etc/cron.d/redeye-backup
chmod 644 /etc/cron.d/redeye-backup
# ERP automatic alerts (missed night-shift checks, client messages, check-in / check-out): every 5 minutes.
# Each alert is sent once; the web requests also run them, this timer keeps them on time at quiet hours.
echo "*/5 * * * * redeye cd $APP && $VENV/bin/python manage.py erp_alerts >/dev/null 2>&1" > /etc/cron.d/redeye-erp-alerts
chmod 644 /etc/cron.d/redeye-erp-alerts

systemctl daemon-reload
systemctl enable redeye-live
# a restart cuts off a live stream that is on air, so only when something of its own changed
if needs_restart redeye-live /etc/systemd/system/redeye-live.service /etc/mediamtx/redeye.yml /usr/local/bin/mediamtx; then
  echo "redeye-live: restart"
  systemctl restart redeye-live
else
  echo "redeye-live: nothing changed, left running"
fi
nginx -t
systemctl enable nginx
if needs_restart nginx /etc/systemd/system/nginx.service.d/limits.conf; then
  echo "nginx: restart"
  systemctl restart nginx   # the open-file limit applies only after a restart
else
  echo "nginx: settings loaded without a restart"
  systemctl reload nginx
fi
echo "SETUP DONE"
