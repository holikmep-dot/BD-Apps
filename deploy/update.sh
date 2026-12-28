#!/usr/bin/env bash
# Update code on the server WITHOUT touching data. Upload the new files to a folder, then:  sudo bash deploy/update.sh
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run as root"; exit 1; }
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; APP_DIR="${APP_DIR:-/opt/pipeline_app}"; APP_USER="${APP_USER:-pipeline}"
[ "$SRC" != "$APP_DIR" ] || { echo "Run update.sh from the NEW extracted folder, not from $APP_DIR"; exit 1; }
[ -x /usr/local/bin/backup_pipeline.sh ] && /usr/local/bin/backup_pipeline.sh
systemctl stop pipeline
for f in app.py worklist.py pushsvc.py installsvc.py install.html qrcode.js busdev.html index.html public.html chart.js pwa.js sw.js manifest.webmanifest icon-192.png icon-512.png apple-touch-icon.png; do [ -f "$SRC/$f" ] && cp -f "$SRC/$f" "$APP_DIR/$f"; done
"$APP_DIR/venv/bin/pip" install --quiet --upgrade openpyxl pywebpush   # needed for phone notifications
sed -i "s/ThreadingHTTPServer(('',8000)/ThreadingHTTPServer(('127.0.0.1',8000)/" "$APP_DIR/app.py"
chown -R "$APP_USER":"$APP_USER" "$APP_DIR"; systemctl start pipeline; sleep 2; systemctl --no-pager status pipeline | head -5
