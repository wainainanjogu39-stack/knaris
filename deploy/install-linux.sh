#!/usr/bin/env bash
# KNARIS self-host installer for Linux SERVERS (Debian/Ubuntu, RHEL/Fedora, SUSE, Alpine-with-systemd-less excluded).
# Run on the server:  sudo bash deploy/install-linux.sh        Optional: PORT=8080  DATABASE_URL=postgres://...
set -euo pipefail
[ "$(id -u)" -eq 0 ] || exec sudo -E bash "$0" "$@"
PORT="${PORT:-8000}"; DEST=/opt/knaris; DATA=/var/lib/knaris; ENVF=/etc/knaris.env
SRC="$(cd "$(dirname "$0")/.." && pwd)"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Installing python3 ..."
  if   command -v apt-get >/dev/null; then apt-get update -y && apt-get install -y python3 python3-venv
  elif command -v dnf     >/dev/null; then dnf install -y python3
  elif command -v yum     >/dev/null; then yum install -y python3
  elif command -v zypper  >/dev/null; then zypper -n install python3
  else echo "Unsupported package manager - install python3 manually and re-run." >&2; exit 1; fi
fi
command -v systemctl >/dev/null || { echo "systemd is required (systemctl not found)." >&2; exit 1; }

mkdir -p "$DEST" "$DATA"
rm -rf "$DEST/apps" "$DEST/services"; cp -r "$SRC/apps" "$SRC/services" "$DEST/"
id knaris >/dev/null 2>&1 || useradd --system --home "$DEST" --shell /usr/sbin/nologin knaris
chown -R knaris: "$DATA"

# save React + Leaflet locally so the portal works without internet (falls back to the CDN if a download fails)
V="$DEST/apps/web/vendor"; mkdir -p "$V"
getlib() { [ -s "$V/$1" ] || { command -v curl >/dev/null && curl -fsSL "$2" -o "$V/$1"; } || echo "note: could not download $1 (the portal will use the CDN copy)"; }
getlib react.production.min.js https://cdnjs.cloudflare.com/ajax/libs/react/18.3.1/umd/react.production.min.js
getlib react-dom.production.min.js https://cdnjs.cloudflare.com/ajax/libs/react-dom/18.3.1/umd/react-dom.production.min.js
getlib leaflet.js https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.js
getlib leaflet.css https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.css

PY=python3
if [[ "${DATABASE_URL:-}" == postgres* ]]; then          # PostgreSQL needs the one psycopg driver, kept in a private venv
  python3 -m venv "$DEST/venv" && "$DEST/venv/bin/pip" install -q -r "$DEST/services/api/requirements.txt"; PY="$DEST/venv/bin/python"
fi

if [ ! -f "$ENVF" ]; then
  PW="$(python3 -c 'import secrets;print(secrets.token_urlsafe(12))')"
  cat > "$ENVF" <<EOT
SECRET_KEY=$(python3 -c 'import secrets;print(secrets.token_hex(32))')
ADMIN_PASSWORD=$PW
DATABASE_URL=${DATABASE_URL:-sqlite:///$DATA/knaris.db}
PORT=$PORT
WEB_DIR=$DEST/apps/web
SEED_DEMO=1
REQUIRE_MFA=1
INTEGRATION_MODE=sandbox
COLLECTION_WEBHOOK_SECRET=$(python3 -c 'import secrets;print(secrets.token_hex(24))')
CUSTOMS_WEBHOOK_SECRET=$(python3 -c 'import secrets;print(secrets.token_hex(24))')
LABORATORY_WEBHOOK_SECRET=$(python3 -c 'import secrets;print(secrets.token_hex(24))')
CADASTRE_WEBHOOK_SECRET=$(python3 -c 'import secrets;print(secrets.token_hex(24))')
NEMA_WEBHOOK_SECRET=$(python3 -c 'import secrets;print(secrets.token_hex(24))')
KPA_WEBHOOK_SECRET=$(python3 -c 'import secrets;print(secrets.token_hex(24))')
KNBS_WEBHOOK_SECRET=$(python3 -c 'import secrets;print(secrets.token_hex(24))')
KEBS_WEBHOOK_SECRET=$(python3 -c 'import secrets;print(secrets.token_hex(24))')
LAND_WEBHOOK_SECRET=$(python3 -c 'import secrets;print(secrets.token_hex(24))')
COUNTY_WEBHOOK_SECRET=$(python3 -c 'import secrets;print(secrets.token_hex(24))')
KENHA_WEBHOOK_SECRET=$(python3 -c 'import secrets;print(secrets.token_hex(24))')
EAC_WEBHOOK_SECRET=$(python3 -c 'import secrets;print(secrets.token_hex(24))')
IDENTITY_WEBHOOK_SECRET=$(python3 -c 'import secrets;print(secrets.token_hex(24))')
DOCS_WEBHOOK_SECRET=$(python3 -c 'import secrets;print(secrets.token_hex(24))')
MARKETDATA_WEBHOOK_SECRET=$(python3 -c 'import secrets;print(secrets.token_hex(24))')
MINISTRY_WEBHOOK_SECRET=$(python3 -c 'import secrets;print(secrets.token_hex(24))')
EOT
  chmod 600 "$ENVF"; echo "Password for all demo users (admin, officer, revenue, auditor, security, inspector, lab, county, company, company2, exporter, geologist, enviro, investigator, executive, asm, transport): $PW  (stored in $ENVF)"; echo "Privileged roles enrol an authenticator app at first sign-in. Partner webhook secrets are in $ENVF"
fi

cat > /etc/systemd/system/knaris.service <<EOT
[Unit]
Description=KNARIS API and web portal
After=network-online.target
[Service]
User=knaris
WorkingDirectory=$DEST/services/api
EnvironmentFile=$ENVF
ExecStart=$PY -m app
Restart=always
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=$DATA
PrivateTmp=true
[Install]
WantedBy=multi-user.target
EOT
systemctl daemon-reload && systemctl enable --now knaris
command -v ufw >/dev/null && ufw allow "$PORT"/tcp >/dev/null 2>&1 || true
command -v firewall-cmd >/dev/null && { firewall-cmd --permanent --add-port="$PORT"/tcp && firewall-cmd --reload; } >/dev/null 2>&1 || true
sleep 2; curl -fsS "http://127.0.0.1:$PORT/api/v1/health" && echo && echo "KNARIS is running:  http://$(hostname -I 2>/dev/null | awk '{print $1}'):$PORT"
