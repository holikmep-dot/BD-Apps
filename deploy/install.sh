#!/usr/bin/env bash
# Pipeline Management - one-command installer for a fresh Ubuntu/Debian VPS.
#   sudo bash deploy/install.sh                                   -> HTTP on the server IP
#   sudo DOMAIN=pipeline.example.com EMAIL=me@example.com bash deploy/install.sh   -> HTTPS (Let's Encrypt)
# Re-running is safe: your pipeline.db and attachments/ are never overwritten.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run as root:  sudo bash deploy/install.sh"; exit 1; }
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_DIR="${APP_DIR:-/opt/pipeline_app}"; APP_USER="${APP_USER:-pipeline}"
DOMAIN="${DOMAIN:-}"; EMAIL="${EMAIL:-}"; TZ_NAME="${TZ_NAME:-Asia/Jakarta}"
say(){ printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
HAS_SYSTEMD=0; if command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; then HAS_SYSTEMD=1; fi

say "1/9 Installing packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y python3 python3-venv python3-pip nginx sqlite3 curl rsync ca-certificates
if [ -n "$DOMAIN" ]; then apt-get install -y certbot python3-certbot-nginx; fi

say "2/9 Timezone and swap"
timedatectl set-timezone "$TZ_NAME" 2>/dev/null || ln -sf "/usr/share/zoneinfo/$TZ_NAME" /etc/localtime || true
MEM_MB=$(awk '/MemTotal/{print int($2/1024)}' /proc/meminfo)
if [ "$MEM_MB" -lt 2000 ] && [ -z "$(swapon --show 2>/dev/null)" ] && [ ! -f /swapfile ]; then
  fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile || echo "(swap not created, continuing)"
  grep -q '/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

say "3/9 Copying application files to $APP_DIR"
id "$APP_USER" >/dev/null 2>&1 || useradd -r -m -d "$APP_DIR" -s /usr/sbin/nologin "$APP_USER"
mkdir -p "$APP_DIR"
if [ "$SRC" != "$APP_DIR" ]; then
  for f in app.py worklist.py pushsvc.py installsvc.py install.html qrcode.js busdev.html index.html public.html chart.js pwa.js sw.js manifest.webmanifest icon-192.png icon-512.png apple-touch-icon.png data.xlsx README.txt; do
    if [ -f "$SRC/$f" ]; then cp -f "$SRC/$f" "$APP_DIR/$f"; fi
  done
  if [ -f "$SRC/pipeline.db" ] && [ ! -f "$APP_DIR/pipeline.db" ]; then cp "$SRC/pipeline.db" "$APP_DIR/pipeline.db"; echo "existing pipeline.db imported"; fi
  if [ -d "$SRC/attachments" ]; then mkdir -p "$APP_DIR/attachments"; cp -an "$SRC/attachments/." "$APP_DIR/attachments/"; fi
fi
[ -f "$APP_DIR/app.py" ] || { echo "app.py not found in $SRC - run this script from the extracted pipeline_app folder"; exit 1; }

say "4/9 Python environment"
python3 -m venv "$APP_DIR/venv"
"$APP_DIR/venv/bin/pip" install --quiet --upgrade pip openpyxl pywebpush
sed -i "s/ThreadingHTTPServer(('',8000)/ThreadingHTTPServer(('127.0.0.1',8000)/" "$APP_DIR/app.py"   # only reachable through nginx
chown -R "$APP_USER":"$APP_USER" "$APP_DIR"

say "5/9 Service (auto-start)"
if [ "$HAS_SYSTEMD" = 1 ]; then
cat >/etc/systemd/system/pipeline.service <<UNIT
[Unit]
Description=Pipeline Management App
After=network.target

[Service]
User=$APP_USER
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/venv/bin/python app.py
Restart=always
RestartSec=3
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
UNIT
  systemctl daemon-reload; systemctl enable pipeline >/dev/null 2>&1; systemctl restart pipeline
  for i in $(seq 1 25); do curl -fsS http://127.0.0.1:8000/ >/dev/null 2>&1 && break; sleep 1; done
  curl -fsS http://127.0.0.1:8000/ >/dev/null || { journalctl -u pipeline -n 40 --no-pager; echo "App did not start - see log above"; exit 1; }
else
  echo "systemd not available here - start manually:  cd $APP_DIR && sudo -u $APP_USER ./venv/bin/python app.py"
fi

say "6/9 Nginx reverse proxy"
rm -f /etc/nginx/sites-enabled/default
V6=""; if [ -f /proc/net/if_inet6 ]; then V6="listen [::]:80 default_server;"; fi   # skip IPv6 listener on servers without IPv6
cat >/etc/nginx/sites-available/pipeline <<NGX
server {
    listen 80 default_server;
    $V6
    server_name ${DOMAIN:-_};
    client_max_body_size 20m;
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 60s;
    }
}
NGX
ln -sf /etc/nginx/sites-available/pipeline /etc/nginx/sites-enabled/pipeline
nginx -t
if [ "$HAS_SYSTEMD" = 1 ]; then systemctl enable nginx >/dev/null 2>&1; systemctl reload nginx || systemctl restart nginx; fi

