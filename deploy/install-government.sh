#!/usr/bin/env bash
# KNARIS GOVERNMENT-PROFILE installer for Linux servers (systemd). Fully automatic: installs the API + enforcement gateway as hardened services,
# generates every secret, creates only ONE administrator (no demo data or demo logins), schedules encrypted nightly backups, optionally schedules
# verified automatic updates, and finishes by running safety checks (exits non-zero if any fails).
#
#   sudo bash deploy/install-government.sh
# Optional settings (environment variables):
#   PORT=8080                  public port of the gateway (put a TLS reverse proxy in front for HTTPS; with BEHIND_TLS_PROXY=1 it binds 127.0.0.1 only)
#   PUBLIC_URL=https://knaris.example.go.ke   allowed browser origin (CORS) when the portal is served from another host
#   DATABASE_URL=postgres://user:pass@host/db  default is a local SQLite file
#   LLM_BASE_URL=http://10.0.0.5:8000  LLM_MODEL=name      government-hosted OpenAI-compatible model (never a public service)
#   BACKUP_COPY_DIR=/mnt/dr-site       second-location directory (mounted share/disk) that receives every backup
#   UPDATE_GIT_URL=https://git.example.go.ke/knaris.git  UPDATE_BRANCH=main  REQUIRE_SIGNED_COMMITS=1    turns on verified automatic updates
#   NO_SYSTEMD=1               write files only (for testing)
set -euo pipefail
[ "$(id -u)" -eq 0 ] || exec sudo -E bash "$0" "$@"

PORT="${PORT:-8080}"; API_PORT="${API_PORT:-8001}"; BEHIND_TLS_PROXY="${BEHIND_TLS_PROXY:-0}"
DEST="${DEST:-/opt/knaris}"; ETC="${ETC:-/etc/knaris}"; DATA="${DATA:-/var/lib/knaris}"; BK="${BK:-/var/backups/knaris}"; UNITDIR="${UNITDIR:-/etc/systemd/system}"
ENVF="$ETC/government.env"; SRC="$(cd "$(dirname "$0")/.." && pwd)"; NO_SYSTEMD="${NO_SYSTEMD:-0}"
log() { echo "[knaris-gov] $*"; }
die() { echo "[knaris-gov] ERROR: $*" >&2; exit 1; }

# ---------- prerequisites ----------
pm_install() {
  if   command -v apt-get >/dev/null; then apt-get update -y >/dev/null && apt-get install -y "$@"
  elif command -v dnf     >/dev/null; then dnf install -y "$@"
  elif command -v yum     >/dev/null; then yum install -y "$@"
  elif command -v zypper  >/dev/null; then zypper -n install "$@"
  else die "no supported package manager; install: $* and re-run"; fi
}
command -v python3  >/dev/null || pm_install python3
command -v openssl  >/dev/null || pm_install openssl
command -v curl     >/dev/null || pm_install curl
command -v node     >/dev/null || pm_install nodejs
[ -z "${UPDATE_GIT_URL:-}" ] || command -v git >/dev/null || pm_install git
NODE_MAJOR="$(node -p 'process.versions.node.split(".")[0]')"
[ "$NODE_MAJOR" -ge 18 ] || die "Node.js $NODE_MAJOR found; the gateway needs 18 or newer. Install Node 18+ from your organisation's approved repository and re-run."
[ "$NO_SYSTEMD" = 1 ] || command -v systemctl >/dev/null || die "systemd is required"
NODE="$(command -v node)"

PY="$(command -v python3)"
mkdir -p "$DEST/releases" "$DATA" "$BK" "$ETC"
id knaris >/dev/null 2>&1 || useradd --system --home "$DEST" --shell /usr/sbin/nologin knaris
if [[ "${DATABASE_URL:-}" == postgres* ]]; then   # PostgreSQL needs the psycopg driver in a private venv (honours PIP_INDEX_URL for an internal mirror)
  [ -x "$DEST/venv/bin/python" ] || python3 -m venv "$DEST/venv"
  "$DEST/venv/bin/pip" install -q -r "$SRC/services/api/requirements.txt"; PY="$DEST/venv/bin/python"
elif [ -x "$DEST/venv/bin/python" ]; then PY="$DEST/venv/bin/python"; fi

