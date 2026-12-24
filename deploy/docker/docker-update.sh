#!/usr/bin/env bash
# Verified automatic update for the Docker deployment (this checkout is a git clone of your repository).
# fetch -> verify signature -> run tests -> backup -> rebuild/restart -> health check -> automatic rollback to the previous commit.
set -euo pipefail
cd "$(dirname "$0")/../.."; ROOT="$PWD"; BR="${UPDATE_BRANCH:-main}"; C="docker compose -f deploy/docker/docker-compose.government.yml --project-directory deploy/docker"
log() { echo "[$(date -u +%FT%TZ)] [knaris-update] $*"; }
git fetch --quiet origin "$BR"
CUR="$(git rev-parse HEAD)"; NEW="$(git rev-parse "origin/$BR")"
[ "$CUR" != "$NEW" ] || { log "already at ${NEW:0:8}"; exit 0; }
REJ="$ROOT/.git/knaris-rejected"   # a rejected release is not retried until a newer commit arrives
[ "$(cat "$REJ" 2>/dev/null || true)" != "$NEW" ] || { log "skipping ${NEW:0:8}: rejected earlier"; exit 0; }
reject() { echo "$NEW" > "$REJ"; log "$1"; exit 1; }
if [ "${REQUIRE_SIGNED_COMMITS:-0}" = 1 ]; then git verify-commit "$NEW" 2>/dev/null || reject "REFUSED ${NEW:0:8}: not signed by a trusted key"; fi
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT; git archive "$NEW" | tar -x -C "$T"
( cd "$T/services/api" && env -i PATH="$PATH" python3 -m unittest discover -s tests >/dev/null 2>&1 ) || reject "REFUSED: API tests failed"
( cd "$T/services/gateway" && env -i PATH="$PATH" node --test >/dev/null 2>&1 ) || reject "REFUSED: gateway tests failed"
log "backing up before the switch"
$C exec -T backup python3 /app/tools/gov_ops.py backup /backups || { log "REFUSED: pre-update backup failed"; exit 1; }
healthy() { for _ in $(seq 1 60); do [ "$($C ps --format '{{.Health}}' gateway)" = healthy ] && return 0; sleep 2; done; return 1; }
git merge --ff-only --quiet "$NEW"; $C up -d --build
if healthy; then log "updated to ${NEW:0:8}"; else
  echo "$NEW" > "$REJ"; log "health check FAILED; rolling back to ${CUR:0:8}"; git reset --hard --quiet "$CUR"; $C up -d --build
  healthy && log "rolled back; pre-update backup is in the backups volume" || log "ROLLBACK ALSO UNHEALTHY - intervene manually"; exit 1
fi