say "7/9 Firewall"
if [ -f /etc/iptables/rules.v4 ] && command -v netfilter-persistent >/dev/null 2>&1; then   # Oracle Cloud Ubuntu images use iptables rules
  for p in 80 443; do iptables -C INPUT -p tcp --dport $p -j ACCEPT 2>/dev/null || iptables -I INPUT 1 -p tcp --dport $p -j ACCEPT; done
  netfilter-persistent save >/dev/null 2>&1 || true
  echo "iptables: ports 80/443 opened (also open them in the cloud console / security list)"
elif [ "$HAS_SYSTEMD" = 1 ]; then
  apt-get install -y ufw
  ufw allow 22/tcp >/dev/null; ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null; ufw --force enable
else echo "(firewall step skipped)"; fi

say "8/9 HTTPS"
if [ -n "$DOMAIN" ]; then
  if [ -n "$EMAIL" ]; then CB=(-m "$EMAIL"); else CB=(--register-unsafely-without-email); fi
  certbot --nginx -d "$DOMAIN" "${CB[@]}" --agree-tos --redirect --non-interactive \
    || echo "!! Certbot failed (does the DNS A record of $DOMAIN point to this server yet, and is port 80 open?). Re-run:  certbot --nginx -d $DOMAIN"
else echo "No DOMAIN given - serving plain HTTP. Passwords travel unencrypted; use a domain + HTTPS for internet access."; fi

say "9/9 Daily backup"
cat >/usr/local/bin/backup_pipeline.sh <<BK
#!/bin/bash
D=$APP_DIR; B=/var/backups/pipeline; mkdir -p \$B
[ -f \$D/pipeline.db ] && sqlite3 \$D/pipeline.db ".backup '\$B/pipeline_\$(date +%F_%H%M).db'"
[ -d \$D/attachments ] && tar czf \$B/attachments_\$(date +%F).tar.gz -C \$D attachments
find \$B -type f -mtime +30 -delete
BK
chmod +x /usr/local/bin/backup_pipeline.sh
echo "0 2 * * * root /usr/local/bin/backup_pipeline.sh" >/etc/cron.d/pipeline-backup

IP=$(curl -fsS --max-time 5 https://api.ipify.org 2>/dev/null || hostname -I | awk '{print $1}')
say "DONE"
echo "Open:   ${DOMAIN:+https://$DOMAIN}${DOMAIN:-http://$IP}"
echo "Login:  your existing accounts - or admin / admin123 on a brand-new database (change it immediately)"
echo "Logs:   journalctl -u pipeline -f        Backups: /var/backups/pipeline (copy them off this server too!)"