# ---------- release (kept side by side so an update can be rolled back) ----------
REL="$DEST/releases/$(date +%Y%m%d%H%M%S)-install"; mkdir -p "$REL"
cp -r "$SRC/apps" "$SRC/services" "$SRC/tools" "$SRC/deploy" "$REL/"
rm -rf "$REL/services/api/tests" "$REL/services/gateway/test.js"   # not needed at runtime
V="$DEST/vendor"; mkdir -p "$V"   # React + Leaflet kept locally so the portal needs no internet (VENDOR_SRC=dir for an air-gapped install)
getlib() {
  [ -s "$V/$1" ] && return 0
  if [ -n "${VENDOR_SRC:-}" ] && [ -s "$VENDOR_SRC/$1" ]; then cp "$VENDOR_SRC/$1" "$V/$1"; return 0; fi
  curl -fsSL "$2" -o "$V/$1" 2>/dev/null || { rm -f "$V/$1"; log "note: could not fetch $1 (provide VENDOR_SRC=<dir> for an offline install; the portal falls back to the CDN copy)"; }
}
getlib react.production.min.js https://cdnjs.cloudflare.com/ajax/libs/react/18.3.1/umd/react.production.min.js
getlib react-dom.production.min.js https://cdnjs.cloudflare.com/ajax/libs/react-dom/18.3.1/umd/react-dom.production.min.js
getlib leaflet.js https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.js
getlib leaflet.css https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.css
mkdir -p "$REL/apps/web/vendor"; cp -r "$V/." "$REL/apps/web/vendor/"
if git -C "$SRC" rev-parse HEAD >/dev/null 2>&1; then git -C "$SRC" rev-parse HEAD > "$REL/.release-commit"; fi
ln -sfn "$REL" "$DEST/current.tmp" && mv -T "$DEST/current.tmp" "$DEST/current"

# ---------- configuration (generated once; re-running keeps existing secrets) ----------
FRESH=0; [ -f "$ENVF" ] || FRESH=1
touch "$ENVF"; chmod 600 "$ENVF"
rnd() { python3 -c "import secrets;print(secrets.token_$1)" ; }
putenv() { grep -q "^$1=" "$ENVF" || echo "$1=$2" >> "$ENVF"; }                                           # add if missing
forceenv() { sed -i "/^$1=/d" "$ENVF"; echo "$1=$2" >> "$ENVF"; }                                           # always set
ADMIN_PW=""
putenv DEPLOYMENT_PROFILE government
putenv SECRET_KEY "$(rnd 'hex(32)')"
putenv GATEWAY_KEY "$(rnd 'hex(24)')"
putenv SEED_DEMO 0
putenv REQUIRE_MFA 1
putenv INTEGRATION_MODE sandbox
putenv HOST 127.0.0.1
putenv WEB_DIR "$DEST/current/apps/web"
putenv BACKUP_DIR "$BK"
putenv BACKUP_KEEP 14
forceenv PUBLIC_PORT "$PORT"
putenv BACKUP_PASSPHRASE "$(rnd 'urlsafe(32)')"
for s in COLLECTION CUSTOMS LABORATORY CADASTRE NEMA KPA KNBS KEBS LAND COUNTY KENHA EAC IDENTITY DOCS MARKETDATA MINISTRY; do putenv "${s}_WEBHOOK_SECRET" "$(rnd 'hex(24)')"; done
if [ "$FRESH" = 1 ]; then ADMIN_PW="$(rnd 'urlsafe(14)')"; putenv ADMIN_PASSWORD "$ADMIN_PW"; fi
[ -z "${DATABASE_URL:-}" ] && putenv DATABASE_URL "sqlite:///$DATA/knaris.db" || forceenv DATABASE_URL "$DATABASE_URL"
for k in LLM_BASE_URL LLM_MODEL LLM_API_KEY BACKUP_COPY_DIR UPDATE_GIT_URL UPDATE_BRANCH REQUIRE_SIGNED_COMMITS; do [ -z "${!k:-}" ] || forceenv "$k" "${!k}"; done
[ -z "${PUBLIC_URL:-}" ] || forceenv CORS_ORIGINS "$PUBLIC_URL"
chown -R knaris: "$DATA" "$BK"; chown root:knaris "$ENVF"; chmod 640 "$ENVF"   # services run as 'knaris' and read it; others cannot
set -a; . "$ENVF"; set +a
[ -z "${BACKUP_COPY_DIR:-}" ] || { mkdir -p "$BACKUP_COPY_DIR"; chown knaris: "$BACKUP_COPY_DIR"; }

if [ "$FRESH" = 1 ]; then
  S="${SECRETS_FILE:-/root/knaris-install-secrets.txt}"
  ( umask 077; printf 'KNARIS first administrator\n  username: admin\n  password: %s   (you must enrol an authenticator app at first sign-in, then change it)\nBACKUP_PASSPHRASE=%s\n  (without this passphrase backups cannot be restored; store it in your secret manager, then delete this file)\n' "$ADMIN_PW" "$BACKUP_PASSPHRASE" > "$S" )
  log "first administrator password and the backup passphrase were saved to $S (root only). Move them to your secret manager, then delete it."
