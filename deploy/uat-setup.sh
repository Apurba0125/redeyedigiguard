#!/bin/bash
# The bank's test website (HDFC UAT): a second copy of the site on the same Ubuntu server, apart from the live one —
# its own Linux user, folder, Python packages, MySQL database and .env. Run as root, first time and for updates:
#   sudo bash uat-setup.sh bundle.tgz uat.example.com [uat.env]
# uat.env (first time): the HDFC_SG_… TEST keys only. Never copy the live .env, database or uploads here.
# It never touches the live site's files, database or service; nginx is only reloaded, after a check.
set -euo pipefail
BUNDLE="$1"
HOST="$2"
KEYS="${3:--}"
TOP=/srv/redeye-uat
APP=$TOP/app
VENV=$TOP/venv
U=redeye-uat
DB=redeye_uat
PORT=8001

id "$U" >/dev/null 2>&1 || useradd --system --home-dir "$TOP" --shell /usr/sbin/nologin "$U"
mkdir -p "$APP"
STAGE=$(mktemp -d)
tar -xzf "$BUNDLE" -C "$STAGE"
chown -R "$U:$U" "$STAGE"
chmod 750 "$STAGE"
[ -x "$VENV/bin/pip" ] || python3 -m venv "$VENV"
"$VENV/bin/pip" install --quiet -r "$STAGE/requirements-production.txt"
rsync -a --no-times --checksum --delay-updates \
  --exclude=/db.sqlite3 --exclude=/media --exclude=/private_media --exclude=/.env "$STAGE"/ "$APP"/
rm -rf "$STAGE"
mkdir -p "$APP/media" "$APP/private_media" "$APP/cache"

if [ ! -f "$APP/.env" ]; then
  [ "$KEYS" != "-" ] || { echo "first time: give the file with the HDFC test keys" >&2; exit 1; }
  grep -q '^HDFC_SG_MODE=uat$' "$KEYS" || { echo "the keys file must say HDFC_SG_MODE=uat" >&2; exit 1; }
  PW=$(openssl rand -hex 24)
  mysql <<SQL
CREATE DATABASE IF NOT EXISTS $DB CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER IF NOT EXISTS '$DB'@'localhost' IDENTIFIED BY '$PW';
ALTER USER '$DB'@'localhost' IDENTIFIED BY '$PW';
GRANT ALL PRIVILEGES ON $DB.* TO '$DB'@'localhost';
SQL
  (
    umask 077
    cat > "$APP/.env" <<ENV
DJANGO_DEBUG=0
DJANGO_SECRET_KEY=$(openssl rand -hex 40)
DJANGO_ALLOWED_HOSTS=$HOST
DJANGO_CSRF_TRUSTED_ORIGINS=https://$HOST
DJANGO_BEHIND_HTTPS_PROXY=1
DJANGO_DB_ENGINE=mysql
DJANGO_DB_NAME=$DB
DJANGO_DB_USER=$DB
DJANGO_DB_PASSWORD=$PW
DJANGO_DB_HOST=localhost
SITE_URL=https://$HOST
EMAIL_HOST=
ERP_AUTO_ALERTS=0
LIVE_ENABLED=0
FORM_LIMIT_TIMES=20
ENV
    grep -E '^HDFC_SG_[A-Z_]+=' "$KEYS" >> "$APP/.env"
  )
fi
grep -q '^HDFC_SG_MODE=uat$' "$APP/.env" || { echo "this copy must stay on HDFC_SG_MODE=uat" >&2; exit 1; }
chown -R "$U:$U" "$TOP"
chmod 750 "$TOP" "$APP"
chmod 700 "$APP/private_media"
chmod 600 "$APP/.env"

cd "$APP"
sudo -u "$U" "$VENV/bin/python" manage.py collectstatic --noinput -v 0
sudo -u "$U" "$VENV/bin/python" manage.py migrate --noinput -v 0
sudo -u "$U" "$VENV/bin/python" manage.py seed_site

# limits: a scan of the test site must not slow down the live one
cat > /etc/systemd/system/redeye-uat.service <<UNIT
[Unit]
Description=RedEye Digi Guard test website (HDFC UAT)
After=network.target mysql.service

[Service]
User=$U
Group=$U
WorkingDirectory=$APP
ExecStart=$VENV/bin/gunicorn redeye.wsgi:application --bind 127.0.0.1:$PORT --workers 2 --threads 4 \\
    --worker-class gthread --timeout 120 --keep-alive 5 --access-logfile - --error-logfile -
Restart=always
RestartSec=3
NoNewPrivileges=true
PrivateTmp=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths=$TOP
InaccessiblePaths=-/srv/redeye
MemoryMax=450M
CPUQuota=60%

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --quiet redeye-uat
systemctl restart redeye-uat
# payments whose client never came back from the bank's page are settled every 5 minutes, as on the live site
echo "*/5 * * * * $U cd $APP && $VENV/bin/python manage.py erp_alerts >/dev/null 2>&1" > /etc/cron.d/redeye-uat
chmod 644 /etc/cron.d/redeye-uat

# ---- nginx: first port 80 only (for the certificate), then HTTPS ----
SITE=/etc/nginx/sites-available/redeye-uat
CERT=/etc/letsencrypt/live/$HOST
WEBROOT=/var/www/redeye-uat
mkdir -p "$WEBROOT"
load_nginx() {
  ln -sf "$SITE" /etc/nginx/sites-enabled/redeye-uat
  if nginx -t 2>/tmp/nginx-uat.log; then systemctl reload nginx; else
    cat /tmp/nginx-uat.log >&2; rm -f /etc/nginx/sites-enabled/redeye-uat; exit 1; fi
}
port80() { cat <<NGX
server {
    listen 80;
    listen [::]:80;
    server_name $HOST;
    location /.well-known/acme-challenge/ { root $WEBROOT; }
    location / { return 301 https://$HOST\$request_uri; }
}
NGX
}
if [ ! -f "$CERT/fullchain.pem" ]; then
  port80 > "$SITE"; load_nginx
  if ! certbot certonly --webroot -w "$WEBROOT" -d "$HOST" --non-interactive --agree-tos --keep-until-expiring \
       --deploy-hook "systemctl reload nginx"; then
    echo "NO CERTIFICATE YET: point $HOST at this server (DNS), then run this again." >&2; exit 2
  fi
fi
{ port80; cat <<NGX
server {
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name $HOST;
    ssl_certificate $CERT/fullchain.pem;
    ssl_certificate_key $CERT/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    server_tokens off;
    client_max_body_size 20m;
    location ~ /\.(?!well-known/) { return 404; }
    location ^~ /private_media/ { return 404; }
    location / {
        proxy_pass http://127.0.0.1:$PORT;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-For \$remote_addr;   # no CloudFront in front of this copy
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header Accept-Encoding "";              # the notice below is added to the plain page
        proxy_read_timeout 120s;
        sub_filter '</body>' '<div style="position:fixed;left:0;right:0;bottom:0;z-index:99999;background:#8a1020;color:#fff;font:600 14px/1.4 sans-serif;padding:8px 12px;text-align:center">TEST WEBSITE for bank testing. Orders and payments here are not real. Our website: www.redeyedigiguard.com</div></body>';
    }
}
NGX
} > "$SITE"
load_nginx
echo "UAT SETUP DONE: https://$HOST"
