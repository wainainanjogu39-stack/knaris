#!/usr/bin/env bash
# KNARIS GOVERNMENT-PROFILE on Docker (Compose v2). Generates secrets, builds, starts, runs the safety checks, and (optionally) schedules verified updates.
#   bash deploy/install-government-docker.sh
# Optional: PUBLIC_PORT=8080  PUBLIC_URL=https://knaris.example.go.ke  GATEWAY_BIND=127.0.0.1 (when a TLS proxy runs on the same host)  BACKUP_COPY_HOST_DIR=/mnt/dr-site
#           UPDATE_BRANCH=main REQUIRE_SIGNED_COMMITS=1 ENABLE_AUTO_UPDATE=1 (this checkout must be a git clone of your own repository)
set -euo pipefail
cd "$(dirname "$0")/docker"
log() { echo "[knaris-gov-docker] $*"; }
command -v docker >/dev/null || { echo "Docker is required" >&2; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "Docker Compose v2 ('docker compose') is required" >&2; exit 1; }
rnd() { python3 -c "import secrets;print(secrets.token_$1)"; }
FRESH=0
if [ ! -f .env ]; then
  FRESH=1; ADMIN_PW="$(rnd 'urlsafe(14)')"; PGPW="$(rnd 'hex(20)')"
  ( umask 077
    { echo "SECRET_KEY=$(rnd 'hex(32)')"; echo "GATEWAY_KEY=$(rnd 'hex(24)')"; echo "POSTGRES_PASSWORD=$PGPW"; echo "DATABASE_URL=postgres://knaris:$PGPW@db:5432/knaris"; echo "BACKUP_PASSPHRASE=$(rnd 'urlsafe(32)')"
      echo "ADMIN_PASSWORD=$ADMIN_PW"; echo "INTEGRATION_MODE=sandbox"; echo "PUBLIC_PORT=${PUBLIC_PORT:-8080}"
      for s in COLLECTION CUSTOMS LABORATORY CADASTRE NEMA KPA KNBS KEBS LAND COUNTY KENHA EAC IDENTITY DOCS MARKETDATA MINISTRY; do echo "${s}_WEBHOOK_SECRET=$(rnd 'hex(24)')"; done
      for k in PUBLIC_URL GATEWAY_BIND BACKUP_COPY_HOST_DIR LLM_BASE_URL LLM_MODEL LLM_API_KEY; do [ -z "${!k:-}" ] || echo "$k=${!k}"; done; } > .env
    cp .env knaris-install-secrets.txt )
  log "secrets generated in deploy/docker/.env (also copied to knaris-install-secrets.txt: admin password + BACKUP_PASSPHRASE). Move them to your secret manager and delete that copy."
fi
CP="$(grep -E '^BACKUP_COPY_HOST_DIR=' .env | cut -d= -f2- || true)"; CP="${CP:-./dr-copy}"
mkdir -p "$CP"; chown 10001 "$CP" 2>/dev/null || chmod 777 "$CP"   # the container user (uid 10001) must be able to write the second-location copy
docker compose -f docker-compose.government.yml up -d --build
log "waiting for the stack to become healthy ..."
for _ in $(seq 1 90); do
  [ "$(docker compose -f docker-compose.government.yml ps --format '{{.Health}}' gateway 2>/dev/null)" = healthy ] && break; sleep 2
done
log "running safety checks ..."
docker compose -f docker-compose.government.yml exec -T -e API_URL=http://api:8001 -e GATEWAY_URL=http://gateway:8080 api python3 /app/tools/gov_ops.py verify \
  || { echo "[knaris-gov-docker] safety checks FAILED" >&2; exit 1; }
if [ "$FRESH" = 1 ]; then   # the initial password is only needed for the very first start
  sed -i '/^ADMIN_PASSWORD=/d' .env && docker compose -f docker-compose.government.yml up -d --force-recreate api
  log "first administrator: username 'admin', password in knaris-install-secrets.txt (enrol an authenticator app at first sign-in)."
fi
if [ "${ENABLE_AUTO_UPDATE:-0}" = 1 ]; then
  [ "$(id -u)" -eq 0 ] || { echo "ENABLE_AUTO_UPDATE needs root (writes /etc/cron.d)" >&2; exit 1; }
  R="$(cd ../.. && pwd)"
  echo "30 3 * * * root UPDATE_BRANCH=${UPDATE_BRANCH:-main} REQUIRE_SIGNED_COMMITS=${REQUIRE_SIGNED_COMMITS:-0} bash $R/deploy/docker/docker-update.sh >> /var/log/knaris-update.log 2>&1" > /etc/cron.d/knaris-update
  log "verified automatic updates scheduled daily 03:30 (log: /var/log/knaris-update.log)"
fi
log "done. Put a TLS reverse proxy in front before real use (set GATEWAY_BIND=127.0.0.1 so only the proxy can reach the gateway)."