fi

# ---------- services ----------
GW_HOST=0.0.0.0; [ "$BEHIND_TLS_PROXY" = 1 ] && GW_HOST=127.0.0.1
HARDEN="NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
RestrictSUIDSGID=true
LockPersonality=true"
cat > "$UNITDIR/knaris-api.service" <<EOT
[Unit]
Description=KNARIS API (government profile)
After=network-online.target
[Service]
User=knaris
WorkingDirectory=$DEST/current/services/api
EnvironmentFile=$ENVF
Environment=PORT=$API_PORT
ExecStart=$PY -m app
Restart=always
RestartSec=3
ReadWritePaths=$DATA
$HARDEN
[Install]
WantedBy=multi-user.target
EOT
cat > "$UNITDIR/knaris-gateway.service" <<EOT
[Unit]
Description=KNARIS enforcement gateway (government profile)
After=knaris-api.service
Requires=knaris-api.service
[Service]
User=knaris
WorkingDirectory=$DEST/current/services/gateway
EnvironmentFile=$ENVF
Environment=PORT=$PORT GATEWAY_HOST=$GW_HOST UPSTREAM_URL=http://127.0.0.1:$API_PORT STATIC_DIR=$DEST/current/apps/web
ExecStart=$NODE server.js
Restart=always
RestartSec=3
$HARDEN
[Install]
WantedBy=multi-user.target
EOT
cat > "$UNITDIR/knaris-backup.service" <<EOT
[Unit]
Description=KNARIS encrypted backup and audit checkpoint
[Service]
Type=oneshot
User=knaris
WorkingDirectory=$DEST/current
EnvironmentFile=$ENVF
ExecStart=$PY tools/gov_ops.py backup
ReadWritePaths=$BK $DATA ${BACKUP_COPY_DIR:-$BK}
$HARDEN
EOT
cat > "$UNITDIR/knaris-backup.timer" <<EOT
[Unit]
Description=Nightly KNARIS backup
[Timer]
OnCalendar=*-*-* 02:00:00
RandomizedDelaySec=10m
Persistent=true
[Install]
WantedBy=timers.target
EOT
cat > "$UNITDIR/knaris-update.service" <<EOT
[Unit]
Description=KNARIS verified automatic update
[Service]
Type=oneshot
EnvironmentFile=$ENVF
Environment=DEST=$DEST ENVF=$ENVF UNITDIR=$UNITDIR
ExecStart=/bin/bash $DEST/current/deploy/gov-update.sh
EOT
cat > "$UNITDIR/knaris-update.timer" <<EOT
[Unit]
Description=Daily KNARIS update check
[Timer]
OnCalendar=*-*-* 03:30:00
RandomizedDelaySec=15m
Persistent=true
[Install]
WantedBy=timers.target
EOT

if [ "$NO_SYSTEMD" = 1 ]; then log "NO_SYSTEMD=1: files written, services not started"; exit 0; fi
systemctl daemon-reload
systemctl enable --now knaris-api knaris-gateway knaris-backup.timer
if [ -n "${UPDATE_GIT_URL:-}" ]; then systemctl enable --now knaris-update.timer; else log "automatic updates are OFF (set UPDATE_GIT_URL to enable verified updates from your own repository)"; fi
command -v ufw >/dev/null && ufw allow "$PORT"/tcp >/dev/null 2>&1 || true
command -v firewall-cmd >/dev/null && { firewall-cmd --permanent --add-port="$PORT"/tcp && firewall-cmd --reload; } >/dev/null 2>&1 || true

# ---------- prove it works ----------
log "running safety checks ..."
systemctl start knaris-backup.service || die "the nightly backup job failed: journalctl -u knaris-backup"
API_URL="http://127.0.0.1:$API_PORT" GATEWAY_URL="http://127.0.0.1:$PORT" "$PY" "$DEST/current/tools/gov_ops.py" verify || die "safety checks failed (see FAIL lines above)"
if [ "$FRESH" = 1 ]; then sed -i '/^ADMIN_PASSWORD=/d' "$ENVF"; fi    # only needed for the very first start
chown -R knaris: "$DATA" "$BK"
log "KNARIS (government profile) is running on port $PORT. Sign in as 'admin' with the password in $S."
[ "$BEHIND_TLS_PROXY" = 1 ] || log "WARNING: the gateway speaks plain HTTP. Put a TLS reverse proxy in front before real use (set BEHIND_TLS_PROXY=1 to bind it to 127.0.0.1)."
log "Remember: royalty rules are placeholders until approved with a legal reference, and partner integrations are in sandbox mode (see README: Honest limits)."
